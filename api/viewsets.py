"""
DRF ViewSets for Blik API.

These viewsets provide CRUD operations for all models with proper
organization scoping and permission checks.
"""
from rest_framework import viewsets, filters, status
from rest_framework.decorators import action
from rest_framework.generics import get_object_or_404
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from django.db.models import Count, Q
from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django_filters.rest_framework import DjangoFilterBackend, FilterSet, UUIDFilter
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, extend_schema_view, OpenApiParameter, OpenApiExample

from accounts.models import Reviewee
from core.languages import request_language
from reviews.groups import BUILT_IN, built_in_rows, collected, group_from_row
from reviews.models import ReviewCycle, ReviewerGroup, ReviewerToken
from questionnaires.answer_options import OPTION_TYPES, resolve_answer
from questionnaires.models import Question, QuestionSection, Questionnaire
from questionnaires.ordering import save_layout
from reports.models import Report
from reports.pdf import pdf_response, store_report_pdf, stored_pdf_bytes

from .serializers import (
    RevieweeSerializer,
    RevieweeListSerializer,
    ReviewCycleSerializer,
    ReviewCycleCreateSerializer,
    ReviewCycleListSerializer,
    GroupSerializer,
    QuestionDescriptionsSerializer,
    QuestionSerializer,
    QuestionnaireSerializer,
    QuestionnaireListSerializer,
    ReportSerializer,
    WebhookEndpointSerializer,
    WebhookDeliverySerializer,
    APITokenSerializer,
)
from .models import WebhookEndpoint, WebhookDelivery, APIToken
from .permissions import (
    TokenScopeMixin,
    IsOrganizationMember,
    CanManageOrganization,
    CanManageAPITokens,
    CanManageQuestionnaires,
    CanCreateCycles,
    CanViewAllReports,
    visible_to,
)

LANGUAGE_PARAMETER = OpenApiParameter(
    name="lang",
    type=str,
    location=OpenApiParameter.QUERY,
    description="Language of the questionnaire texts, e.g. de. Defaults to the Accept-Language header, "
    "then to the organization's default language. Texts not translated into it are in the source language.",
)


def get_request_language(request):
    """
    The language the client asks for with ?lang=, else its Accept-Language, else the organization's default.

    The language middleware cannot pick it: it runs before the API token tells which organization is asking.
    """

    return request_language(request, request.query_params.get("lang"), organization=request.organization)


class RequestLanguageMixin:
    """Serves its texts, those of questionnaires included, in the language from get_request_language()."""

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        translation.activate(get_request_language(request))

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "language": translation.get_language()}


class GroupViewSet(RequestLanguageMixin, TokenScopeMixin, viewsets.ViewSet):
    api_resource = "cycles"
    permission_classes = [IsOrganizationMember]

    @extend_schema(
        tags=["groups"],
        responses=GroupSerializer(many=True),
        parameters=[LANGUAGE_PARAMETER],
    )
    def list(self, request):
        rows = list(request.organization.reviewer_groups.all())
        if not rows:
            rows = [ReviewerGroup(**row) for row in built_in_rows()]
        data = [{
            "code": "self", "name": str(BUILT_IN[0].label), "kind": "self",
            "colour": None, "order": 0, "is_on": True,
        }]
        for row in rows:
            group = group_from_row(row)
            data.append({
                "code": group.code, "name": str(group.label), "kind": group.kind,
                "colour": group.colour, "order": row.position, "is_on": row.is_on,
            })
        return Response(GroupSerializer(data, many=True).data)


# =============================================================================
# REVIEWEE VIEWSET
# =============================================================================


