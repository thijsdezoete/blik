from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, TestCase
from django.urls import reverse, resolve

from core.models import Organization
from reviews.models import Campaign
from blik.campaign_views import CampaignForm, campaign_admin


class CampaignUITests(TestCase):

    def setUp(self):
        self.factory = RequestFactory()

        self.org1 = Organization.objects.create(
            name="Campaign UI Organisation",
            email="campaign-ui@example.com",
        )

        self.org2 = Organization.objects.create(
            name="Other Organisation",
            email="other-campaign@example.com",
        )

        self.user = User.objects.create_user(
            username="campaign_admin_test",
            password="test-password",
        )

    def request(self, org):
        request = self.factory.get("/dashboard/campaigns/")
        request.user = self.user
        request.organization = org
        return request

    def test_admin_can_access_own_organisation(self):
        with patch(
            "blik.campaign_views.is_organization_admin",
            return_value=True,
        ) as permission:
            result = campaign_admin(self.request(self.org1))

        self.assertEqual(result, self.org1)
        permission.assert_called_once_with(self.user)

    def test_non_admin_is_rejected(self):
        with patch(
            "blik.campaign_views.is_organization_admin",
            return_value=False,
        ):
            with self.assertRaises(PermissionDenied):
                campaign_admin(self.request(self.org1))

    def test_missing_organisation_is_rejected(self):
        with self.assertRaises(PermissionDenied):
            campaign_admin(self.request(None))

    def test_campaign_form_accepts_valid_dates(self):
        form = CampaignForm(data={
            "name": "Manager 360 Spring",
            "description": "Manager development",
            "start_date": "2027-03-01",
            "end_date": "2027-03-31",
        })

        self.assertTrue(form.is_valid(), form.errors)

    def test_campaign_form_rejects_reversed_dates(self):
        form = CampaignForm(data={
            "name": "Manager 360 Spring",
            "start_date": "2027-03-31",
            "end_date": "2027-03-01",
        })

        self.assertFalse(form.is_valid())

    def test_campaign_urls_resolve(self):
        for name, kwargs in [
            ("campaign_list", {}),
            ("campaign_create", {}),
            ("campaign_edit", {"campaign_id": 1}),
            ("campaign_archive", {"campaign_id": 1}),
        ]:
            with self.subTest(name=name):
                url = reverse(name, kwargs=kwargs)
                self.assertEqual(resolve(url).url_name, name)
