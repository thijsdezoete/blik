"""Permission smoke tests for the reviewee views in blik/admin_views.py.

These three views used to check the permission inline; the checks now sit in
decorators. The tests pin down what the checks do, not how they are written.
"""
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from accounts.models import Reviewee, UserProfile
from accounts.permissions import (
    assign_organization_admin,
    assign_organization_member,
    ensure_permission_groups,
    set_user_permission,
)
from core.models import Organization
from questionnaires.models import Questionnaire
from reviews.models import ReviewCycle


class RevieweeViewPermissionTestCase(TestCase):
    def setUp(self):
        ensure_permission_groups()
        self.org = Organization.objects.create(name='Acme', email='org@acme.example')

        self.admin = User.objects.create_user(
            username='admin', email='admin@acme.example', password='pw')
        UserProfile.objects.create(user=self.admin, organization=self.org)
        assign_organization_admin(self.admin)

        self.member = User.objects.create_user(
            username='member', email='member@acme.example', password='pw')
        UserProfile.objects.create(user=self.member, organization=self.org)
        assign_organization_member(self.member)

        self.reviewee = Reviewee.objects.create(
            organization=self.org, name='Dana Doe', email='dana@acme.example')


class RevieweeEditAccessTests(RevieweeViewPermissionTestCase):
    def _url(self):
        return reverse('reviewee_edit', args=[self.reviewee.uuid])

    def test_member_is_redirected_to_the_reviewee_list(self):
        self.client.force_login(self.member)
        response = self.client.get(self._url())
        self.assertRedirects(response, reverse('reviewee_list'))

    def test_member_cannot_rename_a_reviewee(self):
        self.client.force_login(self.member)
        self.client.post(self._url(), {'name': 'Renamed', 'email': 'dana@acme.example'})

        self.reviewee.refresh_from_db()
        self.assertEqual(self.reviewee.name, 'Dana Doe')

    def test_admin_can_rename_a_reviewee(self):
        self.client.force_login(self.admin)
        self.client.post(self._url(), {'name': 'Renamed', 'email': 'dana@acme.example'})

        self.reviewee.refresh_from_db()
        self.assertEqual(self.reviewee.name, 'Renamed')


    def test_an_email_of_another_person_gets_a_readable_error(self):
        self.client.force_login(self.admin)
        response = self.client.post(self._url(), {'name': 'Dana Doe', 'email': 'member@acme.example'})

        self.assertEqual([str(m) for m in response.context['messages']],
                         ['Another person in your organization already has this email address.'])
        self.reviewee.refresh_from_db()
        self.assertEqual(self.reviewee.email, 'dana@acme.example')


class RevieweeCreateExistingPersonTests(RevieweeViewPermissionTestCase):
    """Creating a person whose email is already there used to show the raw database error."""

    def _create(self, user, email='Dana@acme.example'):
        self.client.force_login(user)
        return self.client.post(reverse('reviewee_create'), {'name': 'Someone Else', 'email': email})

    def _people(self, email='dana@acme.example'):
        return list(Reviewee.objects.filter(organization=self.org, email__iexact=email).values_list('name', 'is_active'))

    def _deactivate(self):
        Reviewee.objects.filter(pk=self.reviewee.pk).update(is_active=False)

    def test_an_active_person_is_opened_unchanged(self):
        response = self._create(self.admin)

        self.assertRedirects(response, reverse('reviewee_detail', args=[self.reviewee.uuid]))
        self.assertEqual(self._people(), [('Dana Doe', True)])

    def test_a_member_who_adds_themselves_gets_their_own_page(self):
        own = Reviewee.objects.get(organization=self.org, email='member@acme.example')

        response = self._create(self.member, email='member@acme.example')

        self.assertRedirects(response, reverse('reviewee_detail', args=[own.uuid]))

    def test_an_admin_gets_a_deactivated_person_back(self):
        self._deactivate()

        response = self._create(self.admin)

        self.assertRedirects(response, reverse('reviewee_detail', args=[self.reviewee.uuid]))
        self.assertEqual(self._people(), [('Dana Doe', True)])

    def test_reactivating_respects_the_employee_limit(self):
        self._deactivate()

        with patch('blik.admin_views.check_employee_limit', return_value=(False, 'Limit reached')):
            self._create(self.admin)

        self.assertEqual(self._people(), [('Dana Doe', False)])

    def test_one_who_may_only_invite_cannot_reactivate(self):
        self._deactivate()
        set_user_permission(self.member, 'can_invite_members', True)

        self._create(self.member)

        self.assertEqual(self._people(), [('Dana Doe', False)])


class RevieweeDeleteAccessTests(RevieweeViewPermissionTestCase):
    def _url(self):
        return reverse('reviewee_delete', args=[self.reviewee.uuid])

    def test_member_cannot_deactivate_a_reviewee(self):
        self.client.force_login(self.member)
        self.client.post(self._url())

        self.reviewee.refresh_from_db()
        self.assertTrue(self.reviewee.is_active)

    def test_admin_can_deactivate_a_reviewee(self):
        self.client.force_login(self.admin)
        self.client.post(self._url())

        self.reviewee.refresh_from_db()
        self.assertFalse(self.reviewee.is_active)


class QuickCycleCreateAccessTests(RevieweeViewPermissionTestCase):
    def setUp(self):
        super().setUp()
        self.questionnaire = Questionnaire.objects.create(
            name='Professional Skills', organization=self.org)

    def _url(self):
        return reverse('quick_cycle_create', args=[self.reviewee.uuid])

    def test_member_cannot_start_a_cycle_for_someone_else(self):
        self.client.force_login(self.member)
        self.client.post(self._url(), {'questionnaire_id': self.questionnaire.id})

        self.assertFalse(ReviewCycle.objects.filter(reviewee=self.reviewee).exists())

    def test_admin_can_start_a_cycle(self):
        self.client.force_login(self.admin)
        self.client.post(self._url(), {'questionnaire_id': self.questionnaire.id})

        self.assertTrue(ReviewCycle.objects.filter(reviewee=self.reviewee).exists())

    def test_require_post_runs_before_the_permission_check(self):
        """A member GETting the URL gets 405, not the permission redirect."""
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(self._url()).status_code, 405)