@extend_schema_view(
    list=extend_schema(
        tags=["reviewees"],
        description="List all reviewees in your organization. Returns UUIDs instead of integer IDs for security.",
    ),
    create=extend_schema(
        tags=["reviewees"],
        description="Create a new reviewee",
        examples=[
            OpenApiExample(
                name="create_reviewee_example",
                summary="Create a new reviewee",
                description="Create a reviewee with name, email, and optional department",
                value={
                    "name": "John Doe",
                    "email": "john.doe@example.com",
                    "department": "Engineering",
                    "is_active": True
                }
            )
        ]
    ),
    retrieve=extend_schema(
        tags=["reviewees"],
        description="Get reviewee details by UUID",
        parameters=[
            OpenApiParameter(
                name="uuid",
                type=str,
                location=OpenApiParameter.PATH,
                description="UUID of the reviewee (e.g., 7a44880e-2f99-4593-b3a7-58109af8a468)"
            )
        ]
    ),
    update=extend_schema(
        tags=["reviewees"],
        description="Update reviewee information by UUID",
    ),
    destroy=extend_schema(
        tags=["reviewees"],
        description="Soft-delete reviewee (mark as inactive) by UUID",
    ),
)
class RevieweeViewSet(TokenScopeMixin, viewsets.ModelViewSet):
    """
    API endpoints for managing reviewees (people being reviewed).

    Permissions:
    - All operations require organization membership
    - Create/Update/Delete require organization management permission
    """

    api_resource = "reviewees"
    permission_classes = [IsOrganizationMember, CanManageOrganization]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["is_active", "department"]
    search_fields = ["name", "email", "department"]
    ordering_fields = ["name", "email", "created_at"]
    ordering = ["name"]
    lookup_field = "uuid"

    def get_serializer_class(self):
        """Use minimal serializer for list view."""
        if self.action == "list":
            return RevieweeListSerializer
        return RevieweeSerializer

    def get_queryset(self):
        """
        Always filter by organization.
        Annotate with review count for list view.
        """
        org = self.request.organization
        qs = Reviewee.objects.for_organization(org)

        if self.action == "list":
            qs = qs.annotate(review_count=Count("review_cycles"))
            if self.request.query_params.get("include_reviewers") != "true":
                qs = qs.filter(is_reviewee=True)

        return qs

    def perform_destroy(self, instance):
        """
        Soft delete by marking inactive.
        Hard delete requires separate permission and manual operation.
        """
        instance.is_active = False
        instance.save()

    @extend_schema(
        tags=["reviewees"],
        description="Get all review cycles for this reviewee",
    )
    @action(detail=True, methods=["get"])
    def cycles(self, request, uuid=None):
        """
        Get all review cycles for this reviewee.

        GET /api/v1/reviewees/{id}/cycles/
        """
        reviewee = self.get_object()
        cycles = (
            ReviewCycle.objects.filter(reviewee=reviewee)
            .select_related("questionnaire", "created_by")
            .prefetch_related("tokens")
        )

        serializer = ReviewCycleListSerializer(cycles, many=True)
        return Response(serializer.data)

    @extend_schema(
        tags=["reviewees"],
        description="Create multiple reviewees at once",
        request={
            "application/json": {
                "type": "object",
                "properties": {
                    "reviewees": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "email": {"type": "string", "format": "email"},
                                "department": {"type": "string"},
                            },
                        },
                    }
                },
            }
        },
    )
    @action(detail=False, methods=["post"])
    def bulk_create(self, request):
        """
        Create multiple reviewees at once.

        POST /api/v1/reviewees/bulk_create/
        Body: {"reviewees": [{"name": "...", "email": "...", "department": "..."}, ...]}
        """
        reviewees_data = request.data.get("reviewees", [])

        if not reviewees_data:
            return Response(
                {"error": "No reviewees provided"}, status=status.HTTP_400_BAD_REQUEST
            )

        created = []
        errors = []

        for data in reviewees_data:
            serializer = RevieweeSerializer(data=data, context={"request": request})
            try:
                serializer.is_valid(raise_exception=True)
                serializer.save()
                created.append(serializer.data)
            except ValidationError as e:
                errors.append({"data": data, "errors": e.detail})

        response_status = status.HTTP_201_CREATED if created else status.HTTP_400_BAD_REQUEST

        return Response(
            {
                "created": created,
                "errors": errors,
                "summary": {
                    "total": len(reviewees_data),
                    "created": len(created),
                    "failed": len(errors),
                },
            },
            status=response_status,
        )


