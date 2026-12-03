"""Organization groups in the API and their collection flags on new cycles."""

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.models import Organization, Reviewee, User, UserProfile
from accounts.permissions import assign_organization_admin
from api.models import APIToken
from questionnaires.models import Questionnaire
from reviews.group_settings import add_group, change_group, reorder_groups
from reviews.groups import OTHER
from reviews.models import ReviewCycle, ReviewerToken
from subscriptions.models import RoundPurchase
from subscriptions.utils import cycle_credits


class OrganizationGroupsTest(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Acme')
        self.customers = add_group(self.org, 'Customers', OTHER, 'berry', names={'de': 'Kunden'})
        reorder_groups(self.org, [self.customers.code, 'peer', 'manager', 'direct_report'])
        change_group(self.org, 'peer', is_on=False)
        self.user = User.objects.create_user(username='admin', email='admin@acme.example')
        UserProfile.objects.create(user=self.user, organization=self.org, can_create_cycles_for_others=True)
        assign_organization_admin(self.user)
        self.token = APIToken.objects.create(
            organization=self.org, created_by=self.user, name='Acme API',
        )
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.token.raw_token}')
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

    def test_list_includes_off_groups_in_position_order_with_one_group_query(self):
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get('/api/v1/groups/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(reverse('api:group-list'), '/api/v1/groups/')
        self.assertEqual(response.data, [
            {'code': 'self', 'name': 'Self', 'kind': 'self', 'colour': None, 'order': 0, 'is_on': True},
            {'code': self.customers.code, 'name': 'Customers', 'kind': 'other', 'colour': 'berry',
             'order': 1, 'is_on': True},
            {'code': 'peer', 'name': 'Peers', 'kind': 'peer', 'colour': 'green', 'order': 2, 'is_on': False},
            {'code': 'manager', 'name': 'Manager', 'kind': 'manager', 'colour': 'amber',
             'order': 3, 'is_on': True},
            {'code': 'direct_report', 'name': 'Direct Reports', 'kind': 'direct_report', 'colour': 'blue',
             'order': 4, 'is_on': True},
        ])
        group_queries = [query['sql'] for query in queries if '"reviewer_groups"' in query['sql']]
        self.assertEqual(len(group_queries), 1)
        self.assertTrue(group_queries[0].startswith('SELECT'))

    def test_list_uses_request_language(self):
        for query in ('lang=de', 'lang=de-informal'):
            with self.subTest(query=query):
                response = self.client.get(f'/api/v1/groups/?{query}')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data[1]['name'], 'Kunden')
                self.assertEqual(response.data[3]['name'], 'Führungskraft')

    def test_other_token_gets_only_its_organization_groups(self):
        organization = Organization.objects.create(name='Acme Projects')
        leads = add_group(organization, 'Project leads', OTHER, 'berry')
        user = User.objects.create_user(username='projects', email='projects@acme.example')
        UserProfile.objects.create(user=user, organization=organization)
        assign_organization_admin(user)
        token = APIToken.objects.create(organization=organization, created_by=user, name='Projects API')
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token.raw_token}')

        response = self.client.get('/api/v1/groups/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual([row['code'] for row in response.data],
                         ['self', 'peer', 'manager', 'direct_report', leads.code])
        self.assertTrue(response.data[1]['is_on'])

    def test_default_list_does_not_make_rows(self):
        self.org.reviewer_groups.all().delete()
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get('/api/v1/groups/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual([row['code'] for row in response.data], ['self', 'peer', 'manager', 'direct_report'])
        self.assertEqual([row['order'] for row in response.data], [0, 1, 2, 3])
        self.assertEqual([row['colour'] for row in response.data], [None, 'green', 'amber', 'blue'])
        self.assertTrue(all(row['is_on'] for row in response.data))
        self.assertEqual(len([query for query in queries if '"reviewer_groups"' in query['sql']]), 1)
        self.assertFalse(self.org.reviewer_groups.exists())

    def test_list_requires_cycles_read_scope(self):
        for permissions, expected in (
            ({'read:cycles': True}, 200),
            ({'read:reviewees': True}, 403),
            ({'write:cycles': True}, 403),
        ):
            with self.subTest(permissions=permissions):
                self.token.permissions = permissions
                self.token.save()
                self.assertEqual(self.client.get('/api/v1/groups/').status_code, expected)

    def test_groups_cannot_be_written(self):
        for method in ('post', 'put', 'delete'):
            with self.subTest(method=method):
                response = getattr(self.client, method)('/api/v1/groups/', {}, format='json')
                self.assertEqual(response.status_code, 405)

    def test_emails_accept_customers_and_skip_off_peers(self):
        response = self.client.post('/api/v1/cycles/', {
            **self.payload,
            'reviewer_emails': {self.customers.code: ['a@acme.example'], 'peer': ['b@acme.example']},
        }, format='json')

        self.assertEqual(response.status_code, 201)
        cycle = ReviewCycle.objects.get(uuid=response.data['uuid'])
        self.assertEqual(list(cycle.tokens.values_list('category', 'reviewer_email')),
                         [(self.customers.code, 'a@acme.example')])
        self.assertEqual([token['category'] for token in response.data['tokens']], [self.customers.code])

    def test_unknown_email_code_lists_active_codes_in_organization_order(self):
        response = self.client.post('/api/v1/cycles/', {
            **self.payload, 'reviewer_emails': {'nope': ['a@acme.example']},
        }, format='json')

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data['reviewer_emails'], [
            f"Invalid category 'nope'. Must be one of: self, {self.customers.code}, manager, direct_report",
        ])
        self.assertFalse(ReviewCycle.objects.exists())

    def test_include_selects_custom_and_builtin_groups(self):
        response = self.client.post('/api/v1/cycles/', {
            **self.payload, 'include': {self.customers.code: False, 'manager': False},
            'reviewer_emails': {self.customers.code: ['a@acme.example']},
        }, format='json')

        self.assertEqual(response.status_code, 201)
        self.assertFalse(response.data['include_manager'])
        self.assertNotIn('include', response.data)
        cycle = ReviewCycle.objects.get(uuid=response.data['uuid'])
        self.assertEqual(cycle.active_categories, ['self', 'direct_report'])
        self.assertFalse(cycle.tokens.exists())
        detail = self.client.get(f'/api/v1/cycles/{cycle.uuid}/')
        self.assertEqual(detail.data['categories'], ['self', 'direct_report'])

    def test_include_ignores_off_groups(self):
        for code in ('peer', self.customers.code):
            if code == self.customers.code:
                change_group(self.org, code, is_on=False)
            with self.subTest(code=code):
                response = self.client.post('/api/v1/cycles/', {
                    **self.payload, 'include': {code: True},
                    'reviewer_emails': {code: ['a@acme.example']},
                }, format='json')
                self.assertEqual(response.status_code, 201)
                self.assertFalse(response.data['include_peer'])
                cycle = ReviewCycle.objects.get(uuid=response.data['uuid'])
                self.assertNotIn(code, cycle.active_categories)
                self.assertFalse(cycle.tokens.exists())

    def test_include_rejects_unknown_code(self):
        response = self.client.post('/api/v1/cycles/', {
            **self.payload, 'include': {'nope': True},
        }, format='json')

        self.assertEqual(response.status_code, 400)
        self.assertIn('include', response.data)
        self.assertFalse(ReviewCycle.objects.exists())

    def test_include_conflicts_leave_no_cycle_and_spend_no_credits(self):
        change_group(self.org, 'peer', is_on=True)
        RoundPurchase.objects.create(organization=self.org, cycles_remaining=20)
        before = cycle_credits(self.org)
        for code in ('manager', 'peer', 'self', 'direct_report'):
            for explicit in (True, False):
                with self.subTest(code=code, explicit=explicit):
                    response = self.client.post('/api/v1/cycles/', {
                        **self.payload, f'include_{code}': explicit, 'include': {code: not explicit},
                    }, format='json')
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(response.data['include'], [f'"include" and "include_{code}" disagree.'])
                    self.assertFalse(ReviewCycle.objects.exists())
                    self.assertFalse(ReviewerToken.objects.exists())
                    self.assertEqual(cycle_credits(self.org), before)

    def test_matching_include_flags_and_self_are_accepted(self):
        response = self.client.post('/api/v1/cycles/', {
            **self.payload, 'include_manager': False, 'include': {'manager': False, 'self': False},
        }, format='json')

        self.assertEqual(response.status_code, 201)
        self.assertFalse(response.data['include_manager'])
        self.assertFalse(response.data['include_self'])

    def test_default_unknown_email_error_is_unchanged(self):
        self.org.reviewer_groups.all().delete()
        response = self.client.post('/api/v1/cycles/', {
            **self.payload, 'reviewer_emails': {'nope': ['a@acme.example']},
        }, format='json')

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data['reviewer_emails'], [
            "Invalid category 'nope'. Must be one of: self, peer, manager, direct_report",
        ])
