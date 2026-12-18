import uuid
from django.db import models, transaction
from django.core.exceptions import ValidationError
from django.contrib.auth.models import User
from django.utils.translation import gettext_lazy as _
from core.models import TimeStampedModel
from core.managers import ReviewCycleManager, ReviewerTokenManager, ResponseManager
from accounts.models import Reviewee
from questionnaires.models import Questionnaire, Question
from reviews.groups import (
    BUILT_IN, SELF, built_in_rows, by_code, collected, forget_groups, groups_for, label_of, organization_group_rows,
)
# Imported from here by older code and the tests: the order feedback categories are collected, shown and reported in.
from reviews.groups import CATEGORY_ORDER  # noqa: F401


class ReviewerGroup(TimeStampedModel):
    organization = models.ForeignKey('core.Organization', on_delete=models.CASCADE, related_name='reviewer_groups')
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=40, blank=True)
    names = models.JSONField(default=dict, blank=True)
    kind = models.CharField(max_length=20)
    colour = models.CharField(max_length=20)
    position = models.PositiveSmallIntegerField()
    is_on = models.BooleanField(default=True)

    class Meta:
        db_table = 'reviewer_groups'
        ordering = ['position', 'pk']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'code'], name='unique_reviewer_group_code'),
        ]


class Campaign(TimeStampedModel):
    """Administrative grouping of individual review cycles."""

    organization = models.ForeignKey(
        'core.Organization',
        on_delete=models.CASCADE,
        related_name='campaigns',
        verbose_name=_('organization'),
    )

    name = models.CharField(
        _('name'),
        max_length=255,
    )

    description = models.TextField(
        _('description'),
        blank=True,
    )

    start_date = models.DateField(
        _('start date'),
        null=True,
        blank=True,
    )

    end_date = models.DateField(
        _('end date'),
        null=True,
        blank=True,
    )

    is_archived = models.BooleanField(
        _('archived'),
        default=False,
    )

    class Meta:
        db_table = 'campaigns'
        ordering = ['-created_at']
        verbose_name = _('campaign')
        verbose_name_plural = _('campaigns')

    def __str__(self):
        return self.name


