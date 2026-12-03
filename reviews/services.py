"""
Service functions for review cycles
"""
import math
import random
import uuid
from django.core import signing
from django.utils import timezone
from django.template.loader import render_to_string
from django.utils import translation
from django.utils.translation import gettext as _
from core.email import send_email
from core.languages import recipient_language, user_language
from core.url import get_absolute_url
from notifications.log import send_logged
from datetime import timedelta
from django.db.models import F, Q
from questionnaires.models import Question
from .email_texts import EMAILS, email_texts, filled
from .groups import CHART_KINDS, DIRECT_REPORT, MANAGER, PEER, SELF, Group, by_code, chart_group, group_from_row, groups_for, others
from .models import CycleGroup, ReviewCycle, ReviewerToken


def cycle_by_link(invitation_token) -> tuple[ReviewCycle, Group] | None:
    row = CycleGroup.objects.select_related('cycle').filter(
        invitation_token=invitation_token, cycle__status='active').first()
    return (row.cycle, group_from_row(row)) if row else None


def is_self_token(token):
    """Whether the token is the self-assessment; False for a code the definition does not know."""
    return bool(token.group and token.group.is_self)


def token_language(token):
    """The language of emails to a reviewer (for the self-assessment, else the reviewee's)."""
    reviewee = token.cycle.reviewee
    return recipient_language(
        token.language,
        reviewee.language if is_self_token(token) else '',
        organization=reviewee.organization,
    )


def reviewee_language(reviewee):
    """The language of emails to a reviewee."""
    return recipient_language(reviewee.language, organization=reviewee.organization)


def self_assessment_token(cycle):
    """The cycle's self-assessment token, addressed to the reviewee; made if there is none.

    A cycle has one self-assessment, so neither the invitation nor the self link may start a
    second token. One already filled in or opened wins over one never used.
    """

    token = (
        cycle.tokens.filter(category=SELF)
        .order_by(F('completed_at').asc(nulls_last=True), F('claimed_at').asc(nulls_last=True), 'pk')
        .first()
    )

    if token is None:
        return ReviewerToken.objects.create(
            cycle=cycle,
            category=SELF,
            reviewer_email=cycle.reviewee.email.lower(),
        )

    if not token.reviewer_email:
        token.reviewer_email = cycle.reviewee.email.lower()
        token.save(update_fields=['reviewer_email'])

    return token


