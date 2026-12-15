"""
Every way to add a person, against every state the person can be in: the result is the same.

A new way belongs in WAYS. test_people.OnlyOneWayTests fails when code creates people without
accounts/people.py; this file proves that the way through the app uses it.
"""
from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import transaction
from django.test import Client, TestCase
from django.urls import reverse

from accounts.factories import OrganizationInvitationFactory, UserProfileFactory
from accounts.import_service import import_reviewees
from accounts.models import Reviewee
from accounts.org_import import import_org_chart
from accounts.permissions import assign_organization_admin
from accounts.test_people import BEFORE, EMAIL, on_plan, put
from core.factories import OrganizationFactory, UserFactory

TYPED = 'Dana@ACME.example'  # how people type it
PASSWORD = 'a-Long-pass-9876'


def form(test):
    test.admin.post(reverse('reviewee_create'), {'name': 'Dana Doe', 'email': TYPED})


def picker(test):
    test.admin.post(reverse('reviewee_quick_create'), {'name': 'Dana Doe', 'email': TYPED})


def csv_file(test):
    import_org_chart(test.org, [{'name': 'Dana Doe', 'email': TYPED, 'department': 'Sales', 'manager': ''}])


def api(test):
    test.admin.post('/api/v1/reviewees/', {'name': 'Dana Doe', 'email': TYPED}, content_type='application/json')


def api_bulk(test):
    test.admin.post('/api/v1/reviewees/bulk_create/', {'reviewees': [{'name': 'Dana Doe', 'email': TYPED}]},
                    content_type='application/json')


def data_import(test):
    import_reviewees(test.org, [{'name': 'Dana Doe', 'email': TYPED}], 'overwrite')


def invitation_new_account(test):
    invitation = OrganizationInvitationFactory(organization=test.org, email=TYPED)
    client = Client()
    client.get(reverse('accept_invitation', args=[invitation.token]))
    client.post(reverse('signup_from_invitation'), {'email': TYPED, 'password1': PASSWORD, 'password2': PASSWORD})


def invitation_existing_account(test):
    UserFactory(email=EMAIL)
    invitation = OrganizationInvitationFactory(organization=test.org, email=TYPED)
    Client().get(reverse('accept_invitation', args=[invitation.token]))


WAYS = [form, picker, csv_file, api, api_bulk, data_import, invitation_new_account, invitation_existing_account]


class AdminTestCase(TestCase):
    def setUp(self):
        self.org = OrganizationFactory()
        # The admin is a person of the organization too, and takes the first seat.
        user = UserFactory(email='admin@acme.example')
        UserProfileFactory(user=user, organization=self.org)
        assign_organization_admin(user)
        self.user = user

    @property
    def admin(self):
        """A new client each time: a test that holds one cannot report a failed subtest from a parallel run."""
        client = Client()
        client.force_login(self.user)
        return client


class WaysToAddPeopleTests(AdminTestCase):
    def people(self):
        return list(Reviewee.objects.filter(organization=self.org, email__iexact=EMAIL)
                    .values_list('email', 'is_reviewee', 'is_active'))

    def each(self, ways, check):
        """check(way, before) for every way and every state before, each in a transaction of its own."""
        for way in ways:
            for before in BEFORE:
                with self.subTest(way=way.__name__, before=before), transaction.atomic():
                    cache.clear()  # the sign-up page allows ten posts per hour
                    put(self.org, before)
                    check(way, before)
                    transaction.set_rollback(True)

    def test_every_way_ends_with_one_active_reviewee(self):
        def check(way, before):
            way(self)
            self.assertEqual(self.people(), [(EMAIL, True, True)])

        self.each(WAYS, check)

    def test_a_full_plan_refuses_every_way_and_changes_nothing(self):
        on_plan(self.org, 1)

        def check(way, before):
            if before == 'reviewee':
                return  # has a seat already
            people = self.people()
            way(self)
            self.assertEqual(self.people(), people)

        self.each(WAYS, check)

    def test_a_reviewer_field_adds_a_reviewer_also_when_the_plan_is_full(self):
        on_plan(self.org, 1)

        def check(way, before):
            way(self)
            self.assertEqual(self.people(), [(EMAIL, before == 'reviewee', True)])

        def reviewer_field(test):
            test.admin.post(reverse('reviewee_quick_create'), {'name': 'Dana Doe', 'email': TYPED, 'as': 'reviewer'})

        self.each([reviewer_field], check)


class FullPlanTests(AdminTestCase):
    """What happens around the refusal. An invitation ends in a reviewee, so it needs a seat too."""

    def setUp(self):
        super().setUp()
        on_plan(self.org, 1)

    def invitations(self):
        return list(self.org.invitations.values_list('email', flat=True))

    def test_no_invitation_goes_out_without_a_seat(self):
        self.admin.post(reverse('send_invitation'), {'email': TYPED})
        self.assertEqual(self.invitations(), [])

    def test_a_reviewee_has_a_seat_and_can_be_invited(self):
        self.admin.post(reverse('send_invitation'), {'email': 'admin@acme.example'})
        self.assertEqual(self.invitations(), ['admin@acme.example'])

    def test_a_plan_that_filled_up_makes_no_account_and_keeps_the_invitation(self):
        cache.clear()
        invitation = OrganizationInvitationFactory(organization=self.org, email=EMAIL)
        client = Client()
        client.get(reverse('accept_invitation', args=[invitation.token]))
        client.post(reverse('signup_from_invitation'), {'email': EMAIL, 'password1': PASSWORD, 'password2': PASSWORD})

        invitation.refresh_from_db()
        self.assertTrue(invitation.is_valid())
        self.assertFalse(User.objects.filter(email=EMAIL).exists())

    def test_a_csv_file_that_is_one_seat_short_is_refused_as_a_whole(self):
        on_seats = self.org.subscription.plan
        on_seats.max_employees = 2
        on_seats.save()
        rows = [{'name': name, 'email': f'{name}@acme.example', 'department': '', 'manager': ''} for name in 'ab']

        _stats, errors = import_org_chart(self.org, rows)

        self.assertEqual(len(errors), 1)
        self.assertEqual(Reviewee.objects.filter(organization=self.org).count(), 1)
