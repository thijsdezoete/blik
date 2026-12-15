import re
import threading
from importlib import import_module
from pathlib import Path
from unittest import skipUnless

from django.apps import apps
from django.conf import settings
from django.db import IntegrityError, connection, connections, transaction
from django.test import TestCase, TransactionTestCase

from accounts.factories import OrgUnitFactory, OrgUnitMembershipFactory, RevieweeFactory
from accounts.models import OrgUnitMembership, Reviewee, ReviewSetup, SetupReviewer
from accounts.people import PlanFull, ReviewRunning, add_reviewer, make_reviewee, make_reviewer_only
from core.factories import OrganizationFactory
from reviews.factories import ReviewCycleFactory
from subscriptions.testing import subscribe
from subscriptions.utils import employee_headroom

EMAIL = 'dana@acme.example'
BEFORE = {
    'nobody': None,
    'reviewer': (False, True),
    'reviewee': (True, True),
    'deactivated reviewer': (False, False),
    'deactivated reviewee': (True, False),
}


def put(organization, before):
    if BEFORE[before] is None:
        return None
    is_reviewee, is_active = BEFORE[before]
    return RevieweeFactory(organization=organization, name='Old name', email=EMAIL, department='Sales',
                           is_reviewee=is_reviewee, is_active=is_active)


def on_plan(organization, seats):
    plan = subscribe(organization).plan
    plan.max_employees = seats
    plan.save()
    return organization


class PeopleTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory()

    def people(self):
        return list(Reviewee.objects.filter(organization=self.org, email__iexact=EMAIL)
                    .values_list('is_reviewee', 'is_active'))

    def each(self, check):
        for before in BEFORE:
            for email in (EMAIL, ' Dana@ACME.example '):
                with self.subTest(before=before, email=email), transaction.atomic():
                    check(before, email, put(self.org, before))
                    transaction.set_rollback(True)

    def test_make_reviewee_gives_one_active_reviewee_from_every_state(self):
        outcomes = {'nobody': 'created', 'reviewer': 'converted', 'reviewee': 'unchanged',
                    'deactivated reviewer': 'reactivated', 'deactivated reviewee': 'reactivated'}

        def check(before, email, was):
            person, outcome = make_reviewee(self.org, name='New name', email=email)
            self.assertEqual(outcome, outcomes[before])
            self.assertEqual(self.people(), [(True, True)])
            self.assertEqual(person.email, EMAIL)
            if was:
                self.assertEqual(person.pk, was.pk)

        self.each(check)

    def test_add_reviewer_never_makes_a_reviewee_and_never_takes_a_seat(self):
        on_plan(self.org, 5)
        after = {'nobody': (False, True), 'reviewer': (False, True), 'reviewee': (True, True),
                 'deactivated reviewer': (False, True), 'deactivated reviewee': (False, True)}

        def check(before, email, _was):
            seats = employee_headroom(self.org)
            add_reviewer(self.org, name='New name', email=email)
            self.assertEqual(self.people(), [after[before]])
            self.assertEqual(employee_headroom(self.org), seats)

        self.each(check)

    def test_given_details_replace_the_old_ones_and_empty_ones_do_not(self):
        put(self.org, 'reviewer')
        person, _outcome = make_reviewee(self.org, name='Dana Doe', email=EMAIL)
        self.assertEqual((person.name, person.department), ('Dana Doe', 'Sales'))

    def test_an_existing_reviewee_keeps_every_detail(self):
        put(self.org, 'reviewee')
        person, _outcome = make_reviewee(self.org, name='New name', email=EMAIL, department='Other')
        person.refresh_from_db()
        self.assertEqual((person.name, person.department), ('Old name', 'Sales'))

    def test_a_full_plan_refuses_and_changes_nothing(self):
        on_plan(self.org, 1)
        RevieweeFactory(organization=self.org)

        def check(before, email, _was):
            people = self.people()
            if before == 'reviewee':
                make_reviewee(self.org, name='New name', email=email)
            else:
                with self.assertRaises(PlanFull):
                    make_reviewee(self.org, name='New name', email=email)
            self.assertEqual(self.people(), people)

        self.each(check)

    def test_the_same_email_in_another_organization_is_another_person(self):
        put(OrganizationFactory(), 'reviewee')
        _person, outcome = make_reviewee(self.org, name='Dana', email=EMAIL)
        self.assertEqual(outcome, 'created')

    def test_only_a_reviewer_again_frees_the_seat_and_keeps_the_reviews(self):
        on_plan(self.org, 1)
        person = put(self.org, 'reviewee')
        cycle = ReviewCycleFactory(reviewee=person, status='completed')

        make_reviewer_only(person)

        self.assertEqual(self.people(), [(False, True)])
        self.assertEqual(employee_headroom(self.org), 1)
        self.assertEqual(list(person.review_cycles.all()), [cycle])

    def test_a_person_with_a_running_review_stays_a_reviewee(self):
        person = put(self.org, 'reviewee')
        ReviewCycleFactory(reviewee=person, status='active')

        with self.assertRaises(ReviewRunning):
            make_reviewer_only(person)

        self.assertEqual(self.people(), [(True, True)])

    def test_the_database_refuses_a_second_person_with_other_capitals(self):
        put(self.org, 'reviewee')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Reviewee.objects.bulk_create([Reviewee(organization=self.org, name='Dana', email='Dana@acme.example')])


