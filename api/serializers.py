"""
DRF Serializers for Blik API.

These serializers handle conversion between model instances and JSON,
with organization scoping and anonymity preservation.
"""
from django.utils.text import capfirst
from django.utils.translation import gettext as _, gettext_lazy
from rest_framework import serializers
from django.db import transaction
from django.db.models import Count, Q
from accounts.models import Reviewee
from accounts.people import PlanFull, find_person, make_reviewee
from accounts.permissions import creatable_reviewees
from core.url import get_absolute_url
from reviews.groups import BUILT_IN, groups_for, organization_group_rows
from reviews.models import ReviewCycle, ReviewerToken, Response
from questionnaires.answer_options import DEFAULT_RATING_LABELS
from questionnaires.legacy_config import config_with_texts
from questionnaires.models import AnswerOption, Questionnaire, QuestionSection, Question
from questionnaires.placeholders import personalize
from reports.models import Report
from reports.context import display_report_data
from .models import APIToken, WebhookEndpoint, WebhookDelivery
from .permissions import may_read_hidden_groups, token_has_full_access


class TranslatedSerializerMixin:
    """Serializes the object translated into the language in the context, where the view puts one there."""

    def to_representation(self, instance):
        if language := self.context.get("language"):
            instance = instance.translated(language)

        return super().to_representation(instance)


# =============================================================================
# REVIEWEE SERIALIZERS
# =============================================================================


