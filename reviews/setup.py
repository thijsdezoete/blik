"""Who reviews a person: the one answer for the page of the person, the start dialogs and bulk runs."""
from dataclasses import dataclass

from django.db import transaction
from django.db.models import Count, Exists, F, OuterRef, Q

from accounts.models import ReviewSetup, Reviewee, SetupReviewer
from questionnaires.models import Questionnaire
from reviews.groups import by_code, collected, groups_for, keeper, others
from reviews.models import ReviewerToken
from reviews.services import derive_reviewers


def _listed(groups):
    """The codes a list holds people for, in the order of the forms."""
    return [g.code for g in others(groups)]


@dataclass
class Setup:
    reviewee: Reviewee
    source: str  # 'saved' | 'chart' | 'previous' | 'empty'
    questionnaire: Questionnaire | None
    flags: dict
    people: dict = None
    emails: dict = None
    groups: tuple = None

    def __post_init__(self):
        if self.groups is None:
            self.groups = groups_for(self.reviewee.organization)
        if self.people is None:
            self.people = {c: [] for c in _listed(self.groups)}
        if self.emails is None:
            self.emails = {c: [] for c in _listed(self.groups)}

    def email_assignments(self, categories):
        assignments = {}
        groups = by_code(self.groups)
        for category in categories:
            if category in groups and groups[category].is_self:
                assignments[category] = [self.reviewee.email.lower()]
            else:
                assignments[category] = [p.email.lower() for p in self.people[category]] + [
                    e.lower() for e in self.emails[category]]
        return assignments


def previous_cycle_reviewers(reviewee):
    """
    The latest cycle of a person as (cycle, email assignments per category), or
    None when it cannot start a new one: no cycle,
    or nobody but the person in it. Emails only, never FKs. The questionnaire is
    for the caller to judge: a bulk run skips an archived one, a list does not.
    """
    previous = reviewee.review_cycles.select_related('questionnaire').first()
    if previous is None:
        return None
    email_assignments = {code: [] for code in previous.active_categories}
    selves = {g.code for g in groups_for(previous) if g.is_self}
    # A colleague deactivated since then is not invited again.
    deactivated = Reviewee.objects.filter(
        organization=reviewee.organization_id, is_active=False, email__iexact=OuterRef('reviewer_email'))
    for category, email in previous.tokens.filter(
        reviewer_email__isnull=False, category__in=previous.active_categories,
    ).exclude(Exists(deactivated)).values_list('category', 'reviewer_email'):
        email_assignments[category].append(email.lower())
    # The self-assessment goes to the person's address of today,
    # not to the one the previous cycle used.
    for code in selves & email_assignments.keys():
        if reviewee.email:
            email_assignments[code] = [reviewee.email.lower()]
    if not any(emails for code, emails in email_assignments.items() if code not in selves):
        return None
    return previous, email_assignments


def has_previous_review(reviewee):
    return previous_cycle_reviewers(reviewee) is not None


def _email_of_deactivated(organization):
    """For a query over saved reviewers: the row is an email address of a deactivated person of the organization."""
    return Exists(Reviewee.objects.filter(
        organization=OuterRef(organization), is_active=False, email__iexact=OuterRef('email')))


def _active_people_by_email(reviewee):
    return {
        p.email.lower(): p
        for p in Reviewee.objects.filter(organization=reviewee.organization_id, is_active=True)
    }


def _default_questionnaire(reviewee):
    return Questionnaire.objects.filter(
        organization=reviewee.organization_id, is_active=True).order_by('-is_default', 'name', 'pk').first()


def _place_email(setup, category, email, by_email):
    """An email of an active person shows as that person; an email of nobody we know stays an email."""
    email = email.lower()
    if email == setup.reviewee.email.lower():
        return
    person = by_email.get(email)
    if person is None:
        setup.emails[category].append(email)
    elif person not in setup.people[category]:
        setup.people[category].append(person)