def chart_people(reviewee):
    """
    The people the current org-chart state gives a Reviewee, per kind of reviewer group
    (MANAGER, PEER, DIRECT_REPORT of reviews/groups.py).

    Rules (see plan: section 2), for the roles in the chart (OrgUnitMembership.MANAGER / MEMBER):

        MANAGER         = ⋃ over T where P is MEMBER  → managers(T)
        PEER            = (⋃ over T where P is MEMBER  → members(T) \\ {P})
                        ∪ (⋃ over T where P is MANAGER → managers(T) \\ {P})
        DIRECT_REPORT   = ⋃ over T where P is MANAGER → members(T)

    The organization can extend DIRECT_REPORT further down the chart
    (`chart_depth` levels, None = all the way down). The first level is always
    the full team; with `chart_managers_only` the deeper levels give only the
    people who manage a unit themselves.

    Dedup priority when the same person lands in multiple kinds:
        self > MANAGER > DIRECT_REPORT > PEER.

    Deactivated people are in no kind.

    Returns:
        dict: {MANAGER: [Reviewee], PEER: [Reviewee], DIRECT_REPORT: [Reviewee]}
        Order within each list is by reviewee name for stable display.
    """
    # Local import — avoids circular imports at module load time and keeps the
    # dependency arrow from reviews → accounts.
    from accounts.models import OrgUnitMembership

    # Pull every membership of P in a single query, then fan out into two
    # queries (one per role) that fetch sibling memberships across those
    # units. Three queries for the first level regardless of unit count.
    my_memberships = list(
        OrgUnitMembership.objects
        .filter(reviewee=reviewee)
        .values_list('unit_id', 'role')
    )

    my_member_units = [tid for tid, role in my_memberships if role == OrgUnitMembership.MEMBER]
    my_manager_units = [tid for tid, role in my_memberships if role == OrgUnitMembership.MANAGER]

    managers, peers, direct_reports = [], [], []

    if my_member_units:
        rows = (
            OrgUnitMembership.objects
            .filter(unit_id__in=my_member_units)
            .exclude(reviewee=reviewee)
            .select_related('reviewee')
        )
        for m in rows:
            if m.role == OrgUnitMembership.MANAGER:
                managers.append(m.reviewee)
            else:
                peers.append(m.reviewee)

    if my_manager_units:
        rows = (
            OrgUnitMembership.objects
            .filter(unit_id__in=my_manager_units)
            .exclude(reviewee=reviewee)
            .select_related('reviewee')
        )
        for m in rows:
            if m.role == OrgUnitMembership.MEMBER:
                direct_reports.append(m.reviewee)
            else:
                # Co-manager — counts as a peer.
                peers.append(m.reviewee)

    # Deeper levels: the members of the units that the level above manages.
    # Two or three queries per level.
    org = reviewee.organization
    depth, managers_only = org.chart_depth, org.chart_managers_only
    seen = {reviewee.pk} | {r.pk for r in direct_reports}
    frontier, level = list(direct_reports), 1
    while frontier and (depth is None or level < depth):
        frontier = [
            m.reviewee for m in OrgUnitMembership.objects
            .filter(
                role=OrgUnitMembership.MEMBER,
                unit__in=OrgUnitMembership.objects.filter(
                    reviewee__in=frontier, role=OrgUnitMembership.MANAGER,
                ).values('unit_id'),
            )
            .exclude(reviewee__in=seen)  # also stops a chart that loops
            .select_related('reviewee')
        ]
        seen |= {r.pk for r in frontier}
        level += 1
        if managers_only:
            manages = set(OrgUnitMembership.objects.filter(
                reviewee__in=frontier, role=OrgUnitMembership.MANAGER,
            ).values_list('reviewee_id', flat=True))
            direct_reports += [r for r in frontier if r.pk in manages]
        else:
            direct_reports += frontier

    # A deactivated person keeps the place in the chart, so the team below
    # still counts for the levels above, but reviews nobody.
    managers, peers, direct_reports = (
        [r for r in bucket if r.is_active] for bucket in (managers, peers, direct_reports)
    )

    def _dedup_by_uuid(seq):
        """Preserve first-seen order while dropping duplicate Reviewees."""
        seen = set()
        out = []
        for r in seq:
            if r.uuid in seen:
                continue
            seen.add(r.uuid)
            out.append(r)
        return out

    managers = _dedup_by_uuid(managers)
    direct_reports = _dedup_by_uuid(direct_reports)
    peers = _dedup_by_uuid(peers)

    # Priority dedup: self > manager > direct_report > peer.
    self_uuid = reviewee.uuid
    claimed = {self_uuid}

    def _claim(seq):
        kept = []
        for r in seq:
            if r.uuid in claimed:
                continue
            claimed.add(r.uuid)
            kept.append(r)
        return kept

    managers = _claim(managers)
    direct_reports = _claim(direct_reports)
    peers = _claim(peers)

    def _by_name(seq):
        return sorted(seq, key=lambda r: (r.name or '').lower())

    return {
        MANAGER: _by_name(managers),
        PEER: _by_name(peers),
        DIRECT_REPORT: _by_name(direct_reports),
    }


def derive_reviewers(reviewee):
    """
    The reviewers the current org-chart state gives a Reviewee, per reviewer group:
    {code of the self group: [reviewee], code of the group the chart fills per kind: [Reviewee], ...},
    for the built-in groups {'self': ..., 'manager': ..., 'peer': ..., 'direct_report': ...}.
    The people of a kind that has no group are left out. See `chart_people` for the rules.
    """
    groups = groups_for(reviewee.organization)
    reviewers = {}
    self_group = chart_group(groups, SELF)
    if self_group:
        reviewers[self_group.code] = [reviewee]
    for kind, people in chart_people(reviewee).items():
        group = chart_group(groups, kind)
        if group:
            reviewers[group.code] = people
    return reviewers


