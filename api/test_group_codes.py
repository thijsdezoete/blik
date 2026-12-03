"""The API writes built-in group codes and reads every cycle group code."""

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import Organization, Reviewee, User, UserProfile
from accounts.permissions import assign_organization_admin
from api.models import APIToken
from questionnaires.models import Questionnaire
from reviews.group_settings import add_group, change_group
from reviews.groups import OTHER
from reviews.models import ReviewCycle, ReviewerToken


class GroupCodesTest(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Acme')
        self.customers = add_group(self.org, 'Customers', OTHER, 'berry')
        change_group(self.org, 'peer', is_on=False)
        self.user = User.objects.create_user(username='admin', email='admin@acme.example')
        UserProfile.objects.create(user=self.user, organization=self.org)
        assign_organization_admin(self.user)
        self.user.profile.can_create_cycles_for_others = True
        self.user.profile.save()
        token = APIToken.objects.create(
            organization=self.org, created_by=self.user, name='Acme API',
        )
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token.raw_token}')
        self.reviewee = Reviewee.objects.create(
            organization=self.org, name='Alex', email='alex@acme.example',
        )
        self.questionnaire = Questionnaire.objects.create(
            organization=self.org, name='Acme feedback', is_active=True,
        )
        self.payload = {
            'reviewee': str(self.reviewee.uuid),
            'questionnaire': str(self.questionnaire.uuid),
            'send_invitations': False,
        }

    def test_create_rejects_added_group_with_builtin_category_error(self):
        response = self.client.post('/api/v1/cycles/', {
            **self.payload,
            'reviewer_emails': {self.customers.code: ['customer@acme.example']},
        }, format='json')

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data['reviewer_emails'], [
            f"Invalid category '{self.customers.code}'. Must be one of: self, peer, manager, direct_report",
        ])
        self.assertFalse(ReviewCycle.objects.exists())
        self.assertFalse(ReviewerToken.objects.exists())

    def test_create_ignores_flags_and_emails_for_absent_peer_group(self):
        for fields in (
            {'include_peer': True},
            {'reviewer_emails': {'peer': ['peer@acme.example']}},
            {'include_peer': True, 'reviewer_emails': {'peer': ['peer@acme.example']}},
        ):
            with self.subTest(fields=fields):
                response = self.client.post('/api/v1/cycles/', {
                    **self.payload, **fields,
                }, format='json')

                self.assertEqual(response.status_code, 201)
                self.assertFalse(response.data['include_peer'])
                cycle = ReviewCycle.objects.get(uuid=response.data['uuid'])
                self.assertFalse(cycle.groups.filter(code='peer').exists())
                self.assertFalse(cycle.tokens.exists())

    def test_retrieve_reads_copied_groups_and_collection_flags(self):
        cycle = ReviewCycle.objects.create(
            reviewee=self.reviewee, questionnaire=self.questionnaire, created_by=self.user,
            include_self=False, include_manager=False, include_peer=True,
        )
        change_group(self.org, self.customers.code, is_on=False)
        change_group(self.org, 'peer', is_on=True)

        response = self.client.get(f'/api/v1/cycles/{cycle.uuid}/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['categories'], ['direct_report', self.customers.code])
        self.assertFalse(response.data['include_self'])
        self.assertFalse(response.data['include_peer'])
        self.assertFalse(response.data['include_manager'])
        self.assertTrue(response.data['include_direct_report'])

    def test_progress_counts_tokens_for_added_cycle_group(self):
        cycle = ReviewCycle.objects.create(
            reviewee=self.reviewee, questionnaire=self.questionnaire, created_by=self.user,
        )
        ReviewerToken.objects.create(
            cycle=cycle, category=self.customers.code, reviewer_email='customer@acme.example',
        )
        change_group(self.org, self.customers.code, is_on=False)
        change_group(self.org, 'peer', is_on=True)

        response = self.client.get(f'/api/v1/cycles/{cycle.uuid}/progress/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.data['by_category']), {
            'self', 'manager', 'direct_report', self.customers.code,
        })
        self.assertEqual(response.data['by_category'][self.customers.code], {
            'total': 1, 'completed': 0, 'claimed': 0, 'invited': 0,
        })
