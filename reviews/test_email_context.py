"""Tests for the fact the reviewer reminder states: the response count."""
from itertools import count

from django.test import TestCase
from django.utils import timezone

from accounts.factories import RevieweeFactory
from core.factories import OrganizationFactory
from questionnaires.factories import (
    QuestionnaireFactory, QuestionSectionFactory, RatingQuestionFactory, TextQuestionFactory,
)
from reviews.factories import ReviewCycleFactory, ReviewerTokenFactory
from reviews.services import responded_count


class RespondedCountTests(TestCase):
    def setUp(self):
        organization = OrganizationFactory(min_responses_for_anonymity=3)
        self.cycle = ReviewCycleFactory(reviewee=RevieweeFactory(organization=organization))
        self.emails = count()
        self.token = self.reviewer(completed=False)

    def reviewer(self, completed=True, category='peer'):
        return ReviewerTokenFactory(
            cycle=self.cycle, category=category,
            reviewer_email=f'reviewer{next(self.emails)}@acme.example',
            invitation_sent_at=timezone.now(),
            completed_at=timezone.now() if completed else None,
        )

    def test_none_below_the_anonymity_threshold(self):
        self.reviewer()
        self.reviewer()
        self.reviewer(completed=False)

        self.assertIsNone(responded_count(self.token))

    def test_the_count_at_the_threshold(self):
        for _ in range(3):
            self.reviewer()
        self.reviewer(completed=False)

        self.assertEqual(responded_count(self.token), 3)

    def test_none_when_every_other_reviewer_responded(self):
        for _ in range(4):
            self.reviewer()

        self.assertIsNone(responded_count(self.token))

    def test_the_self_assessment_does_not_count(self):
        self.reviewer()
        self.reviewer()
        self.reviewer(category='self')
        self.reviewer(completed=False)

        self.assertIsNone(responded_count(self.token))

    def test_unused_invite_link_tokens_are_not_other_reviewers(self):
        for _ in range(3):
            self.reviewer()
        ReviewerTokenFactory(cycle=self.cycle, category='peer')

        self.assertIsNone(responded_count(self.token))