class ReviewCycle(TimeStampedModel):
    """360 feedback review cycle for a reviewee"""

    STATUS_CHOICES = [
        ('active', _('Active')),
        ('completed', _('Completed')),
    ]

    # Public UUID for external references (API, URLs)
    uuid = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False,
        db_index=True,
        help_text=_('Public identifier for API and URL usage (non-enumerable)'),
        verbose_name=_('UUID')
    )

    reviewee = models.ForeignKey(
        Reviewee,
        on_delete=models.CASCADE,
        related_name='review_cycles',
        verbose_name=_('reviewee')
    )
    campaign = models.ForeignKey(
        'reviews.Campaign',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='review_cycles',
        verbose_name=_('campaign'),
    )

    questionnaire = models.ForeignKey(
        Questionnaire,
        on_delete=models.PROTECT,
        related_name='review_cycles',
        verbose_name=_('questionnaire')
    )
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='created_review_cycles',
        verbose_name=_('created by')
    )
    status = models.CharField(_('status'), max_length=20, choices=STATUS_CHOICES, default='active')
    # Who was invited, per group: {group code: [address, ...]}. None means "no list":
    # the review is open, or it was closed before the list existed, or it was created
    # as completed (the import, the sample report). A review that an API client opens
    # again keeps its list, and a later close joins the new places with it. Code must
    # never fill it from the places left after closing, because closing deletes the
    # places that nobody opened.
    invited_addresses = models.JSONField(null=True, default=None, editable=False)
    close_check_sent_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=_('When the close check-in email was sent to the reviewee'),
        verbose_name=_('close check sent at')
    )

    report_finalized_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=_('When the cycle was finalised and its report emailed'),
        verbose_name=_('report finalized at')
    )

    # The outbox for the reviewee's "links to share" email, sent by the send_queued_invitations
    # cron like the reviewer invitations. It is the one email that belongs to the cycle, not to
    # a token: a cycle without a self-assessment has no token addressed to the reviewee.
    # Whether this cycle sends that email at all. The form that starts the cycle decides; without
    # a choice, save() copies the organization's default. None only before the first save.
    send_links_email = models.BooleanField(
        null=True,
        blank=True,
        help_text=_('Whether the reviewee gets the links-to-share email when the cycle starts'),
        verbose_name=_('send links email')
    )
    links_email_queued_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=_('When the links-to-share email to the reviewee was put in the outbox. Empty once it is sent.'),
        verbose_name=_('links email queued at')
    )
    links_email_error = models.TextField(
        blank=True,
        default='',
        help_text=_('Why the last attempt to send the links-to-share email failed'),
        verbose_name=_('links email error')
    )
    links_email_attempts = models.PositiveSmallIntegerField(
        default=0,
        help_text=_('Failed attempts to send the links-to-share email'),
        verbose_name=_('links email attempts')
    )

    # Whether the reviewee gets the report by email when this cycle closes. None: nobody chose
    # for this cycle, so it follows Organization.auto_send_report_email at the moment it closes.
    # An admin or HR chooses on the cycle page until the cycle closes.
    send_report_email = models.BooleanField(
        null=True,
        blank=True,
        help_text=_('Whether the reviewee gets the report by email when the cycle closes. Empty: the setting of the organization.'),
        verbose_name=_('send report email')
    )

    @property
    def closes_by_itself(self):
        """The review has places and every place has an address: it closes after the last answer.
        A place for the shared link (no address) keeps it open for new reviewers."""
        tokens = self.tokens.all()
        return tokens.exists() and not tokens.filter(reviewer_email__isnull=True).exists()

    @property
    def organization(self):
        """Get organization through reviewee relationship"""
        return self.reviewee.organization

    @property
    def sends_report_email(self):
        if self.send_report_email is None:
            return self.organization.auto_send_report_email
        return self.send_report_email

    @property
    def report_email_outcome(self):
        if not self.sends_report_email:
            return 'off'
        if not self.reviewee.email:
            return 'no_address'
        return 'pdf' if self.organization.attach_report_pdf else 'link'

    include_self = property(lambda self: self.collects('self'),
                            lambda self, value: self.collect({'include_self': value}))
    include_peer = property(lambda self: self.collects('peer'),
                            lambda self, value: self.collect({'include_peer': value}))
    include_manager = property(lambda self: self.collects('manager'),
                               lambda self, value: self.collect({'include_manager': value}))
    include_direct_report = property(lambda self: self.collects('direct_report'),
                                     lambda self, value: self.collect({'include_direct_report': value}))

    invitation_token_self = property(lambda self: self.get_invitation_token('self'))
    invitation_token_peer = property(lambda self: self.get_invitation_token('peer'))
    invitation_token_manager = property(lambda self: self.get_invitation_token('manager'))
    invitation_token_direct_report = property(lambda self: self.get_invitation_token('direct_report'))

    objects = ReviewCycleManager()

    class Meta:
        verbose_name = _('review cycle')
        verbose_name_plural = _('review cycles')
        db_table = 'review_cycles'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.reviewee.name} - {self.created_at.strftime('%Y-%m-%d')}"

    def save(self, *args, **kwargs):
        """On creation: copy the groups and pay for the cycle in one transaction."""

        # A campaign must belong to the reviewee's organisation.
        # Validate before creating the cycle or consuming credits.
        if self.campaign_id is not None:
            if self.campaign.organization_id != self.reviewee.organization_id:
                raise ValidationError({
                    'campaign': _(
                        'The campaign must belong to the same '
                        'organisation as the reviewee.'
                    )
                })

        flags = getattr(self, '_collection_flags', {})
        if not self._state.adding:
            with transaction.atomic():
                super().save(*args, **kwargs)
                if flags:
                    changed = []
                    for row in self._group_rows:
                        if f'include_{row.code}' in flags:
                            row.collected = flags[f'include_{row.code}']
                            changed.append(row)
                    CycleGroup.objects.bulk_update(changed, ['collected'])
            flags.clear()
            return

        organization = self.reviewee.organization
        groups = groups_for(organization)
        organization_rows = organization_group_rows(organization) or [ReviewerGroup(**row) for row in built_in_rows()]
        positions = {row.code: row.position for row in organization_rows}
        colours = {row.code: row.colour for row in organization_rows}
        if self.send_links_email is None:
            self.send_links_email = organization.send_reviewee_links_email

        # Every creation path goes through here, so this is the only place the
        # single-round credit is charged. One transaction: a failed insert
        # gives the credit back. Imported lazily; subscriptions imports accounts.
        from subscriptions.utils import consume_cycle_credits
        with transaction.atomic():
            consume_cycle_credits(organization)
            super().save(*args, **kwargs)
            rows = [
                CycleGroup(
                    cycle=self, code=group.code, name=group.name, names=dict(group.names), kind=group.kind,
                    colour='' if group.is_self else colours[group.code],
                    position=0 if group.is_self else positions[group.code],
                    collected=flags.get(f'include_{group.code}', True),
                )
                for group in groups
            ]
            CycleGroup.objects.bulk_create(rows)
        self._cycle_group_rows = rows
        flags.clear()

    @property
    def _group_rows(self):
        if not hasattr(self, '_cycle_group_rows'):
            self._cycle_group_rows = list(self.groups.all()) if not self._state.adding else []
        return self._cycle_group_rows

    def refresh_from_db(self, using=None, fields=None, from_queryset=None):
        super().refresh_from_db(using=using, fields=fields, from_queryset=from_queryset)
        if fields is None:
            forget_groups(self)
            self._collection_flags = {}

    def collect(self, flags: dict) -> None:
        if not hasattr(self, '_collection_flags'):
            self._collection_flags = {}
        self._collection_flags.update(flags)

    @property
    def active_categories(self):
        """The categories this cycle collects, in report order."""
        return [group.code for group in collected(self)]

    def collects(self, code) -> bool:
        """Whether this cycle collects feedback for a category."""
        flags = getattr(self, '_collection_flags', {})
        if self._state.adding:
            return code in by_code(BUILT_IN) and flags.get(f'include_{code}', True)
        row = next((row for row in self._group_rows if row.code == code), None)
        return flags.get(f'include_{code}', row.collected) if row else False

    def remember_invited(self) -> None:
        """Write the addresses of the places that have one into `invited_addresses`.

        The pieces of code that close a review call this. `close_cycle` calls it
        before it deletes places. The new addresses join the list that is already
        there, so a second call loses nobody. Saves only the field `invited_addresses`.
        """
        from core.gdpr import DELETED_DOMAIN

        with transaction.atomic():
            # The stored list, under a row lock: this object can be older than the database.
            stored = ReviewCycle.objects.select_for_update().values_list('invited_addresses', flat=True).get(pk=self.pk)
            invited = {code: set(addresses) for code, addresses in (stored or {}).items()}
            rows = self.tokens.exclude(reviewer_email__isnull=True).exclude(reviewer_email='')
            rows = rows.exclude(reviewer_email__iendswith=DELETED_DOMAIN)
            for code, email in rows.values_list('category', 'reviewer_email'):
                invited.setdefault(code, set()).add(email.lower())
            self.invited_addresses = {code: sorted(addresses) for code, addresses in sorted(invited.items())}
            self.save(update_fields=['invited_addresses'])

    def get_invitation_token(self, code):
        """Get the invitation token for a specific category."""
        row = next((row for row in self._group_rows if row.code == code), None)
        return row.invitation_token if row else None


