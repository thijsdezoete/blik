"""An API token has full access to the data of its organization, whoever made it; a logged-in user keeps their own."""
from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import Reviewee, UserProfile
from accounts.permissions import assign_organization_admin, ensure_permission_groups
from core.models import Organization
from questionnaires.models import Question, Questionnaire, QuestionSection
from reports.services import generate_report
from reviews.models import Response, ReviewCycle, ReviewerToken

from .models import APIToken


class AccessTestCase(TestCase):
    def setUp(self):
        ensure_permission_groups()
        self.org = Organization.objects.create(
            name='Acme', email='org@acme.example', min_responses_for_anonymity=3)
        self.admin = self.user('admin')
        assign_organization_admin(self.admin)
        self.member = self.user('member')
        self.person = Reviewee.objects.get(organization=self.org, email='member@acme.example')
        self.questionnaire = Questionnaire.objects.create(
            organization=self.org, name='Feedback from peers', is_active=True)
        section = QuestionSection.objects.create(questionnaire=self.questionnaire, title='Teamwork')
        self.question = Question.objects.create(
            section=section, question_text='Shares knowledge', question_type='rating', config={'min': 1, 'max': 5})

    def user(self, name):
        user = User.objects.create_user(username=name, email=f'{name}@acme.example', password='pw')
        UserProfile.objects.create(user=user, organization=self.org, can_create_cycles_for_others=False)
        return user

    def report_with_one_peer(self, person):
        cycle = ReviewCycle.objects.create(
            reviewee=person, questionnaire=self.questionnaire, created_by=self.admin, status='completed')
        for category, value in (('self', 4), ('peer', 2)):
            token = ReviewerToken.objects.create(cycle=cycle, category=category)
            Response.objects.create(
                cycle=cycle, token=token, question=self.question, category=category, answer_data={'value': value})
        return generate_report(cycle, notify=False)

    def token_client(self, created_by, **fields):
        token = APIToken.objects.create(organization=self.org, created_by=created_by, name='Acme API', **fields)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f'Bearer {token.raw_token}')
        return client

    def session_client(self, user):
        client = APIClient()
        client.force_login(user)
        return client

    def question_groups(self, client, report):
        response = client.get(f'/api/v1/reports/{report.uuid}/')
        self.assertEqual(response.status_code, 200, response.data)
        section, = response.data['report_data']['by_section'].values()
        return section['questions'][str(self.question.id)]['by_category']


class TokenHasFullAccessTest(AccessTestCase):
    def setUp(self):
        super().setUp()
        self.colleague = Reviewee.objects.create(organization=self.org, name='Robin', email='robin@acme.example')
        self.client = self.token_client(created_by=self.member)

    def test_it_reads_every_review_and_report(self):
        report = self.report_with_one_peer(self.colleague)

        self.assertEqual(self.client.get('/api/v1/cycles/').data['count'], 1)
        self.assertEqual(self.client.get('/api/v1/reports/').data['count'], 1)
        self.assertEqual(self.client.get(f'/api/v1/reports/{report.uuid}/').status_code, 200)

    def test_it_starts_a_review_for_anyone(self):
        response = self.client.post('/api/v1/cycles/', {
            'reviewee': str(self.colleague.uuid), 'questionnaire': str(self.questionnaire.uuid)}, format='json')

        self.assertEqual(response.status_code, 201, response.data)

    def test_it_manages_people_webhooks_and_questionnaires(self):
        sections = [{'uuid': str(self.question.section.uuid), 'questions': [str(self.question.uuid)]}]
        for method, path, data, status in (
            ('post', 'reviewees/', {'name': 'Sam', 'email': 'sam@acme.example'}, 201),
            ('get', 'webhooks/', None, 200),
            ('post', f'questionnaires/{self.questionnaire.uuid}/reorder/', {'sections': sections}, 200),
        ):
            with self.subTest(path=path):
                response = getattr(self.client, method)(f'/api/v1/{path}', data, format='json')
                self.assertEqual(response.status_code, status, response.data)

    def test_it_sees_the_numbers_of_a_group_below_the_threshold(self):
        peer = self.question_groups(self.client, self.report_with_one_peer(self.colleague))['peer']

        self.assertEqual((peer['insufficient'], peer['avg'], peer['count']), (True, 2, 1))

    def test_it_sees_nothing_of_another_organization(self):
        other = Organization.objects.create(name='Globex', email='org@globex.example')
        stranger = Reviewee.objects.create(organization=other, name='Kim', email='kim@globex.example')
        report = self.report_with_one_peer(stranger)

        self.assertEqual(self.client.get('/api/v1/cycles/').data['count'], 0)
        self.assertEqual(self.client.get(f'/api/v1/reports/{report.uuid}/').status_code, 404)
        self.assertEqual(self.client.post('/api/v1/cycles/', {
            'reviewee': str(stranger.uuid), 'questionnaire': str(self.questionnaire.uuid)},
            format='json').status_code, 400)

    def test_a_token_with_scopes_does_only_what_they_list(self):
        client = self.token_client(created_by=self.member, permissions={'read:cycles': True})
        self.report_with_one_peer(self.colleague)

        self.assertEqual(client.get('/api/v1/cycles/').data['count'], 1)
        self.assertEqual(client.get('/api/v1/reports/').status_code, 403)
        self.assertEqual(client.post('/api/v1/reviewees/', {
            'name': 'Sam', 'email': 'sam@acme.example'}).status_code, 403)

    def test_it_makes_no_tokens_for_a_creator_who_may_not(self):
        response = self.client.post('/api/v1/tokens/', {'name': 'Second'}, format='json')

        self.assertEqual(response.status_code, 403)

    def test_a_token_whose_creator_is_gone_gets_nothing(self):
        client = self.token_client(created_by=None)
        self.report_with_one_peer(self.colleague)

        self.assertEqual(client.get('/api/v1/cycles/').data['count'], 0)
        self.assertEqual(client.post('/api/v1/reviewees/', {
            'name': 'Sam', 'email': 'sam@acme.example'}).status_code, 403)


class LoggedInUserTest(AccessTestCase):
    def test_a_reviewee_does_not_get_the_numbers_of_a_group_below_the_threshold(self):
        groups = self.question_groups(self.session_client(self.member), self.report_with_one_peer(self.person))

        self.assertEqual(set(groups['peer']), {'insufficient', 'message'})
        self.assertEqual(groups['self']['avg'], 4)

    def test_an_admin_gets_them(self):
        groups = self.question_groups(self.session_client(self.admin), self.report_with_one_peer(self.person))

        self.assertEqual((groups['peer']['avg'], groups['peer']['count']), (2, 1))