class OnlyOneWayTests(TestCase):
    def test_no_other_code_creates_people_or_changes_who_is_a_reviewee(self):
        allowed = {
            'accounts/people.py',
            'reports/sample.py',
            'core/management/commands/generate_demo_data.py',
            'core/management/commands/generate_screenshot_data.py',
        }
        creates = re.compile(
            r'\bReviewee(\.objects\.(create|get_or_create|update_or_create|bulk_create))?\('
            r'|\breviewees\.(create|get_or_create|update_or_create|bulk_create)\('
            r'|\.is_reviewee = |\bupdate\([^)]*is_reviewee=')
        root = Path(settings.BASE_DIR)
        own = {path.split('.')[0] for path in settings.INSTALLED_APPS if (root / path.split('.')[0]).is_dir()}
        found = {
            str(path.relative_to(root))
            for app in own | {'blik'} for path in (root / app).rglob('*.py')
            if 'migrations' not in path.parts and not path.name.startswith(('test', 'factories'))
            and creates.search(re.sub(r'class Reviewee\(', '', path.read_text()))
        }
        self.assertEqual(found - allowed, set(), 'Add people with accounts/people.py: it has the rules for seats and duplicates.')


class MergeMigrationTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory()
        constraint = next(c for c in Reviewee._meta.constraints if c.name == 'reviewee_unique_email')
        with connection.schema_editor() as editor:
            editor.remove_constraint(Reviewee, constraint)
        self.old = RevieweeFactory(organization=self.org, email='placeholder@acme.example', department='')
        self.new = RevieweeFactory(organization=self.org, email=EMAIL, department='Sales')
        Reviewee.objects.filter(pk=self.old.pk).update(email='Dana@acme.example', is_active=False)

    def merge(self):
        import_module('accounts.migrations.0020_merge_people_by_email').merge_people(apps, None)

    def test_the_oldest_stays_with_the_reviews_of_both(self):
        cycles = {ReviewCycleFactory(reviewee=person).pk for person in (self.old, self.new)}

        self.merge()

        person = Reviewee.objects.get(organization=self.org, email=EMAIL)
        self.assertEqual((person.pk, person.department, person.is_active), (self.old.pk, 'Sales', True))
        self.assertEqual(set(person.review_cycles.values_list('pk', flat=True)), cycles)

    def test_the_manager_place_wins_in_a_unit_that_holds_both(self):
        both, one = OrgUnitFactory(organization=self.org), OrgUnitFactory(organization=self.org)
        OrgUnitMembershipFactory(unit=both, reviewee=self.old, row=1, col=0)
        OrgUnitMembershipFactory(unit=both, reviewee=self.new, row=0, col=0)
        OrgUnitMembershipFactory(unit=one, reviewee=self.new, row=1, col=0)

        self.merge()

        self.assertEqual(
            set(OrgUnitMembership.objects.filter(reviewee=self.old).values_list('unit', 'role')),
            {(both.pk, 'manager'), (one.pk, 'member')})

    def test_saved_lists_are_joined_and_nobody_reviews_themselves(self):
        blair, casey = (RevieweeFactory(organization=self.org) for _ in range(2))
        lists = {p.pk: ReviewSetup.objects.create(reviewee=p) for p in (self.old, self.new, blair)}
        for owner, person in ((self.old, blair), (self.new, blair), (self.new, casey), (self.new, self.old),
                              (blair, self.old), (blair, self.new)):
            SetupReviewer.objects.create(setup=lists[owner.pk], category='peer', person=person)

        self.merge()

        rows = set(SetupReviewer.objects.values_list('setup__reviewee', 'person'))
        self.assertEqual(rows, {(self.old.pk, blair.pk), (self.old.pk, casey.pk), (blair.pk, self.old.pk)})

    def test_nobody_is_in_two_groups_of_a_list_after_the_merge(self):
        blair, casey = (RevieweeFactory(organization=self.org) for _ in range(2))
        lists = {p.pk: ReviewSetup.objects.create(reviewee=p) for p in (self.old, self.new, casey)}
        for owner, group, person, email in (
                (self.old, 'peer', blair, ''), (self.new, 'manager', blair, ''),
                (self.old, 'direct_report', None, 'guest@partner.example'), (self.new, 'peer', None, 'guest@partner.example'),
                (casey, 'peer', self.old, ''), (casey, 'manager', self.new, '')):
            SetupReviewer.objects.create(setup=lists[owner.pk], category=group, person=person, email=email)

        self.merge()

        self.assertEqual(set(SetupReviewer.objects.values_list('setup__reviewee', 'category', 'person', 'email')), {
            (self.old.pk, 'manager', blair.pk, ''), (self.old.pk, 'direct_report', None, 'guest@partner.example'),
            (casey.pk, 'manager', self.old.pk, '')})


def at_once(fn):
    barrier, results = threading.Barrier(2), []

    def worker(number):
        try:
            barrier.wait(timeout=5)
            results.append(fn(number))
        except Exception as exc:
            results.append(exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return results


@skipUnless(connection.vendor == 'postgresql', 'row locks need PostgreSQL')
class AtOnceTests(TransactionTestCase):
    serialized_rollback = True

    def test_the_same_person_twice_at_once_is_one_person(self):
        org = OrganizationFactory()
        results = at_once(lambda n: make_reviewee(org, name='Dana', email=EMAIL)[1])
        self.assertEqual(sorted(results), ['created', 'unchanged'])
        self.assertEqual(Reviewee.objects.filter(organization=org).count(), 1)

    def test_two_people_at_once_do_not_share_the_last_seat(self):
        org = on_plan(OrganizationFactory(), 1)
        results = at_once(lambda n: make_reviewee(org, name='Dana', email=f'dana{n}@acme.example'))
        self.assertEqual(sum(isinstance(r, PlanFull) for r in results), 1)
        self.assertEqual(Reviewee.objects.filter(organization=org).count(), 1)
