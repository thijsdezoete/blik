from pathlib import Path
import ast

from django.test import SimpleTestCase
from django.template.loader import get_template


class CampaignFilterPermissionTests(SimpleTestCase):

    def test_backend_uses_organisation_admin_check(self):
        source = Path("blik/admin_views.py").read_text()
        tree = ast.parse(source)

        function = next(
            node for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "review_cycle_list"
        )

        body = ast.get_source_segment(source, function)

        self.assertIn(
            "if org and is_organization_admin(request.user):",
            body,
        )
        self.assertIn(
            "organization=org",
            body,
        )
        self.assertIn(
            "campaign__isnull=True",
            body,
        )

    def test_admin_permission_definition(self):
        source = Path("accounts/permissions.py").read_text()
        tree = ast.parse(source)

        function = next(
            node for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "is_organization_admin"
        )

        body = ast.get_source_segment(source, function)

        self.assertIn(
            "accounts.can_invite_members",
            body,
        )

    def test_campaign_filter_template_permission(self):
        source = Path(
            "templates/admin_dashboard/review_cycle_list.html"
        ).read_text()

        self.assertIn(
            "{% if perms.accounts.can_invite_members %}",
            source,
        )
        self.assertIn('name="campaign"', source)
        self.assertIn('value="unassigned"', source)
        self.assertIn("campaign=None", source)

    def test_sidebar_permission(self):
        source = Path(
            "templates/admin_dashboard/base.html"
        ).read_text()

        marker = "{% url 'campaign_list' %}"
        position = source.index(marker)
        preceding = source[:position].splitlines()

        self.assertIn(
            "{% if perms.accounts.can_invite_members %}",
            [line.strip() for line in preceding[-2:]],
        )

    def test_template_compiles(self):
        get_template(
            "admin_dashboard/review_cycle_list.html"
        )
