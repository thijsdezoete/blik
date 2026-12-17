import re
from collections import namedtuple
from contextlib import suppress
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.test import Client, TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.factories import RevieweeFactory, UserProfileFactory
from accounts.import_service import import_review_cycles
from accounts.models import Reviewee, UserProfile
from accounts.org_import import import_org_chart
from accounts.permissions import assign_organization_admin
from api.models import APIToken
from core.factories import OrganizationFactory, UserFactory
from questionnaires.factories import QuestionFactory, QuestionnaireFactory
from reports.services import generate_report
from reviews.factories import ReviewCycleFactory, ReviewerTokenFactory
from reviews.models import ReviewCycle
from subscriptions.testing import grant, subscribe
from subscriptions.utils import NoCycleCredits, purchased_credits

NEW = {'name': 'Dana Doe', 'email': 'dana@acme.example'}


def plan_for(organization, seats, **kwargs):
    plan = subscribe(organization, **kwargs).plan
    plan.max_employees = seats
    plan.save()


def subscribed_with_credits(organization):
    plan_for(organization, 10)
    grant(organization, 3)


def canceled_with_credits(organization):
    plan_for(organization, 1, status='canceled')
    grant(organization, 3)


SITUATIONS = {
    'self-hosted': lambda org: None,
    'subscription with room': lambda org: plan_for(org, 10),
    'trial with room': lambda org: plan_for(org, 10, status='trialing'),
    'subscription, full': lambda org: plan_for(org, 1),
    'subscription and credits': subscribed_with_credits,
    'lapsed subscription': lambda org: plan_for(org, 10, status='canceled'),
    'lapsed subscription and credits': canceled_with_credits,
    'credits': lambda org: grant(org, 3),
    'no credits left': lambda org: grant(org, 0),
}


def reviewer_field(test):
    test.client.post(reverse('reviewee_quick_create'), {**NEW, 'as': 'reviewer'})


def team_member(test):
    test.client.post(reverse('send_invitation'), {'email': NEW['email']})
    invitation = test.org.invitations.filter(email=NEW['email']).first()
    if invitation:
        guest = Client()
        guest.get(reverse('accept_invitation', args=[invitation.token]))
        guest.post(reverse('signup_from_invitation'), {
            'email': NEW['email'], 'password1': 'a-Long-pass-9876', 'password2': 'a-Long-pass-9876'})


def reviewee(test):
    test.client.post(reverse('reviewee_create'), NEW)


def reviewee_from_csv(test):
    import_org_chart(test.org, [{**NEW, 'department': '', 'manager': ''}])


def reviewee_from_api(test):
    return test.api.post('/api/v1/reviewees/', NEW)


def reviewees_from_api_in_bulk(test):
    return test.api.post('/api/v1/reviewees/bulk_create/', {'reviewees': [NEW]})


def reviewee_back_from_api(test):
    person = RevieweeFactory(organization=test.org, is_active=False)
    return test.api.patch(f'/api/v1/reviewees/{person.uuid}/', {'is_active': True})


def try_it_on_yourself(test):
    test.client.post(reverse('reviewee_make', args=[test.org.reviewees.get(email=test.admin.email).uuid]))


def cycle_from_list(test):
    test.client.post(reverse('quick_cycle_create', args=[test.reviewee.uuid]),
                     {'questionnaire_id': test.questionnaire.pk})


def cycle_from_person_page(test):
    test.client.post(reverse('reviewee_detail', args=[test.reviewee.uuid]),
                     {'action': 'start', 'questionnaire': test.questionnaire.pk})


def cycle_for_everyone(test):
    test.client.post(reverse('review_cycle_create'), {'bulk_source': 'empty', 'questionnaire': test.questionnaire.pk})


def cycle_from_api(test):
    return test.api.post('/api/v1/cycles/', {
        'reviewee': str(test.reviewee.uuid), 'questionnaire': str(test.questionnaire.uuid),
        'reviewer_emails': {'peer': ['peer@acme.example']}, 'send_invitations': False})


def three_cycles_for_one_person_from_api(test):
    return [cycle_from_api(test) for _ in range(3)][-1]


