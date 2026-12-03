from django.test import TestCase
from django.urls import reverse

from accounts.chart_link import chart_relation, chart_shown, unplaced_with_manager
from accounts.factories import OrgUnitFactory, OrgUnitMembershipFactory, RevieweeFactory, UserProfileFactory
from accounts.models import OrgUnitMembership
from accounts.permissions import assign_organization_admin
from blik.admin_views import reviewer_state
from questionnaires.factories import QuestionnaireFactory
from reviews.group_settings import add_group, change_group, reorder_groups
from reviews.groups import groups_for
from reviews.models import ReviewCycle
from reviews.services import chart_reviewer_counts, derive_reviewers
from reviews.setup import save_review_setup


class GroupChartTests(TestCase):
    def setUp(self):
        profile = UserProfileFactory(user__email='admin@acme.example')
        self.org = profile.organization
        assign_organization_admin(profile.user)
        self.client.force_login(profile.user)
        self.questionnaire = QuestionnaireFactory(organization=self.org, is_default=True)
        self.alex = RevieweeFactory(organization=self.org, name='Alex Morgan', email='alex@acme.example')
        self.blair = RevieweeFactory(organization=self.org, name='Blair Chen', email='blair@acme.example')
        self.casey = RevieweeFactory(organization=self.org, name='Casey Jones', email='casey@acme.example')
        self.unit = OrgUnitFactory(organization=self.org, name='Engineering')
        OrgUnitMembershipFactory(unit=self.unit, reviewee=self.blair, row=0, col=0)
        OrgUnitMembershipFactory(unit=self.unit, reviewee=self.alex, row=1, col=0)
        OrgUnitMembershipFactory(unit=self.unit, reviewee=self.casey, row=1, col=1)

    def add_project_leads(self, first=False):
        code = add_group(self.org, 'Project leads', 'manager', 'berry').code
        if first:
            reorder_groups(self.org, [code, 'peer', 'manager', 'direct_report'])
        return code

    def test_chart_fills_only_the_first_manager_group(self):
        leads = self.add_project_leads()

        reviewers = derive_reviewers(self.alex)

        self.assertEqual(reviewers['manager'], [self.blair])
        self.assertNotIn(leads, reviewers)

    def test_reordering_moves_chart_managers_to_project_leads(self):
        leads = self.add_project_leads(first=True)

        reviewers = derive_reviewers(self.alex)

        self.assertEqual(reviewers[leads], [self.blair])
        self.assertNotIn('manager', reviewers)
        self.assertEqual(chart_reviewer_counts(self.org, [self.alex.pk]), {
            self.alex.pk: {leads: 1, 'peer': 1, 'direct_report': 0}})

    def test_chart_omits_a_kind_without_an_enabled_group(self):
        change_group(self.org, 'manager', is_on=False)

        self.assertEqual(derive_reviewers(self.alex), {
            'self': [self.alex], 'peer': [self.casey], 'direct_report': []})

    def test_chart_counts_omit_a_kind_without_an_enabled_group(self):
        change_group(self.org, 'manager', is_on=False)

        self.assertEqual(chart_reviewer_counts(self.org, [self.alex.pk]), {
            self.alex.pk: {'peer': 1, 'direct_report': 0}})

    def test_unplaced_people_have_no_chart_suggestion_without_a_manager_group(self):
        self.alex.unit_memberships.all().delete()
        save_review_setup(self.alex, self.questionnaire, {}, {'manager': [self.blair]}, {})
        change_group(self.org, 'manager', is_on=False)

        self.assertEqual(unplaced_with_manager(self.org), [])

    def test_quick_creation_leaves_out_a_missing_manager_kind(self):
        self.alex.unit_memberships.all().delete()
        change_group(self.org, 'manager', is_on=False)

        response = self.client.post(reverse('quick_cycle_create', args=[self.alex.uuid]), {
            'questionnaire_id': self.questionnaire.pk})

        self.assertEqual(response.status_code, 302)
        cycle = ReviewCycle.objects.get(reviewee=self.alex)
        self.assertEqual(cycle.active_categories, ['self', 'peer', 'direct_report'])
        self.assertFalse(cycle.tokens.filter(category='manager').exists())
        self.assertEqual(cycle.tokens.filter(category='peer', reviewer_email__isnull=True).count(), 3)

    def test_reviewee_page_offers_chart_placement_only_for_the_first_group_of_each_kind(self):
        leads = self.add_project_leads()
        for order, expected in (
            (['peer', 'manager', 'direct_report', leads], ['manager', 'direct_report']),
            ([leads, 'peer', 'manager', 'direct_report'], [leads, 'direct_report']),
        ):
            with self.subTest(order=order):
                reorder_groups(self.org, order)

                response = self.client.get(reverse('reviewee_detail', args=[self.alex.uuid]))

                self.assertEqual([row['code'] for row in response.context['categories']
                                  if row['offers_chart_place']], expected)

    def test_reviewee_page_drops_stale_chart_questions_for_a_second_manager_group(self):
        leads = self.add_project_leads(first=True)
        save_review_setup(self.alex, self.questionnaire, {}, {'manager': [self.casey]}, {})
        session = self.client.session
        session[f'chart_ask_{self.alex.uuid}'] = {'manager': [str(self.casey.uuid)]}
        session.save()

        response = self.client.get(reverse('reviewee_detail', args=[self.alex.uuid]))

        rows = {row['code']: row for row in response.context['categories']}
        self.assertTrue(rows[leads]['offers_chart_place'])
        self.assertEqual(rows['manager']['chart_questions'], [])

    def test_chart_relation_rejects_the_second_manager_group(self):
        leads = self.add_project_leads(first=True)
        url = reverse('reviewee_chart_relation', args=[self.alex.uuid])

        refused = self.client.get(url, {'person': self.blair.uuid, 'category': 'manager'})
        accepted = self.client.get(url, {'person': self.blair.uuid, 'category': leads})

        self.assertEqual(refused.status_code, 400)
        self.assertNotIn('state', refused.json())
        self.assertEqual(accepted.json()['state'], 'has')

    def test_posted_chart_choice_for_second_manager_group_does_not_place_anyone(self):
        self.add_project_leads(first=True)
        self.alex.unit_memberships.all().delete()

        self.client.post(reverse('reviewee_detail', args=[self.alex.uuid]), {
            'action': 'save', 'questionnaire': self.questionnaire.pk,
            'manager_reviewees': [str(self.blair.uuid)],
            f'chart_manager_{self.blair.uuid}': 'place',
            f'chart_seen_manager_{self.blair.uuid}': chart_shown(chart_relation(self.blair, self.alex)),
        })

        self.assertFalse(OrgUnitMembership.objects.filter(reviewee=self.alex).exists())
        self.assertEqual(list(self.alex.review_setup.reviewers.values_list('category', 'person_id')),
                         [('manager', self.blair.pk)])

    def test_posted_chart_choice_for_project_leads_places_the_person(self):
        leads = self.add_project_leads(first=True)
        self.alex.unit_memberships.all().delete()

        self.client.post(reverse('reviewee_detail', args=[self.alex.uuid]), {
            'action': 'save', 'questionnaire': self.questionnaire.pk,
            f'{leads}_reviewees': [str(self.blair.uuid)],
            f'chart_{leads}_{self.blair.uuid}': 'place',
            f'chart_seen_{leads}_{self.blair.uuid}': chart_shown(chart_relation(self.blair, self.alex)),
        })

        self.assertTrue(self.unit.memberships.filter(reviewee=self.alex, role=OrgUnitMembership.MEMBER).exists())
        self.assertEqual(derive_reviewers(self.alex)[leads], [self.blair])

    def test_reviewer_json_lists_current_group_codes_and_labels_in_order(self):
        leads = self.add_project_leads(first=True)
        change_group(self.org, 'manager', is_on=False)

        response = self.client.get(reverse('derive_reviewers_for_cycle'), {
            'reviewee': self.alex.uuid, 'source': 'chart'})

        data = response.json()
        self.assertEqual(data['groups'], [
            {'code': leads, 'label': 'Project leads'},
            {'code': 'peer', 'label': 'Peers'},
            {'code': 'direct_report', 'label': 'Direct Reports'},
        ])
        self.assertEqual(set(data), {'self', leads, 'peer', 'direct_report',
                                     'emails', 'source', 'flags', 'questionnaire', 'groups'})
        self.assertEqual(data[leads], [
            {'uuid': str(self.blair.uuid), 'name': 'Blair Chen', 'email': 'blair@acme.example'}])

    def test_reviewee_counts_keep_labels_order_and_zero_counts(self):
        leads = self.add_project_leads(first=True)
        counts = {self.alex.pk: {'manager': 0, 'peer': 1, 'direct_report': 0, leads: 1}}

        state = reviewer_state(self.alex, [('chart', counts)], groups_for(self.org))

        self.assertEqual(state, {'source': 'chart', 'counts': [
            ('Project leads', 1), ('Peers', 1), ('Manager', 0), ('Direct Reports', 0)]})