# =============================================================================
# REVIEW CYCLE VIEWSET
# =============================================================================


class ReviewCycleFilter(FilterSet):
    reviewee = UUIDFilter(field_name="reviewee__uuid")

    class Meta:
        model = ReviewCycle
        fields = ["status", "reviewee"]


@extend_schema_view(
    list=extend_schema(
        tags=["cycles"],
        description="List all review cycles in your organization. Returns UUIDs instead of integer IDs for security.",
    ),
    create=extend_schema(
        tags=["cycles"],
        description="Create a new review cycle. Use UUIDs for reviewee and questionnaire references.",
        examples=[
            OpenApiExample(
                name="create_cycle_example",
                summary="Create cycle with reviewers",
                description="Create a review cycle with reviewer emails by category. Use UUIDs for reviewee and questionnaire.",
                value={
                    "reviewee": "7a44880e-2f99-4593-b3a7-58109af8a468",
                    "questionnaire": "f3d7c2a1-8b9e-4f5a-9c1d-2e3f4a5b6c7d",
                    "reviewer_emails": {
                        "self": ["reviewee@example.com"],
                        "peer": ["peer1@example.com", "peer2@example.com"],
                        "manager": ["manager@example.com"],
                        "direct_report": ["report1@example.com"]
                    },
                    "send_invitations": True
                }
            )
        ]
    ),
    retrieve=extend_schema(
        tags=["cycles"],
        description="Get cycle details with completion stats by UUID",
        parameters=[
            OpenApiParameter(
                name="uuid",
                type=str,
                location=OpenApiParameter.PATH,
                description="UUID of the cycle"
            )
        ]
    ),
    update=extend_schema(
        tags=["cycles"],
        description="Update review cycle by UUID",
    ),
    destroy=extend_schema(
        tags=["cycles"],
        description="Delete review cycle by UUID",
    ),
)
class ReviewCycleViewSet(TokenScopeMixin, viewsets.ModelViewSet):
    """
    API endpoints for managing review cycles.

    Permissions:
    - List/Retrieve: All organization members
    - Create: Requires can_create_cycles_for_others
    - Update/Delete: Organization admins only
    """

    api_resource = "cycles"
    permission_classes = [IsOrganizationMember]
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_class = ReviewCycleFilter
    ordering_fields = ["created_at", "updated_at"]
    ordering = ["-created_at"]
    lookup_field = "uuid"

    def get_serializer_class(self):
        """Select serializer based on action."""
        if self.action == "create":
            return ReviewCycleCreateSerializer
        elif self.action == "list":
            return ReviewCycleListSerializer
        return ReviewCycleSerializer

    def get_queryset(self):
        """
        Filter by organization via reviewee relationship, then by what this
        user may see: non-admins only get cycles where they are the reviewee.
        """
        org = self.request.organization
        return visible_to(
            self.request,
            ReviewCycle.objects.for_organization(org)
            .select_related("reviewee", "questionnaire", "created_by", "report")
            .prefetch_related("tokens", "groups"),
        )

    def get_permissions(self):
        """
        Dynamic permission based on action.
        """
        if self.action == "create":
            return [IsOrganizationMember(), CanCreateCycles()]
        elif self.action in ["update", "partial_update", "destroy"]:
            return [IsOrganizationMember(), CanManageOrganization()]
        return [IsOrganizationMember()]

    def perform_create(self, serializer):
        from subscriptions.utils import NoCycleCredits, ReviewerLimit
        try:
            serializer.save()
        except (NoCycleCredits, ReviewerLimit) as e:
            raise ValidationError({'detail': str(e)})

    def perform_update(self, serializer):
        was_open = serializer.instance.status != 'completed'
        cycle = serializer.save()
        if was_open and cycle.status == 'completed':
            cycle.remember_invited()

    @extend_schema(
        tags=["cycles"],
        description="Queue reminder emails to incomplete reviewers. They go out within about five minutes, "
        "one email per reviewer. `queued` is the number of reminders put in the queue; `sent` repeats it for "
        "clients of earlier releases.",
        request={
            "application/json": {
                "type": "object",
                "properties": {
                    "token_ids": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": "Optional list of token IDs to send reminders to",
                    }
                },
            }
        },
    )
    @action(detail=True, methods=["post"])
    def send_reminders(self, request, uuid=None):
        """
        Queue reminder emails to incomplete reviewers.

        POST /api/v1/cycles/{id}/send_reminders/
        Body: {"token_ids": [1, 2, 3]}  # Optional, all pending if not provided
        """
        from reviews.outbox import queue_reminders

        cycle = self.get_object()
        token_ids = request.data.get("token_ids") or None

        pending_tokens = cycle.tokens.filter(completed_at__isnull=True)
        if token_ids:
            pending_tokens = pending_tokens.filter(id__in=token_ids)

        queued = queue_reminders(pending_tokens)

        return Response({"queued": queued, "sent": queued, "total_pending": pending_tokens.count(), "errors": []})

    @extend_schema(
        tags=["cycles"],
        description="Mark the cycle as complete and build its report now. The report.generated webhook fires "
        "before cycle.completed here, because the report is built first. The response holds report_uuid "
        "(for GET /reports/{uuid}/) and report_url, the reviewee's link to the report, the same as the "
        "webhook's access_url. report_id (an integer) is deprecated and goes away in a later release.",
    )
    @action(detail=True, methods=["post"])
    def complete(self, request, uuid=None):
        """
        Manually mark cycle as complete and generate report.

        POST /api/v1/cycles/{id}/complete/
        """
        cycle = self.get_object()

        if cycle.status == "completed":
            return Response({"error": "Cycle already completed"}, status=status.HTTP_400_BAD_REQUEST)

        # Generate report
        from reports.services import generate_report

        report = generate_report(cycle)

        cycle.remember_invited()

        # Update cycle status
        cycle.status = "completed"
        cycle.save()

        return Response(
            {
                "message": "Cycle completed",
                "report_id": report.id,  # deprecated: use report_uuid
                "report_uuid": str(report.uuid),
                "report_url": report.reviewee_url,
            }
        )

    @extend_schema(
        tags=["cycles"],
        description="Submit responses for a review cycle using a reviewer token",
        request={
            'application/json': {
                'type': 'object',
                'properties': {
                    'token': {
                        'type': 'string',
                        'format': 'uuid',
                        'description': 'Reviewer token UUID'
                    },
                    'responses': {
                        'type': 'array',
                        'items': {
                            'type': 'object',
                            'properties': {
                                'question_uuid': {
                                    'type': 'string',
                                    'format': 'uuid',
                                    'description': 'Question UUID'
                                },
                                'value': {
                                    'oneOf': [
                                        {'type': 'integer'},
                                        {'type': 'string'},
                                        {'type': 'array', 'items': {'type': 'string'}}
                                    ],
                                    'description': 'Answer value (int for ratings, string for text, array for multiple choice)'
                                }
                            },
                            'required': ['question_uuid', 'value']
                        }
                    }
                },
                'required': ['token', 'responses']
            }
        },
        responses={
            200: {
                'type': 'object',
                'properties': {
                    'message': {'type': 'string'},
                    'count': {'type': 'integer'}
                }
            },
            400: {'description': 'Token required or responses already submitted'},
            404: {'description': 'Invalid token'},
            410: {'description': 'Review cycle has been closed'}
        },
        examples=[
            OpenApiExample(
                'Rating responses',
                value={
                    "token": "7a11e37c-32f6-4027-a807-16c43dd21626",
                    "responses": [
                        {"question_uuid": "4da69a6f-2d8a-4461-a851-899b371e4956", "value": 4},
                        {"question_uuid": "bf9ff592-255c-443a-bc0b-ff377f543732", "value": 5}
                    ]
                },
                request_only=True
            )
        ]
    )
    @action(detail=True, methods=["post"])
    def submit_responses(self, request, uuid=None):
        """
        Submit responses for a review cycle using a token.
        """
        from reviews.models import ReviewerToken, Response as QuestionResponse
        from questionnaires.models import Question

        cycle = self.get_object()
        token_uuid = request.data.get('token')
        responses_data = request.data.get('responses', [])

        if not token_uuid:
            return Response({"error": "Token is required"}, status=status.HTTP_400_BAD_REQUEST)

        # Get and validate token
        try:
            reviewer_token = ReviewerToken.objects.get(token=token_uuid, cycle=cycle)
        except ReviewerToken.DoesNotExist:
            return Response({"error": "Invalid token"}, status=status.HTTP_404_NOT_FOUND)

        if reviewer_token.is_completed:
            return Response({"error": "Responses already submitted"}, status=status.HTTP_400_BAD_REQUEST)

        if cycle.status == 'completed':
            return Response(
                {"error": "This review cycle has been closed"},
                status=status.HTTP_410_GONE
            )

        # Get all questions for validation
        questions = Question.objects.filter(section__questionnaire=cycle.questionnaire).prefetch_related('options')
        question_dict = {str(q.uuid): q for q in questions}

        # Validate every answer before creating any, so a rejected request leaves no partial set of responses behind
        answers = []
        for resp_data in responses_data:
            question_uuid = resp_data.get('question_uuid')
            value = resp_data.get('value')

            if not question_uuid or question_uuid not in question_dict:
                continue

            question = question_dict[question_uuid]

            # Clients may send the option id or its label; both are stored as the id
            if question.question_type in OPTION_TYPES:
                options = list(question.options.all())
                given = value if isinstance(value, list) else [value]
                resolved = [resolve_answer(options, answer) for answer in given]

                if None in resolved:
                    return Response(
                        {'error': f'Invalid option for question {question_uuid}'},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                if isinstance(value, list):
                    value = resolved
                else:
                    [value] = resolved

            answers.append((question, value))

        created_responses = [
            QuestionResponse.objects.create(
                cycle=cycle,
                question=question,
                token=reviewer_token,
                category=reviewer_token.category,
                answer_data={'value': value}
            )
            for question, value in answers
        ]

        # Mark token as completed
        reviewer_token.completed_at = timezone.now()
        reviewer_token.save()

        return Response({
            "message": "Responses submitted successfully",
            "count": len(created_responses)
        })

    @extend_schema(
        tags=["cycles"],
        description="Get the full questionnaire for this cycle, personalized with the reviewee's name",
        parameters=[LANGUAGE_PARAMETER],
        responses=QuestionnaireSerializer,
    )
    @action(detail=True, methods=["get"])
    def questionnaire(self, request, uuid=None):
        """
        Get questionnaire with questions personalized for the reviewee.

        GET /api/v1/cycles/{id}/questionnaire/
        """
        cycle = self.get_object()
        serializer = QuestionnaireSerializer(
            cycle.questionnaire,
            context={
                **self.get_serializer_context(),
                "reviewee_name": cycle.reviewee.name,
                "language": get_request_language(request),
            },
        )
        return Response(serializer.data)

    @extend_schema(
        tags=["cycles"],
        description="Get detailed progress information including per-category stats",
    )
    @action(detail=True, methods=["get"])
    def progress(self, request, uuid=None):
        """
        Get detailed progress information.

        GET /api/v1/cycles/{id}/progress/
        """
        cycle = self.get_object()
        tokens = cycle.tokens.all()

        by_category = {}
        for group in collected(cycle):
            cat_tokens = [t for t in tokens if t.category == group.code]
            by_category[group.code] = {
                "total": len(cat_tokens),
                "completed": sum(1 for t in cat_tokens if t.is_completed),
                "claimed": sum(1 for t in cat_tokens if t.claimed_at),
                "invited": sum(1 for t in cat_tokens if t.invitation_sent_at),
            }

        return Response(
            {
                "cycle_id": cycle.id,
                "status": cycle.status,
                "overall": {
                    "total": len(tokens),
                    "completed": sum(1 for t in tokens if t.is_completed),
                    "percentage": (
                        round(sum(1 for t in tokens if t.is_completed) / len(tokens) * 100, 1)
                        if tokens
                        else 0
                    ),
                },
                "by_category": by_category,
            }
        )


# =============================================================================
# QUESTIONNAIRE VIEWSET
# =============================================================================


@extend_schema_view(
    list=extend_schema(
        tags=["questionnaires"],
        description="List available questionnaires",
        parameters=[LANGUAGE_PARAMETER],
    ),
    retrieve=extend_schema(
        tags=["questionnaires"],
        description="Get questionnaire details with all questions",
        parameters=[LANGUAGE_PARAMETER],
    ),
)
class QuestionnaireViewSet(TokenScopeMixin, RequestLanguageMixin, viewsets.ReadOnlyModelViewSet):
    """
    API endpoints for questionnaires.

    Returns org-specific questionnaires + shared templates. Only the order of sections and questions and the
    descriptions of rating values can be changed here, and only in the organization's own questionnaires; everything
    else is edited in the admin UI.
    """

    # The actions that change a questionnaire
    edit_actions = ["reorder", "update_question"]

    api_resource = "questionnaires"
    permission_classes = [IsOrganizationMember]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["name", "description"]
    ordering = ["name"]
    lookup_field = "uuid"

    def get_serializer_class(self):
        """Use minimal serializer for list view."""
        if self.action == "list":
            return QuestionnaireListSerializer
        return QuestionnaireSerializer

    def get_permissions(self):
        """Changing a questionnaire takes the permission to manage questionnaires."""

        if self.action in self.edit_actions:
            return [*super().get_permissions(), CanManageQuestionnaires()]

        return super().get_permissions()

    def get_queryset(self):
        """
        Return org questionnaires + shared templates; shared templates cannot be changed.
        """
        org = self.request.organization
        owners = Q(organization=org)

        if self.action not in self.edit_actions:
            owners |= Q(organization__isnull=True)

        return (
            Questionnaire.objects.filter(owners, is_active=True)
            .prefetch_related(*Questionnaire.translation_lookups())
            .order_by("name")
        )

    @extend_schema(
        tags=["questionnaires"],
        description="Put the sections, and the questions in them, in a new order. Every section and question of the "
        "questionnaire must be listed once; a question listed under another section moves there.",
        request={
            "application/json": {
                "type": "object",
                "properties": {
                    "sections": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "uuid": {"type": "string", "format": "uuid"},
                                "questions": {"type": "array", "items": {"type": "string", "format": "uuid"}},
                            },
                        },
                    }
                },
            }
        },
    )
    @action(detail=True, methods=["post"])
    def reorder(self, request, uuid=None):
        """
        POST /api/v1/questionnaires/{uuid}/reorder/
        Body: {"sections": [{"uuid": "...", "questions": ["...", "..."]}, ...]}
        """
        questionnaire = self.get_object()
        section_ids = {f"{key}": id for key, id in questionnaire.sections.values_list("uuid", "id")}
        question_ids = {
            f"{key}": id for key, id in Question.objects.filter(section__questionnaire=questionnaire).values_list("uuid", "id")
        }

        try:
            save_layout(questionnaire, [
                {
                    "section": section_ids[f"{entry['uuid']}"],
                    "questions": [question_ids[f"{question}"] for question in entry["questions"]],
                }
                for entry in request.data["sections"]
            ])
        except (KeyError, TypeError, ValueError):
            raise ValidationError(
                {"sections": [_("List every section and question of the questionnaire once, by UUID.")]}
            )

        return Response({
            "sections": [
                {"uuid": section.uuid, "questions": [question.uuid for question in section.questions.all()]}
                # Not the sections prefetched with the questionnaire: those still have the old order
                for section in QuestionSection.objects.filter(questionnaire=questionnaire).prefetch_related("questions")
            ]
        })

    @extend_schema(
        tags=["questionnaires"],
        description="Change a question. For now only the descriptions of the values of a rating question can be "
        'changed, as texts by value: {"descriptions": {"1": "Almost never on time"}}. Empty texts are left out.',
        request=QuestionDescriptionsSerializer,
        responses=QuestionSerializer,
        parameters=[OpenApiParameter("question_uuid", OpenApiTypes.UUID, OpenApiParameter.PATH)],
    )
    @action(detail=True, methods=["patch"], url_path=r"questions/(?P<question_uuid>[^/.]+)")
    def update_question(self, request, uuid=None, question_uuid=None):
        """PATCH /api/v1/questionnaires/{uuid}/questions/{question_uuid}/"""
        question = get_object_or_404(Question, uuid=question_uuid, section__questionnaire=self.get_object())
        serializer = QuestionDescriptionsSerializer(question, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()

        return Response(QuestionSerializer(question).data)


# =============================================================================
# REPORT VIEWSET
# =============================================================================


REPORT_TIMING = (
    "A report is built by a cron job up to about 5 minutes after the last submission completes the cycle, "
    "so right after cycle.completed the report can still be a 404: poll report_uuid on the cycle, or wait "
    "for the report.generated webhook. "
)


@extend_schema_view(
    list=extend_schema(
        tags=["reports"],
        description="List all reports (access tokens and report data hidden). Filter with ?cycle__uuid=. "
        + REPORT_TIMING,
    ),
    retrieve=extend_schema(
        tags=["reports"],
        description="Get the full report with its data, access token and PDF fields. pdf_url is where to download "
        "the PDF, pdf_expires_at when the stored file is deleted (the download endpoint builds it again). "
        "A reviewer group with fewer answers to a question than anonymity_threshold has insufficient: true in "
        "by_section. Its avg and count stay in the data, its single answers do not. Blik's own reports hide such a "
        "group; a report that you build yourself has to do that itself. "
        + REPORT_TIMING,
        parameters=[LANGUAGE_PARAMETER],
    ),
)
class ReportViewSet(TokenScopeMixin, RequestLanguageMixin, viewsets.ReadOnlyModelViewSet):
    """
    API endpoints for reports.

    Note: Access tokens are sensitive - only shown in detail view.
    """

    api_resource = "reports"
    permission_classes = [IsOrganizationMember]
    serializer_class = ReportSerializer
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ["available", "cycle__uuid"]
    ordering = ["-generated_at"]
    lookup_field = "uuid"

    def get_queryset(self):
        """
        Filter by organization, then by what this user may see. Without the
        second filter any org member could list colleagues' reports — and the
        detail view hands out access_token, which is an unauthenticated URL.
        """
        org = self.request.organization
        return visible_to(
            self.request,
            Report.objects.for_organization(org).select_related(
                "cycle__reviewee__organization", "cycle__questionnaire"
            ),
            email_field="cycle__reviewee__email",
        )

    @extend_schema(
        tags=["reports"],
        description="Recalculate the report from the current submissions and build its PDF again. "
        "Fires report.generated. Returns the refreshed report.",
    )
    @action(detail=True, methods=["post"], permission_classes=[IsOrganizationMember, CanManageOrganization])
    def regenerate(self, request, uuid=None):
        """
        Regenerate report with updated data.

        POST /api/v1/reports/{id}/regenerate/
        """
        report = self.get_object()

        # Regenerate
        from reports.services import generate_report

        new_report = generate_report(report.cycle)
        # generate_report drops the stored PDF, as it must never show replaced data
        store_report_pdf(new_report)

        serializer = self.get_serializer(new_report)
        return Response(serializer.data)

    @extend_schema(
        tags=["reports"],
        description="Download the report as a PDF, in the reviewee's language. Builds and stores the PDF "
        "when none is stored, for example after a regenerate or after the retention period.",
        responses={(200, "application/pdf"): OpenApiTypes.BINARY},
    )
    @action(detail=True, methods=["get"])
    def pdf(self, request, uuid=None):
        """
        Download the stored PDF, building it first when needed.

        GET /api/v1/reports/{uuid}/pdf/
        """
        report = self.get_object()
        if not report.has_valid_pdf():
            store_report_pdf(report)
        return pdf_response(report, stored_pdf_bytes(report))


# =============================================================================
# WEBHOOK VIEWSET
# =============================================================================


@extend_schema_view(
    list=extend_schema(
        tags=["webhooks"],
        description="List all webhook endpoints",
    ),
    create=extend_schema(
        tags=["webhooks"],
        description="Create a new webhook endpoint",
        examples=[
            OpenApiExample(
                name="create_webhook_example",
                summary="Create webhook endpoint",
                description="Create a webhook endpoint to receive event notifications",
                value={
                    "name": "Production Webhook",
                    "url": "https://api.example.com/webhooks/blik",
                    "events": ["cycle.created", "cycle.completed", "review.submitted"],
                    "is_active": True
                }
            )
        ]
    ),
    retrieve=extend_schema(
        tags=["webhooks"],
        description="Get webhook endpoint details",
    ),
    update=extend_schema(
        tags=["webhooks"],
        description="Update webhook endpoint",
    ),
    destroy=extend_schema(
        tags=["webhooks"],
        description="Delete webhook endpoint",
    ),
)
class WebhookEndpointViewSet(TokenScopeMixin, viewsets.ModelViewSet):
    """
    Manage webhook endpoints for event notifications.

    Permissions: Organization admins only
    """

    api_resource = "webhooks"
    permission_classes = [IsOrganizationMember, CanManageOrganization]
    serializer_class = WebhookEndpointSerializer
    lookup_field = "uuid"

    def get_queryset(self):
        """Filter by organization."""
        return WebhookEndpoint.objects.for_organization(self.request.organization)

    @extend_schema(
        tags=["webhooks"],
        description="Send test webhook event",
    )
    @action(detail=True, methods=["post"])
    def test(self, request, uuid=None):
        """
        Send test webhook event.

        POST /api/v1/webhooks/{id}/test/
        """
        endpoint = self.get_object()

        from .webhooks import send_webhook

        send_webhook(
            organization=endpoint.organization,
            event_type="test.event",
            payload={"message": "Test webhook from Blik API", "timestamp": timezone.now().isoformat()},
        )

        return Response({"message": "Test webhook sent"})

    @extend_schema(
        tags=["webhooks"],
        description="Get delivery history for this endpoint",
    )
    @action(detail=True, methods=["get"])
    def deliveries(self, request, uuid=None):
        """
        Get delivery history for this endpoint.

        GET /api/v1/webhooks/{id}/deliveries/
        """
        endpoint = self.get_object()
        deliveries = WebhookDelivery.objects.filter(endpoint=endpoint).order_by("-created_at")[:50]

        serializer = WebhookDeliverySerializer(deliveries, many=True)
        return Response(serializer.data)


# =============================================================================
# API TOKEN VIEWSET
# =============================================================================


@extend_schema_view(
    list=extend_schema(
        tags=["tokens"],
        description="List all API tokens (token values are masked)",
    ),
    create=extend_schema(
        tags=["tokens"],
        description="Create a new API token (token value shown only once)",
        examples=[
            OpenApiExample(
                name="create_token_example",
                summary="Create API token",
                description="Create a new API token with specific permissions and optional expiration",
                value={
                    "name": "Production API Token",
                    "permissions": ["read", "write"],
                    "is_active": True,
                    "expires_at": "2025-12-31T23:59:59Z",
                    "rate_limit": 1000
                }
            )
        ]
    ),
    retrieve=extend_schema(
        tags=["tokens"],
        description="Get API token details (token value is masked)",
    ),
    update=extend_schema(
        tags=["tokens"],
        description="Update API token (cannot change token value)",
    ),
    destroy=extend_schema(
        tags=["tokens"],
        description="Delete API token (revoke access)",
    ),
)
class APITokenViewSet(TokenScopeMixin, viewsets.ModelViewSet):
    """
    Manage API tokens for authentication.

    Permissions: Organization admins with API access only

    IMPORTANT: Token values are only shown once upon creation.
    After creation, tokens are masked for security.
    """

    api_resource = "tokens"
    permission_classes = [IsOrganizationMember, CanManageAPITokens]
    serializer_class = APITokenSerializer
    lookup_field = "uuid"

    def get_queryset(self):
        """Filter by organization."""
        return APIToken.objects.for_organization(self.request.organization)
