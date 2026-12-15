from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import transaction
from django.test import Client, TestCase
from django.urls import reverse

from accounts.factories import OrganizationInvitationFactory, RevieweeFactory, UserProfileFactory
from accounts.import_service import import_reviewees
from accounts.models import Reviewee
from accounts.org_import import import_org_chart
from accounts.permissions import assign_organization_admin, set_user_permission
from accounts.test_people import BEFORE, EMAIL, on_plan, put
from core.factories import OrganizationFactory, UserFactory
from reviews.factories import ReviewCycleFactory

TYPED = 'Dana@ACME.example'
PASSWORD = 'a-Long-pass-9876'



def seen(response):
    return response.content.decode()


def form(test):
    return seen(test.admin.post(reverse('reviewee_create'), {'name': 'Dana Doe', 'email': TYPED}, follow=True))


def picker(test):
    return seen(test.admin.post(reverse('reviewee_quick_create'), {'name': 'Dana Doe', 'email': TYPED}))


def csv_file(test):
    return str(import_org_chart(
        test.org, [{'name': 'Dana Doe', 'email': TYPED, 'department': 'Sales', 'manager': ''}]))


def api(test):
    return seen(test.admin.post('/api/v1/reviewees/', {'name': 'Dana Doe', 'email': TYPED},
                                content_type='application/json'))


def api_bulk(test):
    return seen(test.admin.post('/api/v1/reviewees/bulk_create/', {'reviewees': [{'name': 'Dana Doe', 'email': TYPED}]},
                                content_type='application/json'))


def data_import(test):
    return str(import_reviewees(test.org, [{'name': 'Dana Doe', 'email': TYPED}], 'overwrite'))


def reviewer_field(test):
    test.admin.post(reverse('reviewee_quick_create'), {'name': 'Dana Doe', 'email': TYPED, 'as': 'reviewer'})


def invite(test):
    test.admin.post(reverse('send_invitation'), {'email': TYPED})
    return accept(test.org.invitations.get(email=EMAIL))


def accept(invitation):
    guest = Client()
    guest.get(reverse('accept_invitation', args=[invitation.token]))
    return guest


def sign_up(guest):
    guest.post(reverse('signup_from_invitation'), {'email': TYPED, 'password1': PASSWORD, 'password2': PASSWORD})


def team_member_new_account(test):
    sign_up(invite(test))


def team_member_existing_account(test):
    UserFactory(email=EMAIL)
    invite(test)


TO_REVIEWEE = [form, picker, csv_file, api, api_bulk, data_import]
TO_REVIEWER = [reviewer_field, team_member_new_account, team_member_existing_account]


class AdminTestCase(TestCase):
    def setUp(self):
        self.org = OrganizationFactory()
        user = UserFactory(email='admin@acme.example')
        UserProfileFactory(user=user, organization=self.org)
        assign_organization_admin(user)
        self.user = user

    @property
    def admin(self):
        client = Client()
        client.force_login(self.user)
        return client


class WaysToAddPeopleTests(AdminTestCase):
    def people(self):
        return list(Reviewee.objects.filter(organization=self.org, email__iexact=EMAIL)
                    .values_list('email', 'is_reviewee', 'is_active'))

    def each(self, ways, check):
        for way in ways:
            for before in BEFORE:
                with self.subTest(way=way.__name__, before=before), transaction.atomic():
                    cache.clear()
                    put(self.org, before)
                    check(way, before)
                    transaction.set_rollback(True)

    def test_every_way_to_a_reviewee_ends_with_one_active_reviewee(self):
        def check(way, before):
            way(self)
            self.assertEqual(self.people(), [(EMAIL, True, True)])

        self.each(TO_REVIEWEE, check)

    def test_a_full_plan_refuses_a_reviewee_with_the_reason_and_changes_nothing(self):
        on_plan(self.org, 1)
        RevieweeFactory(organization=self.org)

        def check(way, before):
            if before == 'reviewee':
                return
            people = self.people()
            self.assertIn('plan limit of 1 reviewees', way(self))
            self.assertEqual(self.people(), people)

        self.each(TO_REVIEWEE, check)

    def test_every_way_to_a_reviewer_works_also_when_the_plan_is_full(self):
        on_plan(self.org, 1)
        RevieweeFactory(organization=self.org)

        def check(way, before):
            way(self)
            self.assertEqual(self.people(), [(EMAIL, before == 'reviewee', True)])

        self.each(TO_REVIEWER, check)

    def test_a_csv_file_that_is_one_seat_short_is_refused_as_a_whole(self):
        on_plan(self.org, 1)
        rows = [{'name': name, 'email': f'{name}@acme.example', 'department': '', 'manager': ''} for name in 'ab']

        _stats, errors = import_org_chart(self.org, rows)

        self.assertEqual(len(errors), 1)
        self.assertFalse(Reviewee.objects.reviewees(self.org).exists())


class DeactivatedPersonTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.dana = put(self.org, 'deactivated reviewee')

    def is_active(self):
        self.dana.refresh_from_db()
        return self.dana.is_active

    def test_an_invitation_from_before_gives_no_access(self):
        invitation = OrganizationInvitationFactory(organization=self.org, email=EMAIL)
        guest = accept(invitation)
        sign_up(guest)
        self.assertFalse(User.objects.filter(email=EMAIL).exists())

        UserFactory(email=EMAIL)
        accept(invitation)
        self.assertFalse(User.objects.filter(email=EMAIL, profile__isnull=False).exists())
        self.assertFalse(self.is_active())

    def test_one_who_may_only_invite_cannot_bring_them_back(self):
        self.user.groups.clear()
        set_user_permission(self.user, 'can_invite_members', True)
        self.admin.post(reverse('send_invitation'), {'email': EMAIL})
        self.assertFalse(self.org.invitations.exists())
        self.assertFalse(self.is_active())

    def test_a_running_review_must_be_closed_first(self):
        ReviewCycleFactory(reviewee=self.dana, status='active')
        self.admin.post(reverse('send_invitation'), {'email': EMAIL})
        reviewer_field(self)
        self.assertFalse(self.is_active())
