from unittest.mock import patch

from django.contrib.auth.models import User
from django.contrib.messages.storage.fallback import FallbackStorage
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from accounts.models import Reviewee
from core.models import Organization
from questionnaires.models import Questionnaire
from reviews.models import Campaign, ReviewCycle
from blik.campaign_views import (
    campaign_detail,
    campaign_assign_cycle,
    campaign_remove_cycle,
)


@override_settings(
    STORAGES={
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
        },
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        },
    }
)
class CampaignDashboardTests(TestCase):

    def setUp(self):
        self.factory = RequestFactory()

        self.user = User.objects.create_user(
            username="campaign_dashboard_admin",
            password="test-password",
        )

        self.org1 = Organization.objects.create(
            name="Campaign Dashboard Org",
            email="dashboard-org@example.com",
        )

        self.org2 = Organization.objects.create(
            name="Other Campaign Org",
            email="other-dashboard@example.com",
        )

        self.campaign = Campaign.objects.create(
            organization=self.org1,
            name="Manager 360 Campaign",
        )

        self.other_campaign = Campaign.objects.create(
            organization=self.org2,
            name="Other Campaign",
        )

        self.reviewee = Reviewee.objects.create(
            organization=self.org1,
            name="Manager One",
            email="manager-one@example.com",
        )

        self.other_reviewee = Reviewee.objects.create(
            organization=self.org2,
            name="Other Manager",
            email="other-manager@example.com",
        )

        self.questionnaire = Questionnaire.objects.create(
            organization=self.org1,
            name="Campaign Questionnaire",
            source_language="en",
        )

        self.credit_patch = patch(
            "subscriptions.utils.consume_cycle_credits"
        )
        self.credit_patch.start()
        self.addCleanup(self.credit_patch.stop)

        self.groups_patch = patch(
            "reviews.models.groups_for",
            return_value=[],
        )
        self.groups_patch.start()
        self.addCleanup(self.groups_patch.stop)

        self.cycle = ReviewCycle.objects.create(
            reviewee=self.reviewee,
            questionnaire=self.questionnaire,
        )

        self.other_cycle = ReviewCycle.objects.create(
            reviewee=self.other_reviewee,
            questionnaire=self.questionnaire,
        )

    def request(self, method, path, data=None):
        if method == "POST":
            request = self.factory.post(path, data or {})
        else:
            request = self.factory.get(path)

        request.user = self.user
        request.organization = self.org1
        request.session = {}
        request._messages = FallbackStorage(request)

        return request

    def test_dashboard_renders(self):
        self.cycle.campaign = self.campaign
        self.cycle.save(update_fields=["campaign"])

        request = self.request(
            "GET",
            reverse(
                "campaign_detail",
                args=[self.campaign.id],
            ),
        )

        with patch(
            "blik.campaign_views.campaign_admin",
            return_value=self.org1,
        ):
            response = campaign_detail(
                request,
                self.campaign.id,
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            b"Manager 360 Campaign",
            response.content,
        )
        self.assertIn(
            b"Manager One",
            response.content,
        )

    def test_assign_existing_cycle(self):
        request = self.request(
            "POST",
            "/dashboard/campaigns/assign/",
            {"cycle_id": str(self.cycle.id)},
        )

        with patch(
            "blik.campaign_views.campaign_admin",
            return_value=self.org1,
        ):
            response = campaign_assign_cycle(
                request,
                self.campaign.id,
            )

        self.assertEqual(response.status_code, 302)

        self.cycle.refresh_from_db()

        self.assertEqual(
            self.cycle.campaign_id,
            self.campaign.id,
        )

    def test_remove_cycle_preserves_record(self):
        self.cycle.campaign = self.campaign
        self.cycle.save(update_fields=["campaign"])

        cycle_id = self.cycle.id

        request = self.request(
            "POST",
            "/dashboard/campaigns/remove/",
        )

        with patch(
            "blik.campaign_views.campaign_admin",
            return_value=self.org1,
        ):
            response = campaign_remove_cycle(
                request,
                self.campaign.id,
                cycle_id,
            )

        self.assertEqual(response.status_code, 302)

        self.cycle.refresh_from_db()

        self.assertEqual(self.cycle.id, cycle_id)
        self.assertIsNone(self.cycle.campaign_id)

    def test_archived_campaign_rejects_assignment(self):
        self.campaign.is_archived = True
        self.campaign.save(update_fields=["is_archived"])

        request = self.request(
            "POST",
            "/dashboard/campaigns/assign/",
            {"cycle_id": str(self.cycle.id)},
        )

        with patch(
            "blik.campaign_views.campaign_admin",
            return_value=self.org1,
        ):
            with self.assertRaises(PermissionDenied):
                campaign_assign_cycle(
                    request,
                    self.campaign.id,
                )

        self.cycle.refresh_from_db()
        self.assertIsNone(self.cycle.campaign_id)

    def test_cross_organisation_cycle_rejected(self):
        request = self.request(
            "POST",
            "/dashboard/campaigns/assign/",
            {"cycle_id": str(self.other_cycle.id)},
        )

        with patch(
            "blik.campaign_views.campaign_admin",
            return_value=self.org1,
        ):
            with self.assertRaises(Http404):
                campaign_assign_cycle(
                    request,
                    self.campaign.id,
                )

        self.other_cycle.refresh_from_db()
        self.assertIsNone(self.other_cycle.campaign_id)

    def test_other_organisation_campaign_hidden(self):
        request = self.request(
            "GET",
            "/dashboard/campaigns/other/",
        )

        with patch(
            "blik.campaign_views.campaign_admin",
            return_value=self.org1,
        ):
            with self.assertRaises(Http404):
                campaign_detail(
                    request,
                    self.other_campaign.id,
                )

    def test_get_cannot_assign_cycle(self):
        request = self.request(
            "GET",
            "/dashboard/campaigns/assign/",
        )

        with patch(
            "blik.campaign_views.campaign_admin",
            return_value=self.org1,
        ):
            response = campaign_assign_cycle(
                request,
                self.campaign.id,
            )

        self.assertEqual(response.status_code, 405)
        self.cycle.refresh_from_db()
        self.assertIsNone(self.cycle.campaign_id)