def chart_reviewer_counts(organization, reviewee_ids):
    """
    How many reviewers `derive_reviewers` gives each of these people, per group, as
    {reviewee id: {'manager': n, 'peer': n, 'direct_report': n}}, keyed by the codes of the groups
    the chart fills. A person the chart gives nobody is left out. For lists: one query for the whole chart, whatever the number of people.

    ponytail: a second reading of the rules of `derive_reviewers`, for numbers only. The test
    `ChartReviewerCountsTests` holds the two together; change them together.
    """
    from collections import defaultdict
    from accounts.models import OrgUnitMembership

    members, managers = defaultdict(list), defaultdict(list)            # unit -> people
    member_units, manager_units = defaultdict(list), defaultdict(list)  # person -> units
    active = {}
    for unit, person, role, is_active in OrgUnitMembership.objects.filter(
            unit__organization=organization).values_list('unit_id', 'reviewee_id', 'role', 'reviewee__is_active'):
        active[person] = is_active
        if role == OrgUnitMembership.MANAGER:
            managers[unit].append(person)
            manager_units[person].append(unit)
        else:
            members[unit].append(person)
            member_units[person].append(unit)

    depth, managers_only = organization.chart_depth, organization.chart_managers_only
    # The code of the group the chart fills, per kind; a kind without a group is left out.
    groups = groups_for(organization)
    chart_codes = {kind: chart_group(groups, kind).code for kind in CHART_KINDS if chart_group(groups, kind)}
    counts = {}
    for me in reviewee_ids:
        above = {p for unit in member_units[me] for p in managers[unit]}
        beside = ({p for unit in member_units[me] for p in members[unit]}
                  | {p for unit in manager_units[me] for p in managers[unit]})
        below = {p for unit in manager_units[me] for p in members[unit]} - {me}
        # Deeper levels: the members of the units that the level above manages.
        seen, frontier, level = {me} | below, set(below), 1
        while frontier and (depth is None or level < depth):
            frontier = {p for f in frontier for unit in manager_units[f] for p in members[unit]} - seen
            seen |= frontier
            level += 1
            below |= {p for p in frontier if manager_units[p]} if managers_only else frontier
        # Deactivated people review nobody. Then: self > manager > direct report > peer.
        above = {p for p in above if active[p]} - {me}
        below = {p for p in below if active[p]} - above - {me}
        beside = {p for p in beside if active[p]} - above - below - {me}
        if above or below or beside:
            counts[me] = {chart_codes[kind]: len(found) for kind, found in
                          ((MANAGER, above), (PEER, beside), (DIRECT_REPORT, below)) if kind in chart_codes}
    return counts


def free_places(cycle, category):
    """
    The places of a category that an email can still get. A place that someone took through
    an invite link has no email either, but it is that person's: an email on it would get no
    invitation and would sit on another person's answers.
    """
    return cycle.tokens.filter(
        category=category, reviewer_email__isnull=True, claimed_at__isnull=True, completed_at__isnull=True)


def assign_tokens_to_emails(cycle, email_assignments, language=''):
    """
    Assign reviewer tokens to email addresses with smart randomization.

    Args:
        cycle: ReviewCycle instance
        email_assignments: dict like {
            'self': ['reviewee@example.com'],
            'peer': ['peer1@example.com', 'peer2@example.com'],
            'manager': ['manager@example.com'],
            'direct_report': []
        }
        language: Language for the assigned reviewers, empty for the organization's default

    Returns:
        dict: Statistics about assignments
    """
    stats = {
        'assigned': 0,
        'sent': 0,
        'errors': []
    }

    for category, emails in email_assignments.items():
        if not emails:
            continue

        available_tokens = list(free_places(cycle, category))

        if len(emails) > len(available_tokens):
            stats['errors'].append(
                _('Not enough tokens for %(category)s: need %(needed)s, have %(available)s')
                % {'category': category, 'needed': len(emails), 'available': len(available_tokens)}
            )
            continue

        # Randomly shuffle tokens to prevent any pattern linking
        random.shuffle(available_tokens)

        # Assign emails to tokens
        for email, token in zip(emails, available_tokens):
            token.reviewer_email = email.strip().lower()
            if language:
                token.language = language
            token.save()
            stats['assigned'] += 1

    return stats