def cycle_from_import(test):
    with suppress(NoCycleCredits), transaction.atomic():
        import_review_cycles(
            test.org, [{'reviewee': test.reviewee.name, 'questionnaire': test.questionnaire.name}], {})


Counts = namedtuple('Counts', 'reviewers team_members reviewees cycles', defaults=(0, 0, 0, 0))
NOTHING = Counts()
ACTIONS = {
    reviewer_field: Counts(reviewers=1),
    team_member: Counts(reviewers=1, team_members=1),
    reviewee: Counts(reviewees=1),
    reviewee_from_csv: Counts(reviewees=1),
    reviewee_from_api: Counts(reviewees=1),
    reviewees_from_api_in_bulk: Counts(reviewees=1),
    reviewee_back_from_api: Counts(reviewees=1),
    try_it_on_yourself: Counts(reviewers=-1, reviewees=1),
    cycle_from_list: Counts(cycles=1),
    cycle_from_person_page: Counts(cycles=1),
    cycle_for_everyone: Counts(cycles=1),
    cycle_from_api: Counts(cycles=1),
    three_cycles_for_one_person_from_api: Counts(cycles=3),
    cycle_from_import: Counts(cycles=1),
}
CYCLES = {action for action, adds in ACTIONS.items() if adds.cycles}
SEATS = {action for action, adds in ACTIONS.items() if adds.reviewees}
API = {reviewee_from_api, reviewees_from_api_in_bulk, reviewee_back_from_api, cycle_from_api,
       three_cycles_for_one_person_from_api}
PAYS_WITH_CREDITS = {'credits', 'lapsed subscription and credits', 'no credits left'}
REFUSED = (
    {(situation, action) for situation in ('subscription, full', 'lapsed subscription') for action in SEATS}
    | {('no credits left', action) for action in CYCLES}
)


def look_around(test):
    for path in ['reviewees/', 'cycles/', f'cycles/{test.cycle.uuid}/', f'cycles/{test.cycle.uuid}/progress/',
                 f'cycles/{test.cycle.uuid}/questionnaire/', 'questionnaires/', 'groups/', 'reports/']:
        response = test.api.get(f'/api/v1/{path}')
        test.assertEqual(response.status_code, 200, path)
    return response


def read_report(test):
    return test.api.get(f'/api/v1/reports/{generate_report(test.cycle).uuid}/')


def send_reminders(test):
    return test.api.post(f'/api/v1/cycles/{test.cycle.uuid}/send_reminders/')


def submit_answers(test):
    return test.api.post(f'/api/v1/cycles/{test.cycle.uuid}/submit_responses/', {
        'token': str(test.reviewer.token), 'responses': [{'question_uuid': str(test.question.uuid), 'value': 4}]})


def complete_cycle(test):
    return test.api.post(f'/api/v1/cycles/{test.cycle.uuid}/complete/')


def open_cycle_again(test):
    complete_cycle(test)
    return test.api.patch(f'/api/v1/cycles/{test.cycle.uuid}/', {'status': 'active'})


def regenerate_report(test):
    return test.api.post(f'/api/v1/reports/{generate_report(test.cycle).uuid}/regenerate/')


def edit_reviewee(test):
    return test.api.patch(f'/api/v1/reviewees/{test.reviewee.uuid}/', {'department': 'Sales'})


def delete_cycle(test):
    return test.api.delete(f'/api/v1/cycles/{test.cycle.uuid}/')


def deactivate_reviewee(test):
    return test.api.delete(f'/api/v1/reviewees/{test.reviewee.uuid}/')


FREE_IN_API = {
    look_around: NOTHING,
    read_report: NOTHING,
    send_reminders: NOTHING,
    submit_answers: NOTHING,
    complete_cycle: NOTHING,
    open_cycle_again: NOTHING,
    regenerate_report: NOTHING,
    edit_reviewee: NOTHING,
    delete_cycle: Counts(cycles=-1),
    deactivate_reviewee: Counts(reviewees=-1),
}


class CostTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory()
        self.admin = UserFactory(email='admin@acme.example')
        UserProfileFactory(user=self.admin, organization=self.org, can_create_cycles_for_others=True)
        assign_organization_admin(self.admin)
        self.client.force_login(self.admin)
        token = APIToken.objects.create(organization=self.org, created_by=self.admin, name='Acme API')
        self.api = APIClient()
        self.api.default_format = 'json'
        self.api.credentials(HTTP_AUTHORIZATION=f'Bearer {token.raw_token}')
        self.questionnaire = QuestionnaireFactory(organization=self.org, is_default=True)
        self.reviewee = RevieweeFactory(organization=self.org)

    def counts(self):
        people = Reviewee.objects.filter(organization=self.org)
        return Counts(
            people.filter(is_reviewee=False).count(),
            UserProfile.objects.filter(organization=self.org).count(),
            Reviewee.objects.reviewees(self.org).count(),
            ReviewCycle.objects.filter(reviewee__organization=self.org).count(),
        )

    def test_what_every_action_adds_and_costs_in_every_situation(self):
        for situation, prepare in SITUATIONS.items():
            for action, adds in ACTIONS.items():
                with self.subTest(situation=situation, action=action.__name__), transaction.atomic():
                    cache.clear()
                    prepare(self.org)
                    before, credits = self.counts(), purchased_credits(self.org) or 0

                    response = action(self)

                    refused = (situation, action) in REFUSED
                    if action in API:
                        self.assertEqual(response.status_code // 100, 4 if refused else 2, response.content)
                    added = Counts(*(now - was for now, was in zip(self.counts(), before)))
                    self.assertEqual(added, NOTHING if refused else adds)
                    costs = action in CYCLES and situation in PAYS_WITH_CREDITS and not refused
                    self.assertEqual(credits - (purchased_credits(self.org) or 0), adds.cycles if costs else 0)
                    transaction.set_rollback(True)

    def test_a_running_review_costs_nothing_more_in_the_api_in_any_situation(self):
        self.question = QuestionFactory(section__questionnaire=self.questionnaire, question_type='rating')
        self.cycle = ReviewCycleFactory(reviewee=self.reviewee, questionnaire=self.questionnaire, status='active')
        self.reviewer = ReviewerTokenFactory(cycle=self.cycle, category='peer')
        for situation, prepare in SITUATIONS.items():
            for action, adds in FREE_IN_API.items():
                with self.subTest(situation=situation, action=action.__name__), transaction.atomic():
                    cache.clear()
                    prepare(self.org)
                    before, credits = self.counts(), purchased_credits(self.org)

                    response = action(self)

                    self.assertEqual(response.status_code // 100, 2, response.content)
                    self.assertEqual(Counts(*(now - was for now, was in zip(self.counts(), before))), adds)
                    self.assertEqual(purchased_credits(self.org), credits)
                    transaction.set_rollback(True)

    def test_the_api_says_why_it_refuses(self):
        plan_for(self.org, 1)
        self.assertIn('plan limit of 1 reviewees', str(reviewee_from_api(self).data))
        self.org.subscription.delete()
        grant(self.org, 0)
        self.assertIn('Buy more on the Billing page', str(cycle_from_api(self).data))

    def test_credits_that_run_out_stop_the_next_cycle_of_the_api_only(self):
        grant(self.org, 2)

        responses = [cycle_from_api(self).status_code for _ in range(3)]

        self.assertEqual(responses, [201, 201, 400])
        self.assertEqual(self.counts().cycles, 2)
        self.assertEqual(purchased_credits(self.org), 0)

    def test_a_deactivated_reviewee_makes_room_in_a_full_plan(self):
        plan_for(self.org, 1)
        self.assertEqual(reviewee_from_api(self).status_code, 400)

        deactivate_reviewee(self)

        self.assertEqual(reviewee_from_api(self).status_code, 201)

    def test_no_code_creates_cycles_past_the_credit_check(self):
        found = [
            str(path) for folder in Path(settings.BASE_DIR).iterdir()
            if folder.is_dir() and not folder.name.startswith('.')
            for path in folder.rglob('*.py')
            if 'migrations' not in path.parts and not path.name.startswith('test')
            and re.search(r'\b(ReviewCycle\.objects|review_cycles)\.bulk_create\(', path.read_text())
        ]
        self.assertEqual(found, [], 'bulk_create() skips ReviewCycle.save(), which spends the credit.')
