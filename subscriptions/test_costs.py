import re
from collections import namedtuple
from contextlib import suppress
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.test import Client, TestCase
from django.urls import reverse

from accounts.factories import RevieweeFactory, UserProfileFactory
from accounts.import_service import import_review_cycles
from accounts.models import Reviewee, UserProfile
from accounts.org_import import import_org_chart
from accounts.permissions import assign_organization_admin
from core.factories import OrganizationFactory, UserFactory
from questionnaires.factories import QuestionnaireFactory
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
    test.client.post('/api/v1/reviewees/', NEW, content_type='application/json')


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
    test.client.post('/api/v1/cycles/', {
        'reviewee': str(test.reviewee.uuid), 'questionnaire': str(test.questionnaire.uuid),
        'send_invitations': False}, content_type='application/json')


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
    try_it_on_yourself: Counts(reviewers=-1, reviewees=1),
    cycle_from_list: Counts(cycles=1),
    cycle_from_person_page: Counts(cycles=1),
    cycle_for_everyone: Counts(cycles=1),
    cycle_from_api: Counts(cycles=1),
    cycle_from_import: Counts(cycles=1),
}
CYCLES = {action for action, adds in ACTIONS.items() if adds.cycles}
SEATS = {action for action, adds in ACTIONS.items() if adds.reviewees}
PAYS_WITH_CREDITS = {'credits', 'lapsed subscription and credits', 'no credits left'}
REFUSED = (
    {(situation, action) for situation in ('subscription, full', 'lapsed subscription') for action in SEATS}
    | {('no credits left', action) for action in CYCLES}
)


class CostTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory()
        self.admin = UserFactory(email='admin@acme.example')
        UserProfileFactory(user=self.admin, organization=self.org, can_create_cycles_for_others=True)
        assign_organization_admin(self.admin)
        self.client.force_login(self.admin)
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

                    action(self)

                    refused = (situation, action) in REFUSED
                    added = Counts(*(now - was for now, was in zip(self.counts(), before)))
                    self.assertEqual(added, NOTHING if refused else adds)
                    costs = action in CYCLES and situation in PAYS_WITH_CREDITS and not refused
                    self.assertEqual(credits - (purchased_credits(self.org) or 0), int(costs))
                    transaction.set_rollback(True)

    def test_no_code_creates_cycles_past_the_credit_check(self):
        found = [
            str(path) for path in Path(settings.BASE_DIR).glob('*/**/*.py')
            if 'migrations' not in path.parts and not path.name.startswith('test')
            and re.search(r'\b(ReviewCycle\.objects|review_cycles)\.bulk_create\(', path.read_text())
        ]
        self.assertEqual(found, [], 'bulk_create() skips ReviewCycle.save(), which spends the credit.')
