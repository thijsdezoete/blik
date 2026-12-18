from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, SimpleTestCase
from django.http import HttpResponse

from blik.campaign_views import campaign_launch_view


class CampaignLaunchViewTests(SimpleTestCase):

    def setUp(self):
        self.factory = RequestFactory()
        self.organization = object()
        self.campaign = type("CampaignStub", (), {
            "pk": 1,
            "id": 1,
            "organization": self.organization,
            "is_archived": False,
        })()

    def test_preview_does_not_queue_invitations(self):
        request = self.factory.get("/dashboard/campaigns/1/launch/")
        request.user = type("UserStub", (), {
            "is_authenticated": True,
        })()

        with (
            patch(
                "blik.campaign_views.campaign_admin",
                return_value=self.organization,
            ),
            patch(
                "blik.campaign_views.get_object_or_404",
                return_value=self.campaign,
            ),
            patch(
                "blik.campaign_views.campaign_readiness",
                return_value=[],
            ),
            patch(
                "blik.campaign_views.launch_campaign",
            ) as launch,
            patch(
                "blik.campaign_views.render",
                return_value=HttpResponse("Preview"),
            ),
        ):
            response = campaign_launch_view(request, 1)

        self.assertEqual(response.status_code, 200)
        launch.assert_not_called()

    def test_unauthorized_user_cannot_launch(self):
        request = self.factory.post("/dashboard/campaigns/1/launch/")
        request.user = type("UserStub", (), {
            "is_authenticated": True,
        })()

        with (
            patch(
                "blik.campaign_views.campaign_admin",
                side_effect=PermissionDenied,
            ),
            patch(
                "blik.campaign_views.launch_campaign",
            ) as launch,
        ):
            with self.assertRaises(PermissionDenied):
                campaign_launch_view(request, 1)

        launch.assert_not_called()
