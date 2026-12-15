import csv
import io
from unittest.mock import Mock

from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, SimpleTestCase
from django.urls import reverse

from blik.admin_views import org_chart_csv_template


class OrgChartCSVTemplateTests(SimpleTestCase):

    def setUp(self):
        self.factory = RequestFactory()

    def test_download_contains_expected_headers(self):
        request = self.factory.get(
            reverse('org_chart_csv_template')
        )
        request.user = Mock()
        request.user.is_authenticated = True
        request.user.has_perm.return_value = True

        response = org_chart_csv_template(request)

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            'text/csv',
            response['Content-Type'],
        )
        self.assertIn(
            'blik-org-chart-template.csv',
            response['Content-Disposition'],
        )

        text = response.content.decode('utf-8-sig')
        rows = list(csv.reader(io.StringIO(text)))

        self.assertEqual(rows, [[
            'First Name',
            'Last Name',
            'Email',
            'Department',
            'Manager',
        ]])

    def test_regular_member_cannot_download(self):
        request = self.factory.get(
            reverse('org_chart_csv_template')
        )
        request.user = Mock()
        request.user.is_authenticated = True
        request.user.has_perm.return_value = False

        with self.assertRaises(PermissionDenied):
            org_chart_csv_template(request)