# About how long a reviewer takes for one question. Optional free-text questions add nothing.
SECONDS_PER_CHOICE_QUESTION = 25
SECONDS_PER_TEXT_QUESTION = 60


def estimated_minutes(questionnaire):
    """About how many minutes the questionnaire takes, as a friendly number. None without questions.

    Up to five minutes in whole minutes, above that in steps of five.
    """

    questions = Question.objects.filter(section__questionnaire=questionnaire)
    seconds = (
        questions.exclude(question_type='text').count() * SECONDS_PER_CHOICE_QUESTION
        + questions.filter(question_type='text', required=True).count() * SECONDS_PER_TEXT_QUESTION
    )

    if not seconds:
        return None

    minutes = math.ceil(seconds / 60)
    return minutes if minutes <= 5 else 5 * math.ceil(minutes / 5)


def responded_count(token):
    """How many other reviewers of the token's cycle responded, for the reminder to that token.

    None when the count could tell who responded: below the anonymity threshold the reports
    use, or when every other reviewer responded. The reviewee's self-assessment does not count.
    """

    others = (
        token.cycle.tokens.exclude(category=SELF).exclude(pk=token.pk)
        .filter(Q(reviewer_email__isnull=False) | Q(claimed_at__isnull=False) | Q(completed_at__isnull=False))
    )
    responded = others.filter(completed_at__isnull=False).count()

    if responded < max(token.cycle.organization.min_responses_for_anonymity, 1) or responded == others.count():
        return None

    return responded


def send_token_email(token, reminder=False, connection=None):
    """Send a reviewer the link to their feedback form, as an invitation or a reminder.

    The reviewee's own self-assessment has mails of its own: the reviewer
    mails speak of the reviewee in the third person. `connection` is the
    outbox's shared email connection.
    """

    cycle = token.cycle
    organization = cycle.organization
    language = token_language(token)

    with translation.override(language):
        feedback_url = get_absolute_url('reviews:feedback_form', token.token)
        questionnaire = cycle.questionnaire.translated()
        context = {
            'reviewee_name': cycle.reviewee.name,
            'feedback_url': feedback_url,
            'questionnaire_name': questionnaire.name,
            'organization_name': organization.name,
            'estimated_minutes': estimated_minutes(cycle.questionnaire),
        }

        if is_self_token(token):
            context |= {
                'reviewee': cycle.reviewee,
                'cycle': cycle,
                'self_assessment_url': feedback_url,
                'is_reminder': reminder,
            }

            if reminder:
                subject = _('Your self-assessment is still open: %(questionnaire)s')
            else:
                subject = _('Your self-assessment: %(questionnaire)s')

            subject = subject % {'questionnaire': questionnaire.name}
            text = render_to_string('emails/reviewee_self_assessment.txt', context)
            html = render_to_string('emails/reviewee_self_assessment.html', context)

        else:
            email = 'reminder' if reminder else 'invitation'
            if reminder:
                context['responded_count'] = responded_count(token)

            subject, text, html = review_email(
                email, language, email_texts(organization, email, language),
                reviewee_values(organization, cycle.reviewee.name, questionnaire.name, token.category_label),
                context)

        send_email(
            subject=subject, message=text, recipient_list=[token.reviewer_email], html_message=html,
            connection=connection,
        )


EXAMPLE_NAME = 'Alex Jansen'


def example_questionnaire(organization):
    """A questionnaire of the organization for an example email; None when it has none."""
    from questionnaires.models import Questionnaire

    return Questionnaire.objects.for_organization(organization).filter(
        is_active=True).order_by('-is_default', 'name', 'pk').first()


def example_questionnaire_name(organization):
    """The name of that questionnaire, in the active language."""
    questionnaire = example_questionnaire(organization)

    return questionnaire.translated().name if questionnaire else ''


