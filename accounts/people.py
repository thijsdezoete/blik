from django.db import transaction
from django.utils.translation import gettext as _

from core.models import Organization

from .models import Reviewee


class PlanFull(Exception):
    pass


class ReviewRunning(Exception):
    pass


def find_person(organization, email):
    return Reviewee.objects.filter(organization=organization, email__iexact=(email or '').strip()).first()


def _refuse_running_review(person):
    if person.review_cycles.filter(status='active').exists():
        raise ReviewRunning(_('%(name)s has a running review. Close it first.') % {'name': person.name})


def _lock(organization):
    Organization.objects.select_for_update().get(pk=organization.pk)


@transaction.atomic
def add_reviewer(organization, *, name, email):
    _lock(organization)
    person = find_person(organization, email)
    if person is None:
        return Reviewee.objects.create(organization=organization, name=name, email=email, is_reviewee=False)
    if not person.is_active:
        _refuse_running_review(person)
        person.is_active, person.is_reviewee = True, False
        person.save(update_fields=['is_active', 'is_reviewee', 'updated_at'])
    return person


@transaction.atomic
def make_reviewee(organization, *, email, name='', department='', language=''):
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


@transaction.atomic
def make_reviewer_only(person):
    _lock(person.organization)
    _refuse_running_review(person)
    person.is_reviewee = False
    person.save(update_fields=['is_reviewee', 'updated_at'])


@transaction.atomic
def import_person(organization, *, email, name, department='', is_active=True, is_reviewee=True):
    _lock(organization)
    person = find_person(organization, email)
    if is_active and is_reviewee:
        person, _outcome = make_reviewee(organization, email=email, name=name)
    elif person is None:
        person = add_reviewer(organization, email=email, name=name)
    elif person.is_reviewee and not is_reviewee:
        make_reviewer_only(person)
    person.name, person.department = name, department
    person.is_active, person.is_reviewee = is_active, is_reviewee
    person.save()
    return person
