"""The filters of the review list: each one narrows the list, and none shows a person of another organization."""
from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import Reviewee, UserProfile
from accounts.permissions import assign_organization_admin, ensure_permission_groups
from core.models import Organization
from questionnaires.models import Questionnaire
from reviews.models import ReviewCycle

from .models import APIToken

UNKNOWN = '00000000-0000-0000-0000-000000000000'


class CycleFilterTest(TestCase):
    def setUp(self):
        ensure_permission_groups()
        self.org = Organization.objects.create(name='Acme', email='org@acme.example')
        self.admin = User.objects.create_user(username='admin', email='admin@acme.example', password='pw')
        UserProfile.objects.create(user=self.admin, organization=self.org)
        assign_organization_admin(self.admin)
        token = APIToken.objects.create(organization=self.org, created_by=self.admin, name='Acme API')
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token.raw_token}')

        self.robin = Reviewee.objects.create(organization=self.org, name='Robin', email='robin@acme.example')
        self.sam = Reviewee.objects.create(organization=self.org, name='Sam', email='sam@acme.example')
        other = Organization.objects.create(name='Globex', email='org@globex.example')
        self.stranger = Reviewee.objects.create(organization=other, name='Kimberley', email='kim@globex.example')
        self.robin_active = self.cycle(self.robin, 'active')
        self.robin_completed = self.cycle(self.robin, 'completed')
        self.sam_active = self.cycle(self.sam, 'active')
        self.cycle(self.stranger, 'active')

    def cycle(self, reviewee, status):
        questionnaire, _created = Questionnaire.objects.get_or_create(
            organization=reviewee.organization, name='Feedback from peers')
        return ReviewCycle.objects.create(
            reviewee=reviewee, questionnaire=questionnaire, created_by=self.admin, status=status)

    def assert_lists(self, query, *cycles):
        response = self.client.get(f'/api/v1/cycles/{query}')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertCountEqual(
            [row['uuid'] for row in response.data['results']], [str(cycle.uuid) for cycle in cycles])
        self.assertEqual(response.data['count'], len(cycles))

    def test_without_a_filter_it_lists_every_review_of_the_organization(self):
        self.assert_lists('', self.robin_active, self.robin_completed, self.sam_active)

    def test_each_status_lists_only_its_own_reviews(self):
        self.assert_lists('?status=active', self.robin_active, self.sam_active)
        self.assert_lists('?status=completed', self.robin_completed)

    def test_a_reviewee_lists_only_their_own_reviews(self):
        self.assert_lists(f'?reviewee={self.robin.uuid}', self.robin_active, self.robin_completed)

    def test_the_filters_work_together(self):
        self.assert_lists(f'?reviewee={self.robin.uuid}&status=active', self.robin_active)

    def test_a_person_of_another_organization_looks_like_an_unknown_one(self):
        self.assert_lists(f'?reviewee={self.stranger.uuid}')
        self.assert_lists(f'?reviewee={UNKNOWN}')

    def test_a_value_that_cannot_be_right_is_refused_and_not_ignored(self):
        for query in ('?status=finished', '?reviewee=robin'):
            with self.subTest(query=query):
                self.assertEqual(self.client.get(f'/api/v1/cycles/{query}').status_code, 400)

    def test_the_page_of_the_api_names_nobody_of_another_organization(self):
        page = self.client.get('/api/v1/cycles/', HTTP_ACCEPT='text/html').content.decode()

        self.assertIn('Robin', page)
        self.assertNotIn('Kimberley', page)
        self.assertNotIn('kim@globex.example', page)
