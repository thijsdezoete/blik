from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase

from reviews.models import ReviewCycle, ReviewerToken
from reviews.campaign_launch import campaign_readiness, launch_campaign
from reviews.test_campaign_dashboard import CampaignDashboardTests


SELF = SimpleNamespace(code="self", is_self=True)
MANAGER = SimpleNamespace(code="manager", is_self=False)


class CampaignLaunchTests(TestCase):

    def setUp(self):
        CampaignDashboardTests.setUp(self)
        self.cycle.campaign = self.campaign
        self.cycle.save(update_fields=["campaign"])

    def groups(self, *groups):
        return patch(
            "reviews.campaign_launch.collected",
            return_value=groups,
        )

    def token(self, category, email=None, **kwargs):
        with patch(
            "subscriptions.utils.is_free_tier",
            return_value=False,
        ):
            return ReviewerToken.objects.create(
                cycle=self.cycle,
                category=category,
                reviewer_email=email,
                **kwargs,
            )

    def test_preview_does_not_create_tokens(self):
        with self.groups(SELF, MANAGER):
            before = ReviewerToken.objects.count()
            result = campaign_readiness(self.campaign)

        self.assertEqual(ReviewerToken.objects.count(), before)
        self.assertEqual(result[0]["status"], "incomplete")

    def test_ready_cycle_queues_reviewer_and_self(self):
        self.token("manager", "reviewer@example.com")

        with self.groups(SELF, MANAGER):
            result = launch_campaign(self.campaign)

        self.assertEqual(result["reviewer_invitations"], 1)
        self.assertEqual(result["self_assessments"], 1)

        self.assertEqual(
            ReviewerToken.objects.filter(
                cycle=self.cycle,
                invitation_queued_at__isnull=False,
            ).count(),
            2,
        )

    def test_missing_manager_prevents_launch(self):
        with self.groups(SELF, MANAGER):
            preview = campaign_readiness(self.campaign)
            result = launch_campaign(self.campaign)

        self.assertEqual(preview[0]["status"], "incomplete")
        self.assertEqual(result["total"], 0)
        self.assertFalse(
            ReviewerToken.objects.filter(cycle=self.cycle).exists()
        )

    def test_self_only_cycle_can_launch(self):
        with self.groups(SELF):
            preview = campaign_readiness(self.campaign)
            result = launch_campaign(self.campaign)

        self.assertEqual(preview[0]["status"], "ready")
        self.assertEqual(result["self_assessments"], 1)
        self.assertEqual(result["reviewer_invitations"], 0)

    def test_already_queued_not_duplicated(self):
        self.token("manager", "reviewer@example.com")

        with self.groups(SELF, MANAGER):
            first = launch_campaign(self.campaign)
            second = launch_campaign(self.campaign)

        self.assertEqual(first["total"], 2)
        self.assertEqual(second["total"], 0)

    def test_completed_cycle_is_excluded(self):
        self.cycle.status = "completed"
        self.cycle.save(update_fields=["status"])
        self.token("manager", "reviewer@example.com")

        with self.groups(SELF, MANAGER):
            preview = campaign_readiness(self.campaign)
            result = launch_campaign(self.campaign)

        self.assertEqual(preview[0]["status"], "completed")
        self.assertEqual(result["total"], 0)
