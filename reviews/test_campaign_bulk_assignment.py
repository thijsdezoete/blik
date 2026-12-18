from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.test import SimpleTestCase
from django.template.loader import get_template

from accounts.models import Reviewee
from reviews.models import ReviewCycle
from reviews.test_campaign_dashboard import CampaignDashboardTests
from blik.campaign_views import campaign_assign_cycle


class CampaignBulkAssignmentTests(CampaignDashboardTests):

    def setUp(self):
        super().setUp()

        self.second_reviewee = Reviewee.objects.create(
            organization=self.org1,
            name="Manager Two",
            email="manager-two@example.com",
        )

        self.second_cycle = ReviewCycle.objects.create(
            reviewee=self.second_reviewee,
            questionnaire=self.questionnaire,
        )

    def assign(self, ids):
        request = self.request(
            "POST",
            "/dashboard/campaigns/assign/",
            {"cycle_ids": [str(pk) for pk in ids]},
        )

        with patch(
            "blik.campaign_views.campaign_admin",
            return_value=self.org1,
        ):
            return campaign_assign_cycle(
                request,
                self.campaign.id,
            )

    def test_assign_multiple_cycles(self):
        response = self.assign([
            self.cycle.id,
            self.second_cycle.id,
        ])

        self.assertEqual(response.status_code, 302)

        self.cycle.refresh_from_db()
        self.second_cycle.refresh_from_db()

        self.assertEqual(
            self.cycle.campaign_id,
            self.campaign.id,
        )
        self.assertEqual(
            self.second_cycle.campaign_id,
            self.campaign.id,
        )

    def test_invalid_selection_is_atomic(self):
        with self.assertRaises(PermissionDenied):
            self.assign([
                self.cycle.id,
                self.other_cycle.id,
            ])

        self.cycle.refresh_from_db()
        self.other_cycle.refresh_from_db()

        self.assertIsNone(self.cycle.campaign_id)
        self.assertIsNone(self.other_cycle.campaign_id)

    def test_duplicate_selection_assigns_once(self):
        response = self.assign([
            self.cycle.id,
            self.cycle.id,
        ])

        self.assertEqual(response.status_code, 302)

        self.cycle.refresh_from_db()

        self.assertEqual(
            self.cycle.campaign_id,
            self.campaign.id,
        )

    def test_archived_campaign_rejects_bulk_assignment(self):
        self.campaign.is_archived = True
        self.campaign.save(update_fields=["is_archived"])

        with self.assertRaises(PermissionDenied):
            self.assign([
                self.cycle.id,
                self.second_cycle.id,
            ])

        self.cycle.refresh_from_db()
        self.second_cycle.refresh_from_db()

        self.assertIsNone(self.cycle.campaign_id)
        self.assertIsNone(self.second_cycle.campaign_id)

    def test_empty_selection_rejected(self):
        with self.assertRaises(PermissionDenied):
            self.assign([])

    def test_invalid_id_rejected(self):
        request = self.request(
            "POST",
            "/dashboard/campaigns/assign/",
            {"cycle_ids": ["invalid"]},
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


class CampaignMultiSelectTemplateTests(SimpleTestCase):

    def test_template_contains_multiselect_controls(self):
        template = get_template(
            "admin_dashboard/campaign_detail.html"
        )

        source = template.template.source

        for expected in [
            'name="cycle_ids"',
            'campaign-select-all',
            'campaign-clear-selection',
            'campaign-selected-count',
            'campaign-cycle-search',
            'data-campaign-cycle-checkbox',
        ]:
            with self.subTest(control=expected):
                self.assertIn(expected, source)
