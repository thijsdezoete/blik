import uuid

from django.core import signing
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.chart_link import unplaced_with_manager
from accounts.factories import OrgUnitFactory, OrgUnitMembershipFactory, RevieweeFactory, UserProfileFactory
from accounts.models import Reviewee
from accounts.permissions import assign_organization_admin
from core.models import Organization
from questionnaires.factories import QuestionnaireFactory
from reports.models import Report
from reviews.factories import ReviewCycleFactory, ReviewerTokenFactory
from reviews.models import ReviewCycle
from reviews.setup import save_review_setup

from .admin_views import plan_bulk_cycles


class GroupQueryTests(TestCase):
    def setUp(self):
        profile = UserProfileFactory(
            user__username='acme-admin', user__email='admin@acme.example',
            user__first_name='Acme', user__last_name='Admin',
            organization__name='Acme', organization__email='admin@acme.example')
        self.user = profile.user
        self.org = profile.organization
        assign_organization_admin(self.user)
        self.client.force_login(self.user)
        self.questionnaire = QuestionnaireFactory(organization=self.org, name='Acme review')
        self.own = Reviewee.objects.get(organization=self.org, email=self.user.email)
        self.next_person = 0
        self.add_cycles(2)

    def person(self):
        self.next_person += 1
        return RevieweeFactory(
            organization=self.org, name=f'Acme colleague {self.next_person}',
            email=f'colleague{self.next_person}@acme.example', department='Engineering')

    def add_cycles(self, count=4, own=False):
        for _ in range(count):
            person = self.own if own else self.person()
            active = ReviewCycleFactory(
                reviewee=person, questionnaire=self.questionnaire, created_by=self.user)
            ReviewerTokenFactory(cycle=active, reviewer_email='peer@acme.example')
            completed = ReviewCycleFactory(
                reviewee=person, questionnaire=self.questionnaire, created_by=self.user, status='completed')
            Report.objects.create(cycle=completed, access_token=uuid.uuid4(), report_data={})

    def queries(self, url):
        with CaptureQueriesContext(connection) as captured:
            self.assertEqual(self.client.get(url).status_code, 200)
        # The profile already loads each report separately; only group queries belong to this task.
        if url == reverse('profile'):
            return sum('cycle_groups' in query['sql'] or 'reviewer_groups' in query['sql']
                       for query in captured)
        return len(captured)

    def grows(self, url, more):
        few = self.queries(url)
        more()
        return self.queries(url) - few

    def test_dashboard_queries_do_not_grow_with_groups(self):
        self.assertEqual(self.grows(reverse('admin_dashboard'), self.add_cycles), 0)

    def test_cycle_list_queries_do_not_grow_with_groups(self):
        self.assertEqual(self.grows(reverse('review_cycle_list'), self.add_cycles), 0)

    def test_feedback_overview_group_queries_do_not_grow_with_tokens(self):
        self.client.logout()
        signed = signing.dumps({'e': 'peer@acme.example', 'o': self.org.pk}, salt='feedback-overview')
        url = reverse('reviews:feedback_overview', kwargs={'signed': signed})
        counts = []
        for size, extra in ((2, 0), (6, 4)):
            self.add_cycles(extra)
            with CaptureQueriesContext(connection) as captured:
                response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.context['items']), size)
            counts.append(sum('cycle_groups' in query['sql'] for query in captured))
        self.assertEqual(counts[1], counts[0])

    def test_profile_queries_do_not_grow_with_groups(self):
        ReviewCycle.objects.filter(reviewee__organization=self.org).update(reviewee=self.own)
        self.assertEqual(self.grows(reverse('profile'), lambda: self.add_cycles(own=True)), 0)

    def test_reviewee_list_queries_do_not_grow_with_groups(self):
        self.assertLessEqual(self.grows(reverse('reviewee_list'), self.add_cycles), 2)

    def test_bulk_chart_reviewer_group_queries_do_not_grow_with_people(self):
        unit = OrgUnitFactory(organization=self.org, name='Engineering')
        OrgUnitMembershipFactory(unit=unit, reviewee=self.own, row=0, col=0)
        ids = []
        counts = []
        for size in (2, 6):
            while len(ids) < size:
                person = self.person()
                OrgUnitMembershipFactory(unit=unit, reviewee=person, row=1, col=len(ids))
                if len(ids) % 2:
                    save_review_setup(person, self.questionnaire, {},
                                      {'manager': [self.own], 'peer': [], 'direct_report': []}, {})
                ids.append(person.pk)
            reviewees = list(Reviewee.objects.filter(pk__in=ids).select_related('organization'))
            with CaptureQueriesContext(connection) as captured:
                planned, skipped = plan_bulk_cycles(reviewees, 'chart', self.questionnaire, {})
            self.assertEqual((len(planned), skipped), (size, 0))
            counts.append(sum('reviewer_groups' in query['sql'] for query in captured))
        self.assertEqual(counts[1], counts[0])

    def test_unplaced_reviewer_group_queries_do_not_grow_with_people(self):
        ReviewCycle.objects.filter(reviewee__organization=self.org).delete()
        counts = []
        for size, extra in ((2, 2), (6, 4)):
            for _ in range(extra):
                save_review_setup(self.person(), self.questionnaire, {},
                                  {'manager': [self.own], 'peer': [], 'direct_report': []}, {})
            organization = Organization.objects.get(pk=self.org.pk)
            with CaptureQueriesContext(connection) as captured:
                found = unplaced_with_manager(organization)
            self.assertEqual(len(found), size)
            counts.append(sum('reviewer_groups' in query['sql'] for query in captured))
        self.assertEqual(counts[1], counts[0])
