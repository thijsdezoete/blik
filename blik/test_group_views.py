import json

from django.contrib.messages import get_messages
from django.template import Context
from django.template.loader import render_to_string
from django.test import TestCase
from django.urls import reverse
from django.utils.translation import override

from accounts.factories import UserProfileFactory
from accounts.permissions import assign_organization_admin
from core.factories import OrganizationFactory
from reviews.group_settings import add_group, change_group
from reviews.groups import OTHER
from reviews.models import ReviewerGroup


class GroupViewTests(TestCase):
    def setUp(self):
        self.enterContext(override('en'))
        profile = UserProfileFactory(
            user__username='acme-admin', user__email='admin@acme.example',
            organization__name='Acme', organization__email='admin@acme.example')
        self.org = profile.organization
        self.user = profile.user
        assign_organization_admin(self.user)
        self.client.force_login(self.user)
        self.group = add_group(self.org, 'Customers', OTHER, 'berry')

    def rows(self):
        return list(ReviewerGroup.objects.order_by('pk').values())

    def actions(self):
        return [
            ('reviewer_group_add', [], {'name': 'Project leads', 'kind': 'manager', 'colour': 'olive'}),
            ('reviewer_group_change', [self.group.code], {'name': 'Project leads'}),
            ('reviewer_group_delete', [self.group.code], {}),
            ('reviewer_groups_reorder', [], {'codes': json.dumps(
                list(self.org.reviewer_groups.values_list('code', flat=True))[::-1])}),
        ]

    def test_member_cannot_change_groups_through_any_endpoint(self):
        member = UserProfileFactory(
            organization=self.org, user__username='acme-member', user__email='member@acme.example').user
        self.assertFalse(member.has_perm('accounts.can_manage_organization'))
        self.client.force_login(member)
        before = self.rows()
        for name, args, data in self.actions():
            with self.subTest(endpoint=name):
                response = self.client.post(reverse(name, args=args), data)
                self.assertIn(response.status_code, (302, 403))
                self.assertEqual(self.rows(), before)

    def test_anonymous_requests_cannot_change_groups(self):
        self.client.logout()
        before = self.rows()
        for name, args, data in self.actions():
            with self.subTest(endpoint=name):
                self.assertEqual(self.client.post(reverse(name, args=args), data).status_code, 302)
                self.assertEqual(self.rows(), before)

    def test_endpoints_are_post_only(self):
        before = self.rows()
        for name, args, data in self.actions():
            with self.subTest(endpoint=name):
                self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 405)
                self.assertEqual(self.rows(), before)

    def test_admin_adds_group(self):
        response = self.client.post(reverse('reviewer_group_add'), {
            'name': 'Project leads', 'kind': 'manager', 'colour': 'olive',
        })
        self.assertRedirects(response, reverse('settings'))
        row = self.org.reviewer_groups.get(name='Project leads')
        self.assertEqual((row.kind, row.colour, row.is_on), ('manager', 'olive', True))
        self.assertEqual([message.level_tag for message in get_messages(response.wsgi_request)], ['success'])

    def test_duplicate_name_leaves_rows_unchanged_and_shows_service_error(self):
        before = self.rows()
        for name, args in [('reviewer_group_add', []), ('reviewer_group_change', ['peer'])]:
            with self.subTest(endpoint=name):
                response = self.client.post(reverse(name, args=args), {
                    'name': 'Customers', 'colour': 'olive',
                    **({'kind': 'other'} if name == 'reviewer_group_add' else {}),
                })
                self.assertRedirects(response, reverse('settings'), fetch_redirect_response=False)
                self.assertEqual(self.rows(), before)
                self.assertIn('A group with this name exists already.',
                              [str(message) for message in get_messages(response.wsgi_request)])

    def test_foreign_and_unknown_codes_return_404(self):
        other = OrganizationFactory(name='Acme partner', email='partner@acme.example')
        foreign = add_group(other, 'Project leads', OTHER, 'berry')
        before = self.rows()
        for code in (foreign.code, 'unknown'):
            for name in ('reviewer_group_change', 'reviewer_group_delete'):
                with self.subTest(code=code, endpoint=name):
                    response = self.client.post(reverse(name, args=[code]), {'name': 'Customers'})
                    self.assertEqual(response.status_code, 404)
                    self.assertEqual(self.rows(), before)

    def test_change_updates_only_submitted_fields(self):
        url = reverse('reviewer_group_change', args=[self.group.code])
        for is_on in ('0', '1'):
            response = self.client.post(url, {'is_on': is_on})
            self.assertEqual(response.status_code, 302)
            self.group.refresh_from_db()
            self.assertEqual((self.group.name, self.group.kind, self.group.colour, self.group.is_on),
                             ('Customers', OTHER, 'berry', is_on == '1'))
        self.client.post(url, {'name': 'Project leads', 'kind': 'manager', 'colour': 'olive'})
        self.group.refresh_from_db()
        self.assertEqual((self.group.name, self.group.kind, self.group.colour, self.group.is_on),
                         ('Project leads', 'manager', 'olive', True))

    def test_delete_added_group_and_refuse_built_in(self):
        response = self.client.post(reverse('reviewer_group_delete', args=[self.group.code]))
        self.assertRedirects(response, reverse('settings'), fetch_redirect_response=False)
        self.assertFalse(ReviewerGroup.objects.filter(pk=self.group.pk).exists())
        before = self.rows()
        response = self.client.post(reverse('reviewer_group_delete', args=['peer']))
        self.assertEqual(self.rows(), before)
        self.assertIn('A built-in group cannot be deleted.',
                      [str(message) for message in get_messages(response.wsgi_request)])

    def test_reorder_persists_all_rows_including_off_groups(self):
        change_group(self.org, self.group.code, is_on=False)
        codes = list(self.org.reviewer_groups.values_list('code', flat=True))[::-1]
        response = self.client.post(reverse('reviewer_groups_reorder'), {'codes': json.dumps(codes)})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'ok': True})
        self.assertEqual(list(self.org.reviewer_groups.values_list('code', flat=True)), codes)

    def test_reorder_refuses_wrong_or_malformed_lists(self):
        before = self.rows()
        for codes in ('[]', '["peer", "peer"]', 'not json', '{}', 'null', '[[]]', '[1]', '"peer"'):
            with self.subTest(codes=codes):
                response = self.client.post(reverse('reviewer_groups_reorder'), {'codes': codes})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), {'error': 'The order must contain each group once.'})
                self.assertEqual(self.rows(), before)

    def test_section_escapes_group_name(self):
        from reviews.templatetags.group_settings_tags import reviewer_groups_section

        change_group(self.org, self.group.code, name='<b>R&D</b>')
        context = reviewer_groups_section(Context({
            'csrf_token': 'test', 'perms': {'accounts': {'can_manage_organization': True}},
        }), self.org)
        html = render_to_string('admin_dashboard/partials/_reviewer_groups.html', context)
        self.assertIn('&lt;b&gt;R&amp;D&lt;/b&gt;', html)
        self.assertNotIn('<b>R&D</b>', html)

    def test_section_includes_off_rows_and_uses_services_for_colours_and_chart(self):
        from reviews.templatetags.group_settings_tags import reviewer_groups_section

        change_group(self.org, 'manager', is_on=False)
        change_group(self.org, self.group.code, kind='manager')
        context = reviewer_groups_section(Context(), self.org)
        rows = {item['row'].code: item for item in context['rows']}
        self.assertEqual(list(rows), ['peer', 'manager', 'direct_report', self.group.code])
        self.assertFalse(rows['manager']['fills_chart'])
        self.assertTrue(rows[self.group.code]['fills_chart'])
        self.assertTrue(rows['manager']['built_in'])
        self.assertFalse(rows[self.group.code]['built_in'])
        self.assertIn('berry', rows[self.group.code]['free_colours'])
        self.assertNotIn('berry', context['free_colours'])
