import uuid
from html import unescape
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.factories import OrgUnitFactory, OrgUnitMembershipFactory, RevieweeFactory, UserProfileFactory
from accounts.models import OrgUnitMembership, Reviewee
from accounts.people import make_reviewee
from accounts.permissions import assign_organization_admin, assign_organization_member
from core.factories import OrganizationFactory
from questionnaires.factories import QuestionFactory, QuestionnaireFactory
from reports.context import display_report_data
from reports.models import Report
from reports.services import generate_report
from reviews.factories import ResponseFactory, ReviewCycleFactory
from reviews.models import ReviewerToken
from reviews.setup import save_review_setup


class Links(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.hrefs = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            self.hrefs.append(dict(attrs).get('href', ''))


class RevieweeOverviewTests(TestCase):
    def setUp(self):
        self.profile = UserProfileFactory(
            organization__name='Acme', organization__email='org@acme.example', user__email='admin@acme.example',
        )
        self.user = self.profile.user
        self.org = self.profile.organization
        assign_organization_admin(self.user)
        Reviewee.objects.filter(organization=self.org, email=self.user.email).delete()
        self.client.force_login(self.user)
        self.url = reverse('reviewee_list')
        self.questionnaire = QuestionnaireFactory(organization=self.org, is_default=True, name='Current review')
        self.archived = QuestionnaireFactory(organization=self.org, is_active=False, name='Archived review')
        self.alex = RevieweeFactory(organization=self.org, name='Alex Morgan', email='alex@example.test', department='People & Culture')
        self.blair = RevieweeFactory(organization=self.org, name='Blair Chen', email='blair@example.test', department='Engineering')
        self.casey = RevieweeFactory(organization=self.org, name='Casey Jones', email='casey@example.test', department='People & Culture')
        self.dana = RevieweeFactory(organization=self.org, name='Dana Park', email='dana@example.test', department='')
        old = ReviewCycleFactory(reviewee=self.alex, questionnaire=self.questionnaire, status='completed')
        self.report(old, 2, 4)
        self.active = ReviewCycleFactory(reviewee=self.alex, questionnaire=self.archived)
        complete = ReviewCycleFactory(reviewee=self.blair, questionnaire=self.questionnaire, status='completed')
        self.report(complete, 4, 3)
        ReviewCycleFactory(reviewee=self.dana, questionnaire=self.questionnaire, status='completed')

    def report(self, cycle, own, others, count=3):
        return Report.objects.create(cycle=cycle, access_token=uuid.uuid4(), report_data={
            'insights': {'overall_sentiment': {'score': others}},
            'by_section': {'1': {'questions': {'1': {'question_type': 'rating', 'by_category': {
                'self': {'count': 1, 'avg': own}, 'peer': {'count': count, 'avg': others},
            }}}}},
        })

    def people(self, response):
        return [item['reviewee'] for item in response.context['reviewees_with_latest']]

    def test_search_matches_name_email_and_department(self):
        for query, expected in [('aLeX', [self.alex]), ('blair@example.test', [self.blair]),
                                ('People & Culture', [self.alex, self.casey])]:
            with self.subTest(query=query):
                response = self.client.get(self.url, {'q': query})
                self.assertEqual(self.people(response), expected)

    def test_stages_are_exclusive_and_counts_follow_filters(self):
        expected = {'not_started': [self.casey], 'active': [self.alex], 'completed': [self.blair, self.dana]}
        for stage, people in expected.items():
            with self.subTest(stage=stage):
                response = self.client.get(self.url, {'stage': stage})
                self.assertEqual(self.people(response), people)
                self.assertEqual(response.context['total_count'], 4)
        response = self.client.get(self.url, {'department': 'People & Culture'})
        self.assertEqual(response.context['stage_counts'], {'not_started': 1, 'active': 1, 'completed': 0})
        self.assertEqual(response.context['total_count'], 2)

    def test_questionnaire_filter_uses_latest_cycle_including_archived(self):
        response = self.client.get(self.url, {'questionnaire': str(self.archived.uuid)})
        self.assertEqual(self.people(response), [self.alex])
        response = self.client.get(self.url, {'questionnaire': str(self.questionnaire.uuid)})
        self.assertEqual(self.people(response), [self.blair, self.dana])

    def test_scope_excludes_other_org_inactive_and_anonymized_people(self):
        foreign_org = OrganizationFactory()
        foreign_q = QuestionnaireFactory(organization=foreign_org, name='Foreign questionnaire')
        foreign = RevieweeFactory(organization=foreign_org, name='Foreign person', department='Secret department')
        ReviewCycleFactory(reviewee=foreign, questionnaire=foreign_q)
        RevieweeFactory(organization=self.org, is_active=False, name='Inactive person')
        RevieweeFactory(organization=self.org, email='gone@deleted.invalid', name='Anonymized person')
        response = self.client.get(self.url)
        self.assertEqual(response.context['total_count'], 4)
        for hidden in ['Foreign person', 'Foreign questionnaire', 'Secret department', 'Inactive person', 'Anonymized person']:
            self.assertNotContains(response, hidden)
        self.assertEqual(self.people(self.client.get(self.url, {'questionnaire': str(foreign_q.uuid)})), [])

    def test_invalid_filters_and_page_size_fall_back(self):
        response = self.client.get(self.url, {'stage': 'bad', 'sort': 'bad', 'questionnaire': 'not-a-uuid', 'per_page': '-1', 'page': 'bad'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['stage'], '')
        self.assertEqual(response.context['sort'], 'name')
        self.assertEqual(response.context['questionnaire_filter'], '')
        self.assertEqual(response.context['per_page'], 25)

    def test_gap_sort_still_uses_largest_distance_and_anonymity(self):
        response = self.client.get(self.url, {'sort': 'gap'})
        self.assertEqual(self.people(response)[:2], [self.alex, self.blair])
        rows = response.context['reviewees_with_latest']
        self.assertEqual([row['gap'] for row in rows[:2]], [-2, 1])
        report = Report.objects.get(cycle__reviewee=self.blair)
        report.report_data['by_section']['1']['questions']['1']['by_category']['peer']['count'] = 1
        report.save()
        response = self.client.get(self.url, {'q': 'Blair', 'sort': 'gap'})
        self.assertIsNone(response.context['reviewees_with_latest'][0]['gap'])

    def test_archived_previous_questionnaire_defaults_to_active_choice(self):
        response = self.client.get(self.url, {'q': 'Alex'})
        item = response.context['reviewees_with_latest'][0]
        self.assertEqual(item['latest_questionnaire'], self.archived)
        self.assertEqual(item['selected_questionnaire'], self.questionnaire)
        self.assertEqual(item['active_cycle'], self.active)
        self.assertIsNotNone(item['latest_completed_report'])

    def test_a_row_gets_the_scores_of_its_newest_report(self):
        latest = ReviewCycleFactory(reviewee=self.alex, questionnaire=self.questionnaire, status='completed')
        report = self.report(latest, 3, 5)
        previous = Report.objects.filter(cycle__reviewee=self.alex).exclude(pk=report.pk).get()
        report.report_data['comparison'] = {
            'previous_cycle_date': previous.cycle.created_at.date().isoformat(),
            'overall_trend': {'change': 1.0},
        }
        report.save()
        # Neither an unavailable report nor a report on a running review is a result.
        unavailable = ReviewCycleFactory(reviewee=self.alex, questionnaire=self.questionnaire, status='completed')
        hidden = self.report(unavailable, 1, 1)
        hidden.available = False
        hidden.save()
        running = ReviewCycleFactory(reviewee=self.alex, questionnaire=self.archived)
        self.report(running, 2, 2)

        response = self.client.get(self.url)

        rows = {item['reviewee'].pk: item for item in response.context['reviewees_with_latest']}
        scores = rows[self.alex.pk].get('scores')
        self.assertIsNotNone(scores)
        self.assertEqual(scores['score'], 5.0)
        self.assertEqual(scores['change'], 1.0)
        self.assertEqual(scores['points'], [4.0, 5.0])
        self.assertTrue(scores['spark']['line'])
        self.assertIsNone(rows[self.casey.pk]['scores'])
        self.assertIsNone(rows[self.dana.pk]['scores'])
        self.assertEqual(rows[self.blair.pk]['scores']['points'], [3.0])
        self.assertEqual(rows[self.blair.pk]['scores']['spark'], {'line': '', 'dot': {'x': 90.0, 'y': 14.0}})

    def test_the_own_row_reads_the_reviewees_version(self):
        self.org.hide_below_threshold_from_managers = False
        self.org.save()
        profile = UserProfileFactory(organization=self.org, user__email='reader@acme.example')
        assign_organization_member(profile.user)
        person = make_reviewee(self.org, email=profile.user.email)[0]
        # Email matching is case-insensitive, as on the person's page.
        person.email = 'Reader@acme.example'
        person.save()
        question = QuestionFactory(section__questionnaire=self.questionnaire)
        cycle = ReviewCycleFactory(reviewee=person, questionnaire=self.questionnaire, status='completed')
        for category, rating in [('self', 2), ('manager', 3), ('peer', 5), ('peer', 5)]:
            token = ReviewerToken.objects.create(cycle=cycle, category=category)
            ResponseFactory(cycle=cycle, question=question, token=token, answer_data={'value': rating})
        report = generate_report(cycle)

        response = self.client.get(self.url)

        admin_row = next(item for item in response.context['reviewees_with_latest'] if item['reviewee'] == person)
        self.assertIsNotNone(admin_row.get('scores'))
        self.assertEqual(admin_row['scores']['score'], report.report_data['insights']['overall_sentiment']['score'])
        self.assertEqual(admin_row['scores']['score'], 4.0)

        self.client.force_login(profile.user)
        response = self.client.get(self.url)

        own_row = next(item for item in response.context['reviewees_with_latest'] if item['reviewee'] == person)
        self.assertEqual(own_row['scores']['score'], display_report_data(report)['insights']['overall_sentiment']['score'])
        self.assertEqual(own_row['scores']['score'], 3.0)
        self.assertEqual(own_row['scores']['points'], [3.0])
        self.assertIsNone(own_row['scores']['change'])

    def test_pagination_links_preserve_encoded_filters(self):
        Reviewee.objects.bulk_create([
            Reviewee(organization=self.org, name=f'Person {i:02}', email=f'p{i}@example.test', department='Research & Development')
            for i in range(26)
        ])
        params = {'q': 'Person', 'department': 'Research & Development', 'stage': 'not_started', 'sort': 'name_desc', 'per_page': 25}
        response = self.client.get(self.url, params)
        links = Links(response.content.decode()).hrefs
        page_two = [parse_qs(urlsplit(unescape(href)).query) for href in links if parse_qs(urlsplit(unescape(href)).query).get('page') == ['2']]
        self.assertTrue(page_two)
        for query in page_two:
            for key, value in params.items():
                self.assertEqual(query[key], [str(value)])
        response = self.client.get(self.url, {**params, 'page': 2})
        self.assertEqual(len(self.people(response)), 1)

    def test_filtered_empty_state_preserves_controls(self):
        response = self.client.get(self.url, {'q': 'No matches'})
        self.assertContains(response, 'No people match these filters.')
        self.assertContains(response, 'Clear filters')
        self.assertContains(response, 'value="No matches"')
        self.assertNotContains(response, 'Add your first reviewee')

    def test_members_do_not_get_management_actions(self):
        assign_organization_member(self.user)
        response = self.client.get(self.url)
        for route in ['quick_cycle_create', 'reviewee_edit', 'reviewee_delete']:
            self.assertNotContains(response, reverse(route, args=[self.alex.uuid]))

    def test_reviewers_column_says_where_each_person_gets_reviewers(self):
        # Alex has an earlier cycle; give it a reviewer by email
        ReviewerToken.objects.create(cycle=self.active, category='peer', reviewer_email='erin@example.test')
        save_review_setup(
            self.blair, self.questionnaire,
            {'include_self': True, 'include_manager': True, 'include_peer': True, 'include_direct_report': False},
            {'manager': [self.alex], 'peer': [], 'direct_report': []},
            {'manager': [], 'peer': ['erin@example.test', 'finn@example.test'], 'direct_report': []})
        unit = OrgUnitFactory(organization=self.org)
        OrgUnitMembershipFactory(unit=unit, reviewee=self.alex, row=0, col=0)
        OrgUnitMembershipFactory(unit=unit, reviewee=self.casey, row=1, col=0)

        response = self.client.get(self.url)

        # Per person: the source, and the numbers for peers, manager and direct reports (as far as the source has them)
        self.assertEqual(self.reviewer_states(response), {
            'Blair Chen': ('saved', [2, 1]),
            'Casey Jones': ('chart', [0, 1, 0]),
            'Alex Morgan': ('chart', [0, 0, 1]),
            'Dana Park': ('none', None),
        })
        OrgUnitMembership.objects.filter(unit=unit).delete()
        states = self.reviewer_states(self.client.get(self.url))
        self.assertEqual(states['Alex Morgan'], ('previous', [1, 0, 0]))
        self.assertEqual(states['Casey Jones'], ('none', None))

    def reviewer_states(self, response):
        return {
            item['reviewee'].name: (item['reviewers']['source'],
                                    [n for _label, n in item['reviewers']['counts']] if 'counts' in item['reviewers'] else None)
            for item in response.context['reviewees_with_latest']}

    def test_an_empty_saved_list_counts_as_no_reviewers(self):
        save_review_setup(
            self.dana, self.questionnaire,
            {'include_self': True, 'include_manager': True, 'include_peer': True, 'include_direct_report': True},
            {'manager': [], 'peer': [], 'direct_report': []}, {'manager': [], 'peer': [], 'direct_report': []})
        unit = OrgUnitFactory(organization=self.org)
        OrgUnitMembershipFactory(unit=unit, reviewee=self.alex, row=0, col=0)
        OrgUnitMembershipFactory(unit=unit, reviewee=self.dana, row=1, col=0)

        response = self.client.get(self.url)

        dana = next(item for item in response.context['reviewees_with_latest'] if item['reviewee'] == self.dana)
        self.assertEqual(dana['reviewers']['source'], 'none')

    def item(self, person):
        response = self.client.get(self.url)
        return next(item for item in response.context['reviewees_with_latest'] if item['reviewee'] == person)

    def prepare(self, person, questionnaire, **flags):
        save_review_setup(
            person, questionnaire,
            {'include_self': True, 'include_manager': True, 'include_peer': True, 'include_direct_report': True, **flags},
            {'manager': [], 'peer': [], 'direct_report': []},
            {'manager': [], 'peer': ['erin@example.test'], 'direct_report': []})

    def test_a_person_without_a_review_shows_the_questionnaire_of_the_saved_list(self):
        prepared = QuestionnaireFactory(organization=self.org, name='Prepared review')
        self.prepare(self.casey, prepared)

        self.assertEqual(self.item(self.casey)['prepared_questionnaire'], prepared)
        self.assertIsNone(self.item(self.dana)['prepared_questionnaire'])

    def test_the_start_dialog_selects_the_questionnaire_of_the_saved_list(self):
        prepared = QuestionnaireFactory(organization=self.org, name='Prepared review')
        self.prepare(self.blair, prepared)

        self.assertEqual(self.item(self.blair)['selected_questionnaire'], prepared)

    def test_an_archived_questionnaire_of_a_saved_list_is_not_prepared(self):
        self.prepare(self.casey, self.archived)

        casey = self.item(self.casey)
        self.assertIsNone(casey['prepared_questionnaire'])
        self.assertEqual(casey['selected_questionnaire'], self.questionnaire)

    def test_reviewers_in_a_category_left_out_are_told_apart_from_no_reviewers(self):
        self.prepare(self.casey, self.questionnaire, include_peer=False)
        self.prepare(self.dana, self.questionnaire)

        response = self.client.get(self.url)

        self.assertEqual(response.context['reviewers_left_out'], {self.casey.id})

    def test_members_get_no_reviewers_column(self):
        assign_organization_member(self.user)

        response = self.client.get(self.url)

        self.assertIs(response.context['shows_reviewers'], False)
        self.assertTrue(all(item['reviewers'] is None for item in response.context['reviewees_with_latest']))

    def test_a_user_without_an_email_gets_no_row_of_a_person_without_an_email(self):
        assign_organization_member(self.user)
        self.user.email = ''
        self.user.save()
        RevieweeFactory(organization=self.org, name='No Address', email='')

        response = self.client.get(self.url)

        self.assertEqual(response.context['reviewees_with_latest'], [])

    def test_query_count_does_not_grow_per_row(self):
        with CaptureQueriesContext(connection) as small:
            self.client.get(self.url)
        Report.objects.update(available=False)
        with CaptureQueriesContext(connection) as small_without_reports:
            self.client.get(self.url)
        Report.objects.update(available=True)
        for i in range(15):
            person = RevieweeFactory(organization=self.org, name=f'Person {i}', email=f'person{i}@acme.example')
            ReviewCycleFactory(reviewee=person, questionnaire=self.questionnaire)
        with CaptureQueriesContext(connection) as large:
            self.client.get(self.url)
        self.assertLessEqual(len(large), len(small) + 2)
        self.assertEqual(len(large), len(small))
        Report.objects.update(available=False)
        with CaptureQueriesContext(connection) as large_without_reports:
            self.client.get(self.url)
        self.assertEqual(len(large_without_reports), len(small_without_reports))