class CycleGroup(models.Model):
    cycle = models.ForeignKey(ReviewCycle, on_delete=models.CASCADE, related_name='groups')
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=40, blank=True)
    names = models.JSONField(default=dict, blank=True)
    kind = models.CharField(max_length=20)
    colour = models.CharField(max_length=20)
    position = models.PositiveSmallIntegerField()
    collected = models.BooleanField(default=True)
    invitation_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    class Meta:
        db_table = 'cycle_groups'
        ordering = ['position', 'pk']
        constraints = [
            models.UniqueConstraint(fields=['cycle', 'code'], name='unique_cycle_group_code'),
        ]


# After this many failed attempts the outbox cron gives up on a queued email; an admin sends it again.
MAX_EMAIL_ATTEMPTS = 5


class ReviewerToken(TimeStampedModel):
    """Anonymous token for reviewer access"""

    cycle = models.ForeignKey(
        ReviewCycle,
        on_delete=models.CASCADE,
        related_name='tokens',
        verbose_name=_('review cycle')
    )
    token = models.UUIDField(_('token'), default=uuid.uuid4, unique=True, editable=False, db_index=True)
    category = models.CharField(_('feedback category'), max_length=20)
    reviewer_email = models.EmailField(
        null=True,
        blank=True,
        help_text=_('Email to send invitation to (not stored with responses for anonymity)'),
        verbose_name=_('reviewer email')
    )
    invitation_sent_at = models.DateTimeField(_('invitation sent at'), null=True, blank=True)
    last_reminder_sent_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=_('When the last reminder email was sent to this reviewer'),
        verbose_name=_('last reminder sent at')
    )
    # The outbox. An admin's "send" puts an email in the queue; the send_queued_invitations
    # cron sends it and clears the queued_at. Only one of the two can be queued: a reminder
    # needs a sent invitation. The error and the attempts belong to whichever is queued.
    invitation_queued_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=_('When the invitation was put in the outbox. Empty once it is sent.'),
        verbose_name=_('invitation queued at')
    )
    reminder_queued_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=_('When a reminder was put in the outbox. Empty once it is sent.'),
        verbose_name=_('reminder queued at')
    )
    email_error = models.TextField(
        blank=True,
        default='',
        help_text=_('Why the last attempt to send the queued email failed'),
        verbose_name=_('email error')
    )
    email_attempts = models.PositiveSmallIntegerField(
        default=0,
        help_text=_('Failed attempts to send the queued email'),
        verbose_name=_('email attempts')
    )
    claimed_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=_('When someone claimed this token by clicking the invitation link'),
        verbose_name=_('claimed at')
    )
    completed_at = models.DateTimeField(_('completed at'), null=True, blank=True)
    language = models.CharField(
        max_length=20,
        blank=True,
        default='',
        help_text=_('Language of the form and of emails to this reviewer. Empty until the form is first opened.'),
        verbose_name=_('language')
    )

    objects = ReviewerTokenManager()

    class Meta:
        verbose_name = _('reviewer token')
        verbose_name_plural = _('reviewer tokens')
        db_table = 'reviewer_tokens'
        ordering = ['cycle', 'category']

    def __str__(self):
        return f"{self.cycle} - {self.category_label}"

    @property
    def group(self):
        """The reviewer group of this token; None for a code the definition does not know."""
        return by_code(groups_for(self.cycle)).get(self.category)

    @property
    def category_label(self):
        """'Peer Review'; the code itself for a code the definition does not know."""
        return label_of(groups_for(self.cycle), self.category, 'review')

    @property
    def review_phrase(self):
        """The review as a part of a sentence in an email: 'Peer Review', 'Customers review'."""
        return self.group.review_phrase if self.group else self.category

    def save(self, *args, **kwargs):
        """On creation of a reviewer token: keep a free organization's cycle within its reviewer cap."""
        if not self._state.adding:
            super().save(*args, **kwargs)
            return

        # Every creation path goes through here, like the cycle-credit gate. The lock on the
        # cycle row makes concurrent additions count one after another. Only tokens per cycle
        # are counted; nothing links a reviewer to their answers. The cycle's one
        # self-assessment is free; any further self token counts as a reviewer.
        from subscriptions.utils import FREE_REVIEWERS_PER_CYCLE, ReviewerLimit, is_free_tier
        with transaction.atomic():
            list(ReviewCycle._base_manager.select_for_update().filter(pk=self.cycle_id).values_list('pk'))
            if is_free_tier(self.cycle.reviewee.organization):
                tokens = ReviewerToken._base_manager.filter(cycle_id=self.cycle_id)
                has_self = tokens.filter(category=SELF).exists()
                is_first_self = bool(self.group and self.group.is_self) and not has_self
                reviewers = tokens.count() - (1 if has_self else 0)
                if not is_first_self and reviewers >= FREE_REVIEWERS_PER_CYCLE:
                    raise ReviewerLimit()
            super().save(*args, **kwargs)

    @property
    def is_completed(self):
        return self.completed_at is not None

    @property
    def email_gave_up(self):
        """The queued email failed on every attempt: the cron stopped trying, an admin has to send it again."""
        return bool(self.email_error) and self.email_attempts >= MAX_EMAIL_ATTEMPTS


