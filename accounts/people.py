"""
Adding people to an organization. The only code that creates a person, brings a deactivated one back,
or changes whether they are a reviewee; accounts/test_people.py fails when other code does it.

The lower case email identifies a person. Somebody who gives feedback is not a reviewee until
`make_reviewee` makes them one, and only a reviewee takes a seat of the plan.
"""
from django.db import transaction

from core.models import Organization

from .models import Reviewee


class PlanFull(Exception):
    """No seat for one more reviewee. The text is for the user."""


class ReviewRunning(Exception):
    """The person has a running review, so they stay a reviewee."""


def find_person(organization, email):
    """The person with this email, active or not, or None."""
    return Reviewee.objects.filter(organization=organization, email__iexact=(email or '').strip()).first()


def _lock(organization):
    """One change of the people at a time: two requests must not add the same person or take the same seat."""
    Organization.objects.select_for_update().get(pk=organization.pk)


@transaction.atomic
def add_reviewer(organization, *, name, email):
    """The person with this email, to give feedback. A new or deactivated one becomes a reviewer only."""
    _lock(organization)
    person = find_person(organization, email)
    if person is None:
        return Reviewee.objects.create(organization=organization, name=name, email=email, is_reviewee=False)
    if not person.is_active:
        person.is_active, person.is_reviewee = True, False
        person.save(update_fields=['is_active', 'is_reviewee', 'updated_at'])
    return person


@transaction.atomic
def make_reviewee(organization, *, email, name='', department='', language=''):
    """
    The one way to a reviewee: (person, outcome), where outcome is 'created', 'converted' (was only a
    reviewer), 'reactivated' or 'unchanged' (is a reviewee already; the details stay as they are).

    The details that are given replace those of a converted or reactivated person; empty ones do not.
    Raises PlanFull, and then changes nothing.
    """
    from subscriptions.utils import check_employee_limit

    _lock(organization)
    person = find_person(organization, email)
    if person and person.is_active and person.is_reviewee:
        return person, 'unchanged'

    allowed, message = check_employee_limit(organization)
    if not allowed:
        raise PlanFull(message)

    if person is None:
        outcome, person = 'created', Reviewee(organization=organization, email=email, name=email.strip())
    else:
        outcome = 'converted' if person.is_active else 'reactivated'
    for field, value in {'name': name, 'department': department, 'language': language}.items():
        if value:
            setattr(person, field, value)
    person.is_active = person.is_reviewee = True
    person.save()
    return person, outcome


def seat_refusal(organization, email):
    """Why `make_reviewee` would refuse this email now, for the user; None when it would not."""
    from subscriptions.utils import check_employee_limit

    person = find_person(organization, email)
    if person and person.is_active and person.is_reviewee:
        return None
    _allowed, message = check_employee_limit(organization)
    return message


@transaction.atomic
def make_reviewer_only(person):
    """Take the person out of the reviewees. Their past reviews and reports stay."""
    _lock(person.organization)
    if person.review_cycles.filter(status='active').exists():
        raise ReviewRunning
    person.is_reviewee = False
    person.save(update_fields=['is_reviewee', 'updated_at'])


@transaction.atomic
def import_person(organization, *, email, name, department='', is_active=True, is_reviewee=True):
    """The person as a data export has them, also when they are deactivated. Raises PlanFull and ReviewRunning."""
    if is_active and is_reviewee:
        person, _outcome = make_reviewee(organization, email=email, name=name)
    else:
        person = add_reviewer(organization, email=email, name=name)
        if person.is_reviewee and not is_reviewee:
            make_reviewer_only(person)
    person.name, person.department = name, department
    person.is_active, person.is_reviewee = is_active, is_reviewee
    person.save()
    return person
