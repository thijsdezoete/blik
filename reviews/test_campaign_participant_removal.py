from unittest.mock import patch

from django.contrib.sessions.middleware import SessionMiddleware
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import RequestFactory, TestCase
from django.template.loader import get_template
from django.urls import reverse

from core.models import Organization
from reviews.models import Campaign
from reviews.campaign_participants import (
    load_participant_selection,
    save_participant_selection,
)
from blik.campaign_views import campaign_remove_participant


class CampaignParticipantRemovalTests(TestCase):

    def setUp(self):
        self.factory = RequestFactory()

        self.org = Organization.objects.create(
            name="Removal Test Organisation",
            email="removal@example.com",
        )

        self.other_org = Organization.objects.create(
            name="Other Removal Organisation",
            email="other-removal@example.com",
        )

        self.campaign = Campaign.objects.create(
            organization=self.org,
            name="Removal Test Campaign",
        )

        self.other_campaign = Campaign.objects.create(
            organization=self.other_org,
            name="Foreign Campaign",
        )

        self.participants = [
            {
                "name": "Manager One",
                "email": "one@example.com",
                "department": "",
            },
            {
                "name": "Manager Two",
                "email": "two@example.com",
                "department": "",
            },
            {
                "name": "Manager Three",
                "email": "three@example.com",
                "department": "",
            },
        ]

    def request(self, data):
        request = self.factory.post(
            reverse(
                "campaign_remove_participant",
                args=[self.campaign.pk],
            ),
            data,
        )

        request.user = type("UserStub", (), {
            "is_authenticated": True,
        })()

        middleware = SessionMiddleware(lambda req: None)
        middleware.process_request(request)
        request.session.save()

        save_participant_selection(
            request,
            self.campaign,
            self.participants,
        )

        return request

    def remove(self, request, campaign=None):
        with patch(
            "blik.campaign_views.campaign_admin",
            return_value=self.org,
        ):
            return campaign_remove_participant(
                request,
                (campaign or self.campaign).pk,
            )

    def test_remove_one_preserves_others(self):
        request = self.request({
            "action": "remove",
            "index": "1",
        })

        response = self.remove(request)

        self.assertEqual(response.status_code, 302)

        remaining = load_participant_selection(
            request,
            self.campaign,
        )

        self.assertEqual(
            [p["email"] for p in remaining],
            ["one@example.com", "three@example.com"],
        )

    def test_clear_all(self):
        request = self.request({"action": "clear"})

        self.remove(request)

        self.assertEqual(
            load_participant_selection(request, self.campaign),
            [],
        )

    def test_invalid_index_rejected(self):
        request = self.request({
            "action": "remove",
            "index": "99",
        })

        with self.assertRaises(Http404):
            self.remove(request)

        self.assertEqual(
            len(load_participant_selection(request, self.campaign)),
            3,
        )

    def test_foreign_campaign_rejected(self):
        request = self.request({
            "action": "clear",
        })

        with self.assertRaises(Http404):
            self.remove(request, self.other_campaign)

    def test_review_redirect_preserves_questionnaire(self):
        request = self.request({
            "action": "remove",
            "index": "0",
            "return_to": "review",
            "questionnaire": "16",
        })

        response = self.remove(request)

        self.assertEqual(response.status_code, 302)
        self.assertIn(
            "questionnaire=16",
            response["Location"],
        )

    def test_templates_compile(self):
        get_template(
            "admin_dashboard/campaign_participants.html"
        )
        get_template(
            "admin_dashboard/campaign_participants_review.html"
        )