class Response(TimeStampedModel):
    """Individual response to a question"""

    cycle = models.ForeignKey(
        ReviewCycle,
        on_delete=models.CASCADE,
        related_name='responses',
        verbose_name=_('review cycle')
    )
    question = models.ForeignKey(
        Question,
        on_delete=models.CASCADE,
        related_name='responses',
        verbose_name=_('question')
    )
    token = models.ForeignKey(
        ReviewerToken,
        on_delete=models.CASCADE,
        related_name='responses',
        verbose_name=_('reviewer token')
    )
    category = models.CharField(_('feedback category'), max_length=20)  # Denormalized from token for reporting

    # JSON field for storing answer data
    # For rating: {"value": 4}
    # For scale: {"value": 75}
    # For text: {"value": "text response"}
    # For single_choice: {"value": "Option 1"}
    # For multiple_choice: {"value": ["Option 1", "Option 2"]}
    answer_data = models.JSONField(_('answer data'))

    objects = ResponseManager()

    class Meta:
        verbose_name = _('response')
        verbose_name_plural = _('responses')
        db_table = 'responses'
        ordering = ['cycle', 'question']
        unique_together = ['token', 'question']

    def __str__(self):
        return f'{self.cycle} - {self.question.short_text}'


class EmailText(TimeStampedModel):
    """
    A text of a review email that an organization wrote itself, for one language.

    A passage without a row uses Blik's text: reviews/email_texts.py.
    """
    organization = models.ForeignKey('core.Organization', on_delete=models.CASCADE, related_name='email_texts')
    email = models.CharField(_('email'), max_length=40)
    passage = models.CharField(_('passage'), max_length=20)
    language = models.CharField(_('language'), max_length=20)
    text = models.TextField(_('text'), blank=True)

    class Meta:
        db_table = 'email_texts'
        unique_together = ['organization', 'email', 'passage', 'language']

    def __str__(self):
        return f'{self.organization} - {self.email} - {self.passage} ({self.language})'