def email_example(email, organization, language, texts):
    """
    Subject, text and HTML of a review email with example values, in the active language.

    For the preview of the Emails page, where texts are what the user typed. The senders
    (send_token_email, send_bundle_email, send_links_email) send the real ones.
    """
    if email == 'links':
        return links_email_example(organization, language, texts)

    questionnaire = example_questionnaire(organization)
    questionnaire_name = questionnaire.translated().name if questionnaire else ''
    minutes = estimated_minutes(questionnaire) if questionnaire else None
    # The plain-text email shows the link as text, so the example has the form of a real link. It leads nowhere.
    feedback_url = get_absolute_url('reviews:feedback_form', uuid.UUID(int=0))
    # The groups that the organization asks for feedback; the peers when it has none.
    groups = others(groups_for(organization)) or (by_code(groups_for())[PEER],)

    if email in ('forms', 'forms_reminder'):
        items = [
            {
                'reviewee_name': name, 'relation': group.text('relation'), 'is_self': False,
                'questionnaire_name': questionnaire_name, 'feedback_url': feedback_url, 'estimated_minutes': minutes,
            }
            for name, group in zip((EXAMPLE_NAME, 'Sam Bakker'), (groups[0], groups[-1]))
        ]
        return review_email(email, language, texts, {'organization': organization.name}, {
            'organization_name': organization.name,
            'items': items,
            'total_minutes': (minutes or 0) * len(items) or None,
            'overview_url': get_absolute_url('reviews:feedback_overview', 'example'),
            'days': OVERVIEW_LINK_MAX_AGE.days,
            'is_reminder': email == 'forms_reminder',
        })

    context = {
        'reviewee_name': EXAMPLE_NAME,
        'feedback_url': feedback_url,
        'questionnaire_name': questionnaire_name,
        'organization_name': organization.name,
        'estimated_minutes': minutes,
        'responded_count': 3,
    }

    return review_email(
        email, language, texts,
        reviewee_values(organization, EXAMPLE_NAME, questionnaire_name, groups[0].text('review')), context)


def reviewer_invitation_example(organization, user):
    """Subject and HTML of a reviewer invitation with example values, in the active language.

    For the preview that shows a user what the reviewers get, with the organization's own texts
    when it has them. send_token_email sends the real one.
    """
    # The first cycle of a new user is often a test on themselves, so the example is about them.
    name = user.get_full_name() or EXAMPLE_NAME
    language = translation.get_language()
    questionnaire_name = example_questionnaire_name(organization)
    subject, _text, html = review_email(
        'invitation', language, email_texts(organization, 'invitation', language),
        reviewee_values(
            organization, name, questionnaire_name, by_code(groups_for(organization))[PEER].text('review')),
        {
            'reviewee_name': name,
            'feedback_url': '#',
            'questionnaire_name': questionnaire_name,
            'organization_name': organization.name,
        })

    return subject, html


def reviewer_relation(category):
    """What the reviewee is to the reviewer: 'your manager', 'your colleague' or 'your direct report'.

    The token category names the reviewer's role ("direct report review" = a direct report reviews),
    which reads backwards to the reviewer. Empty for the self-assessment and for an unknown code.
    """
    group = by_code(groups_for()).get(category)
    return group.text('relation') if group else ''


# How long the signed overview link opens the overview. After that the page offers a new link.
OVERVIEW_LINK_MAX_AGE = timedelta(days=30)


def feedback_overview_url(email, organization):
    """The reviewer's personal overview of every form they have to fill in, in this organization.

    The link is signed, not stored: nothing ties the address to a token beyond the token's own
    `reviewer_email`. It works for OVERVIEW_LINK_MAX_AGE; an expired link offers a fresh one.
    """

    signed = signing.dumps({'e': email.lower(), 'o': organization.id}, salt='feedback-overview')
    return get_absolute_url('reviews:feedback_overview', signed)