def _chart(reviewee, listed):
    """The org chart buckets, or None when the chart knows nobody besides the person."""
    buckets = derive_reviewers(reviewee)
    return buckets if any(buckets.get(c) for c in listed) else None


def review_setup(reviewee, source=None, with_previous=False):
    """
    The reviewer list of a person. `source` 'chart' or 'previous' forces that source (the fill buttons).

    `with_previous`: the viewer may see the status per reviewer (`sees_reviewer_status`). Closing
    a review deletes the places nobody opened, so the reviewers left on it tell who answered.
    Without it the previous review is never a source, and forcing it gives the list as without force.
    """
    if source == 'previous' and not with_previous:
        source = None
    saved = ReviewSetup.objects.filter(reviewee=reviewee).select_related('questionnaire').first()
    groups = groups_for(reviewee.organization)
    flags = {f'include_{g.code}': True for g in groups}
    questionnaire = None
    if saved is not None:
        flags = {f'include_{g.code}': saved.collects(g.code) for g in groups}
        if saved.questionnaire is not None and saved.questionnaire.is_active:
            questionnaire = saved.questionnaire
    setup = Setup(reviewee, 'empty', questionnaire, flags, groups=groups)

    if source is None and saved is not None:
        setup.source = 'saved'
        by_email = _active_people_by_email(reviewee)
        # A saved reviewer of a group the organization does not have (any more) is left out.
        for row in saved.reviewers.filter(category__in=list(setup.people)).exclude(
                _email_of_deactivated('setup__reviewee__organization')).select_related(
                'person').order_by('person__name', 'pk'):
            if row.person is None:
                _place_email(setup, row.category, row.email, by_email)
            elif row.person.is_active:
                setup.people[row.category].append(row.person)
    elif source in (None, 'chart') and (buckets := _chart(reviewee, setup.people)):
        setup.source = 'chart'
        for category in setup.people:
            setup.people[category] = [p for p in buckets.get(category, []) if p.pk != reviewee.pk]
    elif with_previous and source in (None, 'previous') and (previous := previous_cycle_reviewers(reviewee)):
        cycle, assignments = previous
        setup.source = 'previous'
        setup.flags = {f'include_{g.code}': cycle.collects(g.code) for g in groups}
        setup.questionnaire = cycle.questionnaire if cycle.questionnaire.is_active else None
        by_email = _active_people_by_email(reviewee)
        for category in setup.people:
            for email in assignments.get(category, []):
                _place_email(setup, category, email, by_email)

    if setup.questionnaire is None:
        setup.questionnaire = _default_questionnaire(reviewee)
    return setup


def differs_from_chart(setup):
    """
    A saved list that goes beyond the org chart: in a group the chart fills for this person, it names
    a person the chart does not give for that group, or any address. Leaving people out does not differ,
    and a person the chart does not know has no chart to differ from.
    """
    if setup.source != 'saved':
        return False
    chart = derive_reviewers(setup.reviewee)
    for code, people in setup.people.items():
        given = {p.pk for p in chart.get(code, [])} - {setup.reviewee.pk}
        if not given:
            continue
        if setup.emails[code] or any(p.pk not in given for p in people):
            return True
    return False