class RevieweeSerializer(serializers.ModelSerializer):
    """
    Full serializer for Reviewee model.
    Organization is auto-set from request context.
    """

    class Meta:
        model = Reviewee
        fields = [
            "uuid",
            "name",
            "email",
            "department",
            "is_active",
            "is_reviewee",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["uuid", "is_reviewee", "created_at", "updated_at"]

    def validate_email(self, value):
        """
        Ensure email is unique within organization.
        """
        person = find_person(self.context["request"].organization, value)
        if self.instance:
            taken = person is not None and person.pk != self.instance.pk
        else:
            taken = person is not None and person.is_active and person.is_reviewee

        if taken:
            raise serializers.ValidationError(
                "A reviewee with this email already exists in your organization."
            )

        return value

    def create(self, validated_data):
        """
        Auto-set organization from request context.
        """
        if not validated_data.pop("is_active", True) and "is_active" in self.initial_data:
            raise serializers.ValidationError({"is_active": "A new reviewee is active. Deactivate them afterwards."})
        return self._make_reviewee(**validated_data)

    def update(self, instance, validated_data):
        if validated_data.get("is_active") and not instance.is_active and instance.is_reviewee:
            instance = self._make_reviewee(email=instance.email)
        return super().update(instance, validated_data)

    def _make_reviewee(self, **details):
        try:
            return make_reviewee(self.context["request"].organization, **details)[0]
        except PlanFull as e:
            raise serializers.ValidationError({"detail": str(e)})


class RevieweeListSerializer(serializers.ModelSerializer):
    """
    Minimal serializer for list views (performance optimization).
    """

    review_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Reviewee
        fields = ["uuid", "name", "email", "department", "is_active", "is_reviewee", "review_count"]


# =============================================================================
# QUESTIONNAIRE SERIALIZERS
# =============================================================================


class AnswerOptionSerializer(serializers.ModelSerializer):
    """Serializer for the options of likert and choice questions."""

    class Meta:
        model = AnswerOption
        fields = ["id", "label"]


class QuestionSerializer(serializers.ModelSerializer):
    """Serializer for individual questions."""

    options = AnswerOptionSerializer(many=True, read_only=True)

    class Meta:
        model = Question
        fields = [
            "uuid",
            "question_text",
            "question_type",
            "config",
            "options",
            "labels",
            "descriptions",
            "required",
            "order",
            "section",
        ]
        read_only_fields = ["uuid"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["config"] = config_with_texts(instance)
        data["question_text"] = personalize(data["question_text"], self.context.get("reviewee_name"))
        return data


class QuestionDescriptionsSerializer(serializers.ModelSerializer):
    """The descriptions of the values of a rating question, by value: {"1": "Almost never on time", ...}."""

    class Meta:
        model = Question
        fields = ["descriptions"]

    def validate_descriptions(self, descriptions):
        """Only rating questions have them, only for their values; empty ones are left out."""

        if self.instance.question_type != "rating":
            raise serializers.ValidationError(_("Only rating questions have descriptions."))

        if not isinstance(descriptions, dict) or not all(isinstance(text, str) for text in descriptions.values()):
            raise serializers.ValidationError(_("Give the descriptions as texts by rating value."))

        if unknown := set(descriptions) - set(DEFAULT_RATING_LABELS):
            raise serializers.ValidationError(
                _("Unknown rating values: %(values)s") % {"values": ", ".join(sorted(unknown))}
            )

        return {value: text.strip() for value, text in descriptions.items() if text.strip()}


class QuestionSectionSerializer(serializers.ModelSerializer):
    """Serializer for question sections with nested questions."""

    questions = QuestionSerializer(many=True, read_only=True)

    class Meta:
        model = QuestionSection
        fields = ["uuid", "title", "description", "order", "questions"]
        read_only_fields = ["uuid"]


class QuestionnaireSerializer(TranslatedSerializerMixin, serializers.ModelSerializer):
    """
    Full questionnaire serializer with sections and questions.
    """

    sections = QuestionSectionSerializer(many=True, read_only=True)
    question_count = serializers.SerializerMethodField()

    class Meta:
        model = Questionnaire
        fields = [
            "uuid",
            "name",
            "description",
            "source_language",
            "is_default",
            "is_active",
            "created_at",
            "updated_at",
            "sections",
            "question_count",
        ]
        read_only_fields = ["uuid", "created_at", "updated_at"]

    def get_question_count(self, obj):
        """Count total questions across all sections."""
        return sum(section.questions.count() for section in obj.sections.all())


class QuestionnaireListSerializer(TranslatedSerializerMixin, serializers.ModelSerializer):
    """Minimal serializer for questionnaire lists."""

    class Meta:
        model = Questionnaire
        fields = ["uuid", "name", "description", "source_language", "is_default", "is_active"]


# =============================================================================
# REVIEWER TOKEN SERIALIZERS
# =============================================================================


class ReviewerTokenSerializer(serializers.ModelSerializer):
    """
    CRITICAL: Never expose reviewer_email to maintain anonymity.
    Only show completion status and category.
    Note: We intentionally don't expose token UUID here for security.
    """

    category = serializers.ChoiceField(
        choices=[(group.code, group.text('review')) for group in BUILT_IN],
        read_only=True, label=capfirst(_("feedback category")),
    )
    is_completed = serializers.BooleanField(read_only=True)

    class Meta:
        model = ReviewerToken
        fields = [
            "category",
            "is_completed",
            "claimed_at",
            "completed_at",
            "invitation_sent_at",
        ]
        read_only_fields = fields  # All fields are read-only


class ReviewerTokenWithUUIDSerializer(serializers.ModelSerializer):
    """
    Token serializer that includes UUID - ONLY for cycle creation response.
    Used by API clients that need to submit responses programmatically.
    """

    category = serializers.ChoiceField(
        choices=[(group.code, group.text('review')) for group in BUILT_IN],
        read_only=True, label=capfirst(_("feedback category")),
    )
    is_completed = serializers.BooleanField(read_only=True)
    uuid = serializers.UUIDField(source='token', read_only=True)

    class Meta:
        model = ReviewerToken
        fields = [
            "uuid",
            "category",
            "is_completed",
            "claimed_at",
            "completed_at",
        ]
        read_only_fields = fields


# =============================================================================
# REVIEW CYCLE SERIALIZERS
# =============================================================================


def report_uuid(cycle):
    """The uuid of the cycle's report, or None when none is generated yet (the viewset selects it with the cycle)."""
    return str(cycle.report.uuid) if hasattr(cycle, "report") else None


class ReviewCycleSerializer(serializers.ModelSerializer):
    """
    Full review cycle serializer with related data.
    """

    include_self = serializers.BooleanField(read_only=True, label=gettext_lazy("Self assessment"))
    include_peer = serializers.BooleanField(read_only=True, label=gettext_lazy("Peer review"))
    include_manager = serializers.BooleanField(read_only=True, label=gettext_lazy("Manager review"))
    include_direct_report = serializers.BooleanField(read_only=True, label=gettext_lazy("Direct report review"))

    reviewee = serializers.UUIDField(source="reviewee.uuid", read_only=True)
    reviewee_detail = RevieweeSerializer(source="reviewee", read_only=True)
    questionnaire = serializers.UUIDField(source="questionnaire.uuid", read_only=True)
    questionnaire_detail = QuestionnaireListSerializer(source="questionnaire", read_only=True)
    tokens = ReviewerTokenSerializer(many=True, read_only=True)
    categories = serializers.SerializerMethodField()
    completion_stats = serializers.SerializerMethodField()
    report_uuid = serializers.SerializerMethodField()

    class Meta:
        model = ReviewCycle
        fields = [
            "uuid",
            "reviewee",
            "reviewee_detail",
            "questionnaire",
            "questionnaire_detail",
            "status",
            "include_self",
            "include_peer",
            "include_manager",
            "include_direct_report",
            "created_by",
            "created_at",
            "updated_at",
            "report_finalized_at",
            "report_uuid",
            "tokens",
            "completion_stats",
            "categories",
        ]
        read_only_fields = [
            "uuid", "include_self", "include_peer", "include_manager", "include_direct_report",
            "created_at", "updated_at", "created_by", "report_finalized_at",
        ]

    def get_categories(self, obj):
        """The feedback categories this cycle collects, in report order."""
        return obj.active_categories

    def get_report_uuid(self, obj) -> str | None:
        """The cycle's report, or null while the finalize_reports cron has not built it yet."""
        return report_uuid(obj)

    def get_completion_stats(self, obj):
        """Calculate completion statistics."""
        tokens = obj.tokens.all()
        completed = sum(1 for t in tokens if t.is_completed)
        return {
            "total": len(tokens),
            "completed": completed,
            "pending": len(tokens) - completed,
            "percentage": round((completed / len(tokens) * 100), 1) if tokens else 0,
        }

    def validate(self, data):
        """
        Ensure reviewee and questionnaire belong to organization.
        """
        org = self.context["request"].organization

        if "reviewee" in data and data["reviewee"].organization != org:
            raise serializers.ValidationError(
                {"reviewee": "Reviewee does not belong to your organization."}
            )

        if "questionnaire" in data:
            quest = data["questionnaire"]
            # Questionnaire must be org-owned or a shared template (org=None)
            if quest.organization not in [org, None]:
                raise serializers.ValidationError(
                    {"questionnaire": "Questionnaire not available to your organization."}
                )

        return data

    def create(self, validated_data):
        """Auto-set created_by from request user."""
        validated_data["created_by"] = self.context["request"].user
        return super().create(validated_data)


class GroupSerializer(serializers.Serializer):
    code = serializers.CharField()
    name = serializers.CharField()
    kind = serializers.CharField()
    colour = serializers.CharField(allow_null=True)
    order = serializers.IntegerField()
    is_on = serializers.BooleanField()


class ReviewCycleCreateSerializer(serializers.ModelSerializer):
    """
    Simplified serializer for creating cycles with reviewer emails.
    """

    include_self = serializers.BooleanField(required=False, default=True, label=gettext_lazy("Self assessment"))
    include_peer = serializers.BooleanField(required=False, default=True, label=gettext_lazy("Peer review"))
    include_manager = serializers.BooleanField(required=False, default=True, label=gettext_lazy("Manager review"))
    include_direct_report = serializers.BooleanField(required=False, default=True, label=gettext_lazy("Direct report review"))
    include = serializers.DictField(child=serializers.BooleanField(), required=False, write_only=True)

    reviewee = serializers.SlugRelatedField(
        slug_field="uuid",
        queryset=Reviewee.objects.none(),  # Will be set in __init__
        help_text="UUID of the reviewee"
    )
    questionnaire = serializers.SlugRelatedField(
        slug_field="uuid",
        queryset=Questionnaire.objects.none(),  # Will be set in __init__
        help_text="UUID of the questionnaire"
    )
    reviewer_emails = serializers.DictField(
        child=serializers.ListField(child=serializers.EmailField()),
        required=False,
        write_only=True,
        help_text='Reviewer emails by category: {"self": ["email@example.com"], "peer": [...], ...}',
    )
    send_invitations = serializers.BooleanField(
        default=True,
        write_only=True,
        help_text="Queue the invitation emails to the reviewers; they go out within about five minutes",
    )

    tokens = ReviewerTokenWithUUIDSerializer(many=True, read_only=True)

    class Meta:
        model = ReviewCycle
        fields = [
            "uuid",
            "reviewee",
            "questionnaire",
            "reviewer_emails",
            "send_invitations",
            "tokens",
            "include_self",
            "include_peer",
            "include_manager",
            "include_direct_report",
            "include",
        ]
        read_only_fields = ["uuid", "tokens"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "request" in self.context:
            org = self.context["request"].organization
            # A token everyone; a user the same people as on the web: an admin everyone, a manager the own team
            self.fields["reviewee"].queryset = (
                Reviewee.objects.reviewees(org) if token_has_full_access(self.context["request"])
                else creatable_reviewees(self.context["request"].user, org)
            )
            # Questionnaires can be org-specific or shared templates (org=None)
            from django.db.models import Q
            self.fields["questionnaire"].queryset = Questionnaire.objects.filter(
                Q(organization=org) | Q(organization__isnull=True)
            )

    def _group_categories(self):
        org = self.context["request"].organization
        valid_categories = [group.code for group in groups_for(org)]
        known_categories = set(valid_categories) | {row.code for row in organization_group_rows(org)}
        return valid_categories, known_categories

    def validate_reviewer_emails(self, value):
        """Validate reviewer email structure."""
        valid_categories, known_categories = self._group_categories()
        for category in value.keys():
            if category not in known_categories:
                raise serializers.ValidationError(
                    f"Invalid category '{category}'. Must be one of: {', '.join(valid_categories)}"
                )
        return value

    def validate_include(self, value):
        valid_categories, known_categories = self._group_categories()
        for code in value:
            if code not in known_categories:
                raise serializers.ValidationError(
                    gettext_lazy("Invalid category '%(code)s'. Must be one of: %(codes)s")
                    % {"code": code, "codes": ", ".join(valid_categories)}
                )
        return {code: enabled for code, enabled in value.items() if code in valid_categories}

    def validate(self, data):
        """
        Ensure reviewee and questionnaire belong to organization.
        """
        org = self.context["request"].organization

        for code, enabled in data.get("include", {}).items():
            field = f"include_{code}"
            if field in self.initial_data and field in data and data[field] != enabled:
                raise serializers.ValidationError({
                    "include": gettext_lazy('"include" and "include_%(code)s" disagree.') % {"code": code},
                })

        if "reviewee" in data and data["reviewee"].organization != org:
            raise serializers.ValidationError(
                {"reviewee": "Reviewee does not belong to your organization."}
            )

        if "questionnaire" in data:
            quest = data["questionnaire"]
            # Questionnaire must be org-owned or a shared template (org=None)
            if quest.organization not in [org, None]:
                raise serializers.ValidationError(
                    {"questionnaire": "Questionnaire not available to your organization."}
                )

        return data

    def create(self, validated_data):
        """
        Create cycle and optionally create reviewer tokens and send invitations.
        """
        reviewer_emails = validated_data.pop("reviewer_emails", {})
        send_invitations = validated_data.pop("send_invitations", True)
        include = validated_data.pop("include", {})

        validated_data["created_by"] = self.context["request"].user
        created_tokens = []

        # The cycle and its tokens together: a refused token leaves no cycle behind.
        with transaction.atomic():
            cycle = ReviewCycle(**validated_data)
            cycle.collect({f"include_{code}": enabled for code, enabled in include.items()})
            cycle.save()

            # Create tokens for each category and email, skipping the
            # categories this cycle does not collect.
            for category, emails in reviewer_emails.items():
                if not cycle.collects(category):
                    continue

                for email in emails:
                    token = ReviewerToken.objects.create(
                        cycle=cycle,
                        category=category,
                        reviewer_email=email.strip().lower()
                    )
                    created_tokens.append(token)

        # Queue the invitations if requested; the send_queued_invitations cron sends them
        if send_invitations and created_tokens:
            from reviews.outbox import queue_invitations
            queue_invitations(cycle.tokens.all())

        return cycle


class ReviewCycleListSerializer(serializers.ModelSerializer):
    """Minimal serializer for cycle lists."""

    include_self = serializers.BooleanField(read_only=True, label=gettext_lazy("Self assessment"))
    include_peer = serializers.BooleanField(read_only=True, label=gettext_lazy("Peer review"))
    include_manager = serializers.BooleanField(read_only=True, label=gettext_lazy("Manager review"))
    include_direct_report = serializers.BooleanField(read_only=True, label=gettext_lazy("Direct report review"))

    reviewee = serializers.UUIDField(source="reviewee.uuid", read_only=True)
    reviewee_name = serializers.CharField(source="reviewee.name", read_only=True)
    questionnaire = serializers.UUIDField(source="questionnaire.uuid", read_only=True)
    questionnaire_name = serializers.CharField(source="questionnaire.name", read_only=True)
    completion_percentage = serializers.SerializerMethodField()
    report_uuid = serializers.SerializerMethodField()

    class Meta:
        model = ReviewCycle
        fields = [
            "uuid",
            "reviewee",
            "reviewee_name",
            "questionnaire",
            "questionnaire_name",
            "status",
            "include_self",
            "include_peer",
            "include_manager",
            "include_direct_report",
            "created_at",
            "report_finalized_at",
            "report_uuid",
            "completion_percentage",
        ]
        read_only_fields = fields

    def get_report_uuid(self, obj) -> str | None:
        return report_uuid(obj)

    def get_completion_percentage(self, obj):
        """Calculate completion percentage."""
        tokens = obj.tokens.all()
        if not tokens:
            return 0
        completed = sum(1 for t in tokens if t.is_completed)
        return round(completed / len(tokens) * 100, 1)


# =============================================================================
# REPORT SERIALIZERS
# =============================================================================


def leave_out_hidden_numbers(report_data):
    for section in report_data.get("by_section", {}).values():
        for question in section.get("questions", {}).values():
            for group in question.get("by_category", {}).values():
                if group.get("insufficient"):
                    for number in group.keys() - {"insufficient", "message"}:
                        del group[number]


class ReportSerializer(serializers.ModelSerializer):
    """
    Report serializer with anonymity safeguards.
    Never expose access_token in list views.
    """

    cycle_uuid = serializers.UUIDField(source="cycle.uuid", read_only=True)
    reviewee_name = serializers.CharField(source="cycle.reviewee.name", read_only=True)
    anonymity_threshold = serializers.IntegerField(
        source="cycle.organization.min_responses_for_anonymity",
        read_only=True,
        help_text="The answers a reviewer group needs before Blik's own reports show its results: the organization's "
        "current setting. Groups of the kind self and manager are exempt.",
    )
    pdf_url = serializers.SerializerMethodField()
    pdf_expires_at = serializers.DateTimeField(read_only=True)

    class Meta:
        model = Report
        fields = [
            "uuid",
            "cycle_uuid",
            "reviewee_name",
            "anonymity_threshold",
            "generated_at",
            "available",
            "access_token",
            "access_token_expires",
            "last_accessed",
            "access_count",
            "pdf_url",
            "pdf_generated_at",
            "pdf_expires_at",
            "report_data",
        ]
        read_only_fields = fields  # All fields are read-only

    def get_pdf_url(self, obj) -> str | None:
        """Where to download the PDF; the endpoint builds it when none is stored. Null for an unavailable report."""
        if not obj.available:
            return None
        return get_absolute_url("api:report-pdf", uuid=obj.uuid)

    def to_representation(self, instance):
        """
        Conditionally hide sensitive data in list views.
        """
        data = super().to_representation(instance)

        # In list views, don't expose access token or full report data
        if self.context.get("view") and hasattr(self.context["view"], "action"):
            if self.context["view"].action == "list":
                data.pop("access_token", None)
                data.pop("report_data", None)  # Too large for lists

        # The same anonymized data as the web report, with texts instead of codes
        if "report_data" in data:
            data["report_data"] = display_report_data(instance)
            if not may_read_hidden_groups(self.context["request"]):
                leave_out_hidden_numbers(data["report_data"])

        return data


# =============================================================================
# WEBHOOK SERIALIZERS
# =============================================================================


class WebhookEndpointSerializer(serializers.ModelSerializer):
    """Serializer for webhook endpoints."""

    class Meta:
        model = WebhookEndpoint
        fields = [
            "uuid",
            "name",
            "url",
            "events",
            "is_active",
            "secret",
            "last_triggered_at",
            "success_count",
            "failure_count",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "uuid",
            "secret",
            "last_triggered_at",
            "success_count",
            "failure_count",
            "created_at",
            "updated_at",
        ]

    def create(self, validated_data):
        """Auto-set organization and created_by."""
        validated_data["organization"] = self.context["request"].organization
        validated_data["created_by"] = self.context["request"].user
        return super().create(validated_data)


class WebhookDeliverySerializer(serializers.ModelSerializer):
    """Serializer for webhook delivery logs."""

    is_successful = serializers.BooleanField(read_only=True)

    class Meta:
        model = WebhookDelivery
        fields = [
            "id",
            "event_type",
            "created_at",
            "delivered_at",
            "status_code",
            "error_message",
            "attempt_count",
            "is_successful",
        ]
        read_only_fields = fields  # All fields are read-only


# =============================================================================
# API TOKEN SERIALIZERS
# =============================================================================


class APITokenSerializer(serializers.ModelSerializer):
    """
    Serializer for API tokens.
    Only show token value on creation.
    """

    class Meta:
        model = APIToken
        fields = [
            "uuid",
            "name",
            "token",
            "permissions",
            "is_active",
            "expires_at",
            "last_used_at",
            "rate_limit",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["uuid", "token", "last_used_at", "created_at", "updated_at"]

    def to_representation(self, instance):
        """
        Hide token value except on creation.
        """
        data = super().to_representation(instance)

        # The token itself exists only right after creation; later only its prefix
        raw = getattr(instance, "raw_token", None)
        data["token"] = raw if raw and self.context.get("show_token", False) else f"{instance.prefix}..."

        return data

    def create(self, validated_data):
        """Auto-set organization and created_by."""
        validated_data["organization"] = self.context["request"].organization
        validated_data["created_by"] = self.context["request"].user

        # Set flag to show full token on creation
        self.context["show_token"] = True

        return super().create(validated_data)
