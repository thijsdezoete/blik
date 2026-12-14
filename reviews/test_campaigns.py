from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase

from core.models import Organization
from accounts.models import Reviewee
from questionnaires.models import Questionnaire
from reviews.models import Campaign, ReviewCycle


class CampaignModelTests(TestCase):

    def setUp(self):
        self.org1 = Organization.objects.create(
            name="Organisation One",
            email="org1@example.com",
        )

        self.org2 = Organization.objects.create(
            name="Organisation Two",
            email="org2@example.com",
        )

        self.reviewee1 = Reviewee.objects.create(
            organization=self.org1,
            name="Manager One",
            email="manager1@example.com",
        )

        self.reviewee2 = Reviewee.objects.create(
            organization=self.org1,
            name="Manager Two",
            email="manager2@example.com",
        )

        self.reviewee_other = Reviewee.objects.create(
            organization=self.org2,
            name="Other Manager",
            email="other@example.com",
        )

        self.questionnaire = Questionnaire.objects.create(
            organization=self.org1,
            name="Campaign Test Questionnaire",
            source_language="en",
        )

        self.campaign = Campaign.objects.create(
            organization=self.org1,
            name="Manager Development 360",
        )

        self.other_campaign = Campaign.objects.create(
            organization=self.org2,
            name="Other Organisation Campaign",
        )

        # Prevent test cycles from consuming review credits.
        self.credit_patch = patch(
            "subscriptions.utils.consume_cycle_credits"
        )
        self.mock_credits = self.credit_patch.start()
        self.addCleanup(self.credit_patch.stop)

        # Keep the test focused on campaign relationships.
        self.groups_patch = patch(
            "reviews.models.groups_for",
            return_value=[],
        )
        self.groups_patch.start()
        self.addCleanup(self.groups_patch.stop)

    def create_cycle(self, reviewee, campaign=None):
        return ReviewCycle.objects.create(
            reviewee=reviewee,
            questionnaire=self.questionnaire,
            campaign=campaign,
        )

    def test_campaign_belongs_to_organisation(self):
        self.assertEqual(
            self.campaign.organization,
            self.org1,
        )

    def test_multiple_cycles_share_campaign(self):
        first = self.create_cycle(
            self.reviewee1,
            self.campaign,
        )

        second = self.create_cycle(
            self.reviewee2,
            self.campaign,
        )

        self.assertEqual(
            self.campaign.review_cycles.count(),
            2,
        )

        self.assertEqual(first.campaign, self.campaign)
        self.assertEqual(second.campaign, self.campaign)

    def test_campaign_is_optional(self):
        cycle = self.create_cycle(self.reviewee1)

        self.assertIsNone(cycle.campaign)

    def test_deleting_campaign_preserves_cycles(self):
        cycle = self.create_cycle(
            self.reviewee1,
            self.campaign,
        )

        cycle_id = cycle.id

        self.campaign.delete()

        cycle.refresh_from_db()

        self.assertEqual(cycle.id, cycle_id)
        self.assertIsNone(cycle.campaign)

    def test_cross_organisation_assignment_rejected(self):
        cycle = self.create_cycle(self.reviewee1)

        cycle.campaign = self.other_campaign

        with self.assertRaises(ValidationError):
            cycle.save()

        cycle.refresh_from_db()

        self.assertIsNone(cycle.campaign)

    def test_invalid_creation_does_not_consume_credits(self):
        self.mock_credits.reset_mock()

        with self.assertRaises(ValidationError):
            self.create_cycle(
                self.reviewee1,
                self.other_campaign,
            )

        self.mock_credits.assert_not_called()

        self.assertFalse(
            ReviewCycle.objects.filter(
                reviewee=self.reviewee1,
                campaign=self.other_campaign,
            ).exists()
        )