@transaction.atomic
def save_review_setup(reviewee, questionnaire, flags, people, emails):
    """Replace the saved list of a person. The one place that applies the rules of a list."""
    by_email = _active_people_by_email(reviewee)
    in_org = {p.pk for p in by_email.values()}
    own = reviewee.email.lower()
    seen_people = {reviewee.pk}
    seen_emails = {own}
    rows = []
    # When one person lands in two categories, the one `keeper` names keeps them: go through them in that order.
    groups = groups_for(reviewee.organization)
    remaining, priority = _listed(groups), []
    while remaining:
        priority.append(keeper(groups, remaining))
        remaining.remove(priority[-1])
    for category in priority:
        chosen = [p for p in people.get(category, []) if p.pk in in_org]
        chosen_emails = []
        for email in emails.get(category, []):
            email = email.strip().lower()
            if email in by_email:
                chosen.append(by_email[email])
            elif email:
                chosen_emails.append(email)
        for person in chosen:
            if person.pk not in seen_people:
                seen_people.add(person.pk)
                rows.append(SetupReviewer(category=category, person=person))
        for email in chosen_emails:
            if email not in seen_emails:
                seen_emails.add(email)
                rows.append(SetupReviewer(category=category, email=email))

    setup, _created = ReviewSetup.objects.select_for_update().get_or_create(reviewee=reviewee)
    setup.reviewee = reviewee
    setup.questionnaire = questionnaire
    setup.collect(flags)
    setup.save()
    setup.reviewers.all().delete()
    for row in rows:
        row.setup = setup
    SetupReviewer.objects.bulk_create(rows)
    return setup


def _counted_reviewers(reviewee_ids):
    """The saved reviewers of these reviewees that count: no deactivated person, no address of one."""
    return SetupReviewer.objects.filter(setup__reviewee__in=list(reviewee_ids)).filter(
        Q(person__isnull=True) | Q(person__is_active=True),
    ).exclude(_email_of_deactivated('setup__reviewee__organization'))


def saved_reviewer_counts(saved_lists, groups=None):
    """
    For saved lists (`ReviewSetup` rows): how many reviewers each category of the list holds,
    as {reviewee id: {category: count}}. Only the categories that the list includes;
    deactivated people are not counted. With groups supplied, one query, whatever the number of lists.
    """
    counts = {}
    for saved in saved_lists:
        included = collected(saved) if groups is None else (g for g in groups if saved.collects(g.code))
        counts[saved.reviewee_id] = {c: 0 for c in _listed(included)}
    rows = _counted_reviewers(counts).values_list('setup__reviewee_id', 'category').annotate(n=Count('id'))
    for reviewee_id, category, n in rows:
        # Only the groups of the list: a saved reviewer of an unknown group is not counted.
        if category in counts[reviewee_id]:
            counts[reviewee_id][category] = n
    return counts


def lists_with_reviewers_left_out(saved_lists, groups):
    """
    The reviewee ids of the saved lists that name a reviewer in a category the list leaves out.
    For the lists that count no reviewer: the people are there, but a review does not invite them.
    One query, and none without lists.
    """
    left_out = {saved.reviewee_id: {g.code for g in others(groups) if not saved.collects(g.code)}
                for saved in saved_lists}
    rows = _counted_reviewers(left_out).values_list('setup__reviewee_id', 'category').distinct()
    return {reviewee_id for reviewee_id, category in rows if category in left_out[reviewee_id]}


def previous_reviewer_counts(cycles):
    """
    For the latest cycle of each person: how many reviewers the previous-review source gives per
    category, as {reviewee id: {category: count}}, only for the categories the cycle has. The
    rules of `previous_cycle_reviewers`: reviewers by email, not the person, no deactivated
    people. A cycle with no such reviewer is left out. One query, whatever the number of cycles.
    """
    cycles = {cycle.id: cycle for cycle in cycles}
    deactivated = Reviewee.objects.filter(
        organization=OuterRef('cycle__reviewee__organization'), is_active=False,
        email__iexact=OuterRef('reviewer_email'))
    selves = {g.code for cycle in cycles.values() for g in groups_for(cycle) if g.is_self}
    rows = ReviewerToken.objects.filter(cycle__in=list(cycles), reviewer_email__isnull=False).exclude(
        category__in=selves).exclude(Exists(deactivated)).exclude(
        reviewer_email__iexact=F('cycle__reviewee__email'),
    ).values_list('cycle_id', 'category').annotate(n=Count('id'))
    found = {}
    for cycle_id, category, n in rows:
        cycle = cycles[cycle_id]
        if cycle.collects(category):
            found.setdefault(cycle.reviewee_id, {c: 0 for c in _listed(collected(cycle))})[category] = n
    return found
