from unittest.mock import patch

from django.contrib.auth.models import User
from django.contrib.messages.storage.fallback import FallbackStorage
from django.core.exceptions import ValidationError
from django.http import Http404
from django.test import RequestFactory, TestCase, override_settings
from django.contrib.sessions.middleware import SessionMiddleware

from accounts.models import Reviewee
from core.models import Organization
from questionnaires.models import Questionnaire
from reviews.models import Campaign, ReviewCycle
from reviews.campaign_participants import (
    normalize_participant,
    participants_from_csv,
    participants_from_existing,
    preview_participants,
    save_participant_selection,
    load_participant_selection,
)
from blik.campaign_views import campaign_review_participants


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
class CampaignParticipantTests(TestCase):

    def setUp(self):
        self.factory = RequestFactory()
        self.org = Organization.objects.create(
            name="Campaign Participant Test",
            email="campaign-participants@example.com",
        )
        self.other_org = Organization.objects.create(
            name="Other Organisation",
            email="other-participants@example.com",
        )
        self.user = User.objects.create_user(
            username="campaign_participant_admin",
            password="test-password",
        )
        self.campaign = Campaign.objects.create(
            organization=self.org,
            name="Manager 360 Campaign",
        )
        self.questionnaire = Questionnaire.objects.create(
            organization=self.org,
            name="Manager Questionnaire",
            source_language="en",
        )
        self.employee = Reviewee.objects.create(
            organization=self.org,
            name="Existing Manager",
            email="existing@example.com",
        )
        self.other_employee = Reviewee.objects.create(
            organization=self.other_org,
            name="Other Manager",
            email="other@example.com",
        )

        self.credit_patch = patch(
            "subscriptions.utils.consume_cycle_credits"
        )
        self.mock_credits = self.credit_patch.start()
        self.addCleanup(self.credit_patch.stop)

        self.groups_patch = patch(
            "reviews.models.groups_for",
            return_value=[],
        )
        self.groups_patch.start()
        self.addCleanup(self.groups_patch.stop)

    def request(self, method="GET", data=None):
        path = "/dashboard/campaigns/1/participants/review/"
        if method == "POST":
            request = self.factory.post(path, data or {})
        else:
            request = self.factory.get(path, data or {})

        request.user = self.user
        request.organization = self.org
        middleware = SessionMiddleware(lambda req: None)
        middleware.process_request(request)
        request.session.save()
        request._messages = FallbackStorage(request)
        return request

    def test_existing_employee_selection(self):
        result = participants_from_existing(
            self.org, [self.employee.pk]
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["email"], "existing@example.com")

    def test_cross_organisation_employee_rejected(self):
        with self.assertRaises(ValidationError):
            participants_from_existing(
                self.org, [self.other_employee.pk]
            )

    def test_csv_uses_existing_org_chart_format(self):
        raw = (
            b"First Name,Last Name,Email,Department,Manager\n"
            b"Jane,Smith,jane@example.com,Finance,\n"
        )
        result = participants_from_csv(raw)
        self.assertEqual(result[0]["name"], "Jane Smith")
        self.assertEqual(result[0]["department"], "Finance")

    def test_duplicate_emails_detected(self):
        participants = [
            normalize_participant("Jane Smith", "JANE@example.com"),
            normalize_participant("Jane Smith", "jane@example.com"),
        ]
        result = preview_participants(
            self.org, self.questionnaire, participants
        )
        self.assertEqual(
            [row["status"] for row in result],
            ["ready", "duplicate"],
        )

    def test_active_cycle_detected(self):
        ReviewCycle.objects.create(
            reviewee=self.employee,
            questionnaire=self.questionnaire,
        )
        result = preview_participants(
            self.org,
            self.questionnaire,
            [normalize_participant(
                "Existing Manager", "existing@example.com"
            )],
        )
        self.assertEqual(result[0]["status"], "already_active")

    def test_selection_is_campaign_specific(self):
        request = self.request()
        participants = [
            normalize_participant("Jane Smith", "jane@example.com")
        ]
        save_participant_selection(
            request, self.campaign, participants
        )
        self.assertEqual(
            load_participant_selection(request, self.campaign),
            participants,
        )
        other = Campaign.objects.create(
            organization=self.org, name="Other Campaign"
        )
        self.assertEqual(
            load_participant_selection(request, other), []
        )

    def test_confirmation_creates_cycles_without_emails(self):
        request = self.request(
            "POST", {"questionnaire": str(self.questionnaire.pk)}
        )
        save_participant_selection(
            request,
            self.campaign,
            [
                normalize_participant(
                    "Existing Manager", "existing@example.com"
                ),
                normalize_participant(
                    "Jane Smith", "jane@example.com"
                ),
            ],
        )

        with (
            patch(
                "blik.campaign_views.campaign_admin",
                return_value=self.org,
            ),
            patch(
                "blik.campaign_views.cycle_credits",
                return_value=None,
            ),
            patch(
                "blik.campaign_views.employee_headroom",
                return_value=None,
            ),
            patch(
                "reviews.outbox.queue_reviewee_notifications"
            ) as notifications,
            patch(
                "reviews.outbox.queue_invitations"
            ) as invitations,
        ):
            response = campaign_review_participants(
                request, self.campaign.pk
            )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            ReviewCycle.objects.filter(
                campaign=self.campaign
            ).count(),
            2,
        )
        self.assertEqual(
            Reviewee.objects.filter(
                organization=self.org,
                email__iexact="existing@example.com",
            ).count(),
            1,
        )
        self.assertFalse(
            ReviewCycle.objects.filter(
                campaign=self.campaign,
                send_links_email=True,
            ).exists()
        )
        notifications.assert_not_called()
        invitations.assert_not_called()
        self.assertEqual(
            load_participant_selection(request, self.campaign),
            [],
        )

    def test_confirmation_rejects_archived_campaign(self):
        self.campaign.is_archived = True
        self.campaign.save(update_fields=["is_archived"])
        request = self.request()
        save_participant_selection(
            request,
            self.campaign,
            [normalize_participant("Jane", "jane@example.com")],
        )
        with patch(
            "blik.campaign_views.campaign_admin",
            return_value=self.org,
        ):
            with self.assertRaises(Http404):
                campaign_review_participants(
                    request, self.campaign.pk
                )

    def test_partial_creation_rolls_back_everything(self):
        """Failure on the second cycle must undo the entire batch."""
        request = self.request(
            "POST",
            {"questionnaire": str(self.questionnaire.pk)},
        )

        participants = [
            normalize_participant(
                "New Manager One",
                "rollback-one@example.com",
            ),
            normalize_participant(
                "New Manager Two",
                "rollback-two@example.com",
            ),
        ]

        save_participant_selection(
            request,
            self.campaign,
            participants,
        )

        original_save = ReviewCycle.save
        calls = {"count": 0}

        def fail_on_second_cycle(cycle, *args, **kwargs):
            calls["count"] += 1

            if calls["count"] == 2:
                raise RuntimeError(
                    "Simulated failure creating second cycle"
                )

            return original_save(cycle, *args, **kwargs)

        with (
            patch(
                "blik.campaign_views.campaign_admin",
                return_value=self.org,
            ),
            patch(
                "blik.campaign_views.cycle_credits",
                return_value=None,
            ),
            patch(
                "blik.campaign_views.employee_headroom",
                return_value=None,
            ),
            patch.object(
                ReviewCycle,
                "save",
                fail_on_second_cycle,
            ),
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "Simulated failure creating second cycle",
            ):
                campaign_review_participants(
                    request,
                    self.campaign.pk,
                )

        self.assertEqual(calls["count"], 2)

        # Neither cycle should remain after rollback.
        self.assertFalse(
            ReviewCycle.objects.filter(
                campaign=self.campaign,
            ).exists()
        )

        # Neither newly created employee should remain.
        self.assertFalse(
            Reviewee.objects.filter(
                organization=self.org,
                email__in=[
                    "rollback-one@example.com",
                    "rollback-two@example.com",
                ],
            ).exists()
        )

        # The pending selection must remain available for retry.
        self.assertEqual(
            load_participant_selection(
                request,
                self.campaign,
            ),
            participants,
        )
