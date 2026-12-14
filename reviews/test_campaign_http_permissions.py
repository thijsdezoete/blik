from django.contrib.auth.models import User, Permission
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import RequestFactory, TestCase, override_settings

from core.models import Organization
from reviews.models import Campaign
from blik.campaign_views import (
    campaign_list,
    campaign_detail,
    campaign_create,
    campaign_edit,
    campaign_archive,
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
class CampaignHTTPPermissionTests(TestCase):

    def setUp(self):
        self.factory = RequestFactory()

        self.org1 = Organization.objects.create(
            name="HTTP Test Organisation",
            email="http-test-1@example.com",
        )
        self.org2 = Organization.objects.create(
            name="Other HTTP Organisation",
            email="http-test-2@example.com",
        )

        self.campaign = Campaign.objects.create(
            organization=self.org1,
            name="Test Campaign",
        )
        self.foreign_campaign = Campaign.objects.create(
            organization=self.org2,
            name="Foreign Campaign",
        )

        self.admin = User.objects.create_user(
            username="campaign_org_admin",
            password="test-password",
        )
        permission = Permission.objects.get(
            codename="can_invite_members",
            content_type__app_label="accounts",
        )
        self.admin.user_permissions.add(permission)

        self.superadmin = User.objects.create_superuser(
            username="campaign_superadmin",
            email="superadmin@example.com",
            password="test-password",
        )

        self.member = User.objects.create_user(
            username="campaign_member",
            password="test-password",
        )

    def request(self, user, method="GET", path="/dashboard/campaigns/"):
        if method == "POST":
            request = self.factory.post(path)
        else:
            request = self.factory.get(path)

        request.user = user
        request.organization = self.org1
        return request

    def test_organisation_admin_can_view_campaigns(self):
        response = campaign_list(self.request(self.admin))
        self.assertEqual(response.status_code, 200)

    def test_superadmin_can_view_campaigns(self):
        response = campaign_list(self.request(self.superadmin))
        self.assertEqual(response.status_code, 200)

    def test_regular_member_cannot_view_campaigns(self):
        with self.assertRaises(PermissionDenied):
            campaign_list(self.request(self.member))

    def test_regular_member_cannot_create_campaign(self):
        with self.assertRaises(PermissionDenied):
            campaign_create(self.request(self.member))

    def test_admin_cannot_access_foreign_campaign(self):
        with self.assertRaises(Http404):
            campaign_detail(
                self.request(self.admin),
                self.foreign_campaign.pk,
            )

        with self.assertRaises(Http404):
            campaign_edit(
                self.request(self.admin),
                self.foreign_campaign.pk,
            )

    def test_superadmin_respects_selected_organisation(self):
        with self.assertRaises(Http404):
            campaign_detail(
                self.request(self.superadmin),
                self.foreign_campaign.pk,
            )