def send_overview_link_email(email, organization, language):
    """Send a reviewer a fresh overview link, after the one in their invitation expired."""

    with translation.override(language):
        context = {
            'organization_name': organization.name,
            'overview_url': feedback_overview_url(email, organization),
            'days': OVERVIEW_LINK_MAX_AGE.days,
        }
        send_email(
            subject=_('Your feedback forms for %(organization)s') % {'organization': organization.name},
            message=render_to_string('emails/feedback_overview_link.txt', context),
            recipient_list=[email],
            html_message=render_to_string('emails/feedback_overview_link.html', context),
        )


def send_bundle_email(email, tokens, reminder=False, connection=None):
    """Send one reviewer a single email with every form they have to fill in.

    As a reminder, the same email lists the forms that are still open.
    """

    organization = tokens[0].cycle.organization
    # Per questionnaire, the person's own self-assessment first, then the colleagues by name.
    tokens = sorted(tokens, key=lambda t: (t.cycle.questionnaire.name, not is_self_token(t), t.cycle.reviewee.name))

    language = token_language(tokens[0])
    key = 'forms_reminder' if reminder else 'forms'

    with translation.override(language):
        items = []
        for token in tokens:
            cycle = token.cycle
            items.append({
                'reviewee_name': cycle.reviewee.name,
                'relation': reviewer_relation(token.category),
                'is_self': is_self_token(token),
                'questionnaire_name': cycle.questionnaire.translated().name,
                'feedback_url': get_absolute_url('reviews:feedback_form', token.token),
                'estimated_minutes': estimated_minutes(cycle.questionnaire),
            })

        context = {
            'organization_name': organization.name,
            'items': items,
            'total_minutes': sum(item['estimated_minutes'] or 0 for item in items) or None,
            'overview_url': feedback_overview_url(email, organization),
            'days': OVERVIEW_LINK_MAX_AGE.days,
            'is_reminder': reminder,
        }

        subject, text, html = review_email(
            key, language, email_texts(organization, key, language), {'organization': organization.name}, context)
        send_email(
            subject=subject, message=text, recipient_list=[email], html_message=html, connection=connection,
        )


def share_links(groups, url_for):
    """The links the reviewee shares: one per group without self, in group order. url_for(code) makes the URL."""
    return [{'code': g.code, 'title': g.text('links_title'), 'help': g.text('links_help'), 'url': url_for(g.code)}
            for g in others(groups)]


def reviewee_values(organization, reviewee_name, questionnaire_name, group=''):
    """The values of the placeholders of an email about one reviewee."""
    return {
        'name': (reviewee_name.split() or [''])[0],
        'full_name': reviewee_name,
        'organization': organization.name,
        'questionnaire': questionnaire_name,
        'group': str(group),
    }


def email_parts(email, language, texts, values, context):
    """
    The subject of a review email and the context of its templates.

    texts are its four passages, not filled yet (reviews/email_texts.py); values fill their
    placeholders; context is what the fixed part of the email needs.
    """
    parts = filled(email, language, texts, values)

    return parts.pop('subject'), {**context, **parts}


def review_email(email, language, texts, values, context):
    """A review email: (subject, text, html), in the active language. email_parts has the arguments."""
    subject, context = email_parts(email, language, texts, values, context)
    template = EMAILS[email].template

    return subject, render_to_string(f'{template}.txt', context), render_to_string(f'{template}.html', context)


def links_email(organization, language, texts, reviewee_name, questionnaire_name, links):
    """
    The email with the links to share (share_links), with its four texts. The sender and the
    preview of the Emails page share this.
    """
    return review_email(
        'links', language, texts, reviewee_values(organization, reviewee_name, questionnaire_name),
        {'questionnaire_name': questionnaire_name, 'links': links})


def links_email_example(organization, language, texts):
    """
    Subject, text and HTML of the links email with example values, in the active language.

    For the preview of the Emails page, where texts are what the user typed. send_links_email
    sends the real one.
    """
    # The email shows each link as text, so the example has the form of a real link. It leads nowhere.
    link = get_absolute_url('reviews:claim_token', invitation_token=uuid.UUID(int=0))

    return links_email(
        organization, language, texts, EXAMPLE_NAME, example_questionnaire_name(organization),
        share_links(groups_for(organization), lambda code: link),
    )


