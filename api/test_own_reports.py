"""The API as building blocks: a company starts reviews, sends answers, and builds its own report from several reviews.

The API flags a group below the anonymity threshold and keeps its average and count. The company decides what its own
report shows. These tests hold that contract.
"""
import json

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from accounts.models import Organization, Reviewee, User, UserProfile
from accounts.permissions import assign_organization_admin
from api.models import APIToken
from questionnaires.models import Question, Questionnaire, QuestionSection
from reviews.models import Response

SHARED = '{name} communicates clearly'
OWN = {'manager': '{name} reports risks early', 'peer': '{name} shares knowledge', 'direct_report': '{name} gives direction'}


class OwnReportTestCase(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Acme', min_responses_for_anonymity=3)
        admin = User.objects.create_user(username='admin', email='admin@acme.example')
        UserProfile.objects.create(user=admin, organization=self.org, can_create_cycles_for_others=True)
        assign_organization_admin(admin)
        token = APIToken.objects.create(organization=self.org, created_by=admin, name='Acme API')
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token.raw_token}')
        self.robin = Reviewee.objects.create(organization=self.org, name='Robin Vermeer', email='robin@acme.example')
        self.questionnaires = {group: self.create_questionnaire(group) for group in OWN}

    def create_questionnaire(self, group):
        questionnaire = Questionnaire.objects.create(organization=self.org, name=f'Feedback from {group}')
        section = QuestionSection.objects.create(questionnaire=questionnaire, title='Work')
        for order, text in enumerate([SHARED, OWN[group]]):
            Question.objects.create(section=section, question_text=text, question_type='rating',
                                    config={'min': 1, 'max': 5}, order=order)
        return questionnaire

    def start(self, group, reviewers):
        response = self.client.post('/api/v1/cycles/', {
            'reviewee': str(self.robin.uuid),
            'questionnaire': str(self.questionnaires[group].uuid),
            'include': {code: code == group for code in ['self', *OWN]},
            'reviewer_emails': {group: [f'{group}-{number}@acme.example' for number in range(reviewers)]},
            'send_invitations': False,
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def questions(self, cycle):
        sections = self.client.get(f"/api/v1/cycles/{cycle['uuid']}/questionnaire/").json()['sections']
        return [question for section in sections for question in section['questions']]

    def submit(self, cycle, token, rating):
        return self.client.post(f"/api/v1/cycles/{cycle['uuid']}/submit_responses/", {
            'token': token['uuid'],
            'responses': [{'question_uuid': question['uuid'], 'value': rating} for question in self.questions(cycle)],
        }, format='json')

    def complete(self, cycle):
        return self.client.post(f"/api/v1/cycles/{cycle['uuid']}/complete/").json()['report_uuid']

    def report(self, group, ratings):
        cycle = self.start(group, len(ratings))
        for token, rating in zip(cycle['tokens'], ratings, strict=True):
            self.assertEqual(self.submit(cycle, token, rating).status_code, 200)
        return self.read(self.complete(cycle))

    def read(self, uuid):
        return self.client.get(f'/api/v1/reports/{uuid}/').json()

    def scores(self, report):
        return {
            question['question_text']: question['by_category']
            for section in report['report_data']['by_section'].values()
            for question in section['questions'].values()
        }


class AnonymityThresholdTest(OwnReportTestCase):
    def test_a_group_below_the_threshold_is_flagged_and_keeps_its_average_and_count(self):
        report = self.report('peer', [4, 5])

        peer = self.scores(report)['Robin communicates clearly']['peer']
        self.assertEqual(report['anonymity_threshold'], 3)
        self.assertEqual((peer['insufficient'], peer['avg'], peer['count']), (True, 4.5, 2))

    def test_a_group_below_the_threshold_has_no_single_answers(self):
        peer = self.scores(self.report('peer', [4, 5]))['Robin communicates clearly']['peer']

        self.assertNotIn('responses', peer)
        self.assertNotIn('distribution', peer)

    def test_a_group_that_reaches_the_threshold_has_its_answers_and_no_flag(self):
        peer = self.scores(self.report('peer', [3, 4, 5]))['Robin communicates clearly']['peer']

        self.assertNotIn('insufficient', peer)
        self.assertEqual((peer['avg'], peer['count'], sorted(peer['responses'])), (4.0, 3, [3, 4, 5]))

    def test_one_manager_is_not_flagged(self):
        manager = self.scores(self.report('manager', [4]))['Robin communicates clearly']['manager']

        self.assertNotIn('insufficient', manager)
        self.assertEqual(manager['responses'], [4])

    def test_the_summary_of_a_group_below_the_threshold_has_the_flag_and_no_score(self):
        summary = self.report('peer', [4, 5])['report_data']['section_summary']['Work']['peer']

        self.assertTrue(summary['insufficient'])
        self.assertNotIn('avg', summary)

    def test_a_new_threshold_counts_for_existing_reports(self):
        report = self.report('peer', [4, 5])
        Organization.objects.filter(pk=self.org.pk).update(min_responses_for_anonymity=2)

        report = self.read(report['uuid'])

        self.assertEqual(report['anonymity_threshold'], 2)
        self.assertNotIn('insufficient', self.scores(report)['Robin communicates clearly']['peer'])

    def test_the_list_has_the_threshold_without_a_query_per_report(self):
        self.report('peer', [4, 5])
        with CaptureQueriesContext(connection) as one:
            self.client.get('/api/v1/reports/')
        self.report('manager', [4])
        self.report('direct_report', [3, 4, 5])
        with CaptureQueriesContext(connection) as three:
            rows = self.client.get('/api/v1/reports/').json()['results']

        self.assertEqual([row['anonymity_threshold'] for row in rows], [3, 3, 3])
        self.assertEqual(len(three), len(one))


class SeveralReviewsTest(OwnReportTestCase):
    def test_three_questionnaires_join_on_the_text_of_the_shared_question(self):
        joined = {}
        for group, ratings in {'manager': [5], 'peer': [4, 4, 4], 'direct_report': [2, 3, 4]}.items():
            for text, by_category in self.scores(self.report(group, ratings)).items():
                self.assertEqual(list(by_category), [group])
                joined.setdefault(text, {})[group] = by_category[group]['avg']

        self.assertEqual(joined, {
            'Robin communicates clearly': {'manager': 5.0, 'peer': 4.0, 'direct_report': 3.0},
            'Robin reports risks early': {'manager': 5.0},
            'Robin shares knowledge': {'peer': 4.0},
            'Robin gives direction': {'direct_report': 3.0},
        })

    def test_the_reviews_of_a_person_lead_to_their_reports(self):
        reports = {self.report(group, [4])['uuid'] for group in OWN}

        cycles = self.client.get(f'/api/v1/reviewees/{self.robin.uuid}/cycles/').json()

        self.assertEqual({cycle['report_uuid'] for cycle in cycles}, reports)
        self.assertEqual({cycle['questionnaire_name'] for cycle in cycles}, {f'Feedback from {group}' for group in OWN})

    def test_no_answer_of_the_api_names_a_reviewer(self):
        cycle = self.start('peer', 3)
        for token in cycle['tokens']:
            self.submit(cycle, token, 4)
        report = self.complete(cycle)

        for path in [f"cycles/{cycle['uuid']}/", f"cycles/{cycle['uuid']}/progress/", 'cycles/', f'reports/{report}/',
                     'reports/', f'reviewees/{self.robin.uuid}/cycles/']:
            with self.subTest(path):
                response = self.client.get(f'/api/v1/{path}')
                self.assertEqual(response.status_code, 200)
                self.assertNotIn('peer-0@acme.example', json.dumps(response.json()))


class SubmitRefusalTest(OwnReportTestCase):
    def test_a_reviewer_answers_once(self):
        cycle = self.start('peer', 1)
        self.submit(cycle, cycle['tokens'][0], 4)

        self.assertEqual(self.submit(cycle, cycle['tokens'][0], 1).status_code, 400)
        self.assertEqual({response.answer_data['value'] for response in Response.objects.all()}, {4})

    def test_a_closed_review_takes_no_answers(self):
        cycle = self.start('peer', 2)
        self.submit(cycle, cycle['tokens'][0], 4)
        self.complete(cycle)

        self.assertEqual(self.submit(cycle, cycle['tokens'][1], 1).status_code, 410)

    def test_the_token_of_another_review_is_refused(self):
        cycle, other = self.start('peer', 1), self.start('manager', 1)

        self.assertEqual(self.submit(cycle, other['tokens'][0], 4).status_code, 404)
        self.assertFalse(Response.objects.exists())