def send_links_email(cycle, categories, connection=None):
    """Send the reviewee the links to share, one per category."""
    language = reviewee_language(cycle.reviewee)

    with translation.override(language):
        subject, text, html = links_email(
            cycle.organization, language, email_texts(cycle.organization, 'links', language),
            cycle.reviewee.name, cycle.questionnaire.translated().name,
            share_links(
                [g for g in groups_for(cycle) if g.code in categories],
                lambda code: get_absolute_url('reviews:claim_token', invitation_token=cycle.get_invitation_token(code))),
        )
        send_email(
            subject=subject, message=text, recipient_list=[cycle.reviewee.email], html_message=html,
            connection=connection,
        )


def close_check_reader(cycle):
    """
    Who checks if the cycle can close: (email address, language, template).

    The reviewee, who got the links to share and knows who still has to answer. In a cycle
    without the links email somebody else invites the reviewers, so the person who started
    the cycle gets the check, or the organization's address when no such person is known.
    """
    organization = cycle.reviewee.organization
    if cycle.send_links_email:
        return cycle.reviewee.email, reviewee_language(cycle.reviewee), 'emails/cycle_close_check'

    starter = cycle.created_by
    if starter and starter.is_active and starter.email:
        return starter.email, user_language(starter, organization), 'emails/cycle_close_check_starter'

    return organization.email, recipient_language(organization=organization), 'emails/cycle_close_check_starter'


def send_close_check_emails(dry_run=False):
    """
    Send check-in emails for cycles that have been open for at least 7 days and have at
    least one completed review. close_check_reader says who gets the email.

    Args:
        dry_run: If True, find eligible cycles but don't send emails.

    Returns:
        dict: Statistics about emails sent
    """
    stats = {
        'sent': 0,
        'eligible': 0,
        'errors': [],
    }

    cutoff = timezone.now() - timedelta(days=7)

    cycles = ReviewCycle.objects.filter(
        status='active',
        close_check_sent_at__isnull=True,
        created_at__lte=cutoff,
    ).filter(
        tokens__completed_at__isnull=False,
    ).distinct().select_related('reviewee__organization', 'questionnaire', 'created_by__profile')

    stats['eligible'] = cycles.count()

    if dry_run:
        return stats

    for cycle in cycles:
        try:
            recipient, language, template = close_check_reader(cycle)

            if not recipient:
                stats['errors'].append(
                    f"No email address for the close check of {cycle.reviewee.name} (cycle {cycle.uuid})"
                )
                continue

            completed_count = cycle.tokens.filter(completed_at__isnull=False).count()
            total_count = cycle.tokens.count()
            dashboard_url = get_absolute_url('review_cycle_detail', cycle_uuid=cycle.uuid)

            with translation.override(language):
                questionnaire = cycle.questionnaire.translated()
                context = {
                    'reviewee': cycle.reviewee,
                    'cycle': cycle,
                    'questionnaire_name': questionnaire.name,
                    'completed_count': completed_count,
                    'total_count': total_count,
                    'dashboard_url': dashboard_url,
                }

                if cycle.send_links_email:
                    subject = _('Check your feedback cycle: %(questionnaire)s') % {'questionnaire': questionnaire.name}
                else:
                    subject = _('Check the feedback cycle of %(name)s: %(questionnaire)s') % {
                        'name': cycle.reviewee.name, 'questionnaire': questionnaire.name}

                send_logged(
                    cycle.reviewee.organization, 'cycle_close_check',
                    subject=subject,
                    message=render_to_string(f'{template}.txt', context),
                    recipient_list=[recipient],
                    html_message=render_to_string(f'{template}.html', context),
                )

            cycle.close_check_sent_at = timezone.now()
            cycle.save(update_fields=['close_check_sent_at'])

            stats['sent'] += 1

        except Exception as e:
            stats['errors'].append(
                f"Failed to send close check for cycle {cycle.uuid}: {str(e)}"
            )

    return stats
