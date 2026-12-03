import json

from django.conf import settings
from django.template import Context
from django.template.loader import render_to_string
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import translation

from accounts.factories import RevieweeFactory, UserProfileFactory
from accounts.permissions import assign_organization_admin
from reviews.factories import ReviewCycleFactory
from reviews.group_settings import GroupError, add_group, change_group, free_colours
from reviews.groups import MANAGER, OTHER, SLOTS, Group, anonymity_text, by_code, forget_groups, groups_for
from reviews.models import ReviewCycle
from reviews.templatetags.group_settings_tags import reviewer_groups_section


class NamesPerLanguageTests(TestCase):
    def setUp(self):
        self.reviewee = RevieweeFactory()
        self.org = self.reviewee.organization
        self.row = add_group(self.org, 'Customers', OTHER, free_colours(self.org)[0],
                             names={'de': ' Kunden ', 'fr': ''})

    def shown(self, source, language):
        with translation.override(language):
            return str(by_code(groups_for(source))[self.row.code].label)

    def test_the_names_are_cleaned(self):
        self.assertEqual(self.row.names, {'de': 'Kunden'})

    def test_a_reader_sees_the_name_of_their_language_or_the_name_as_typed(self):
        self.assertEqual([self.shown(self.org, code) for code in ('de', 'de-informal', 'nl', 'en')],
                         ['Kunden', 'Kunden', 'Customers', 'Customers'])

    def test_the_name_is_looked_up_when_it_is_shown(self):
        group = by_code(groups_for(self.org))[self.row.code]
        with translation.override('en'):
            text = group.text('review')
        with translation.override('de'):
            self.assertEqual(str(text), 'Kunden')

    def test_a_cycle_keeps_the_names_it_started_with(self):
        cycle = ReviewCycleFactory(reviewee=self.reviewee)
        change_group(self.org, self.row.code, names={'de': 'Auftraggeber'})
        self.assertEqual(self.shown(ReviewCycle.objects.get(pk=cycle.pk), 'de'), 'Kunden')
        self.assertEqual(self.shown(self.org, 'de'), 'Auftraggeber')

    def test_a_wrong_language_or_a_long_name_is_refused(self):
        for names in ({'xx': 'Kunden'}, {'de': 'K' * 41}):
            with self.assertRaises(GroupError):
                change_group(self.org, self.row.code, names=names)

    def test_a_built_in_group_without_a_name_ignores_the_names(self):
        self.org.reviewer_groups.filter(code='peer').update(names={'de': 'Team'})
        forget_groups(self.org)
        with translation.override('en'):
            self.assertEqual(str(by_code(groups_for(self.org))['peer'].label), 'Peers')

    def test_none_keeps_names_and_an_empty_mapping_removes_them(self):
        self.assertEqual(change_group(self.org, self.row.code, names=None).names, {'de': 'Kunden'})
        self.assertEqual(change_group(self.org, self.row.code, names={}).names, {})
        self.assertEqual(self.shown(self.org, 'de'), 'Customers')

    def test_change_cleans_names_and_checks_the_length_after_stripping(self):
        row = change_group(self.org, self.row.code, names={'de': ' ' + 'K' * 40 + ' ', 'fr': '  '})
        self.assertEqual(row.names, {'de': 'K' * 40})

    def test_add_refuses_invalid_names_without_creating_a_group(self):
        before = self.org.reviewer_groups.count()
        for names in ({'xx': 'Kunden'}, {'xx': ''}, {'de': 'K' * 41}):
            with self.subTest(names=names):
                with self.assertRaises(GroupError):
                    add_group(self.org, 'Project leads', MANAGER, free_colours(self.org)[0], names=names)
        self.assertEqual(self.org.reviewer_groups.count(), before)

    def test_translated_names_cannot_duplicate_an_enabled_group(self):
        with self.assertRaises(GroupError):
            add_group(self.org, 'Project leads', MANAGER, free_colours(self.org)[0], names={'de': 'Kunden'})
        with self.assertRaises(GroupError):
            change_group(self.org, 'manager', name='Project leads', names={'de': 'Kunden'})


class GroupNameTextTests(SimpleTestCase):
    def setUp(self):
        self.group = Group('leads', MANAGER, name='Project leads', names={
            'de': 'Projektleitung', 'de-informal': 'Projektteam',
        })

    def test_all_name_slots_and_label_resolve_again_in_each_language(self):
        slots = set(SLOTS) - {'description', 'picker_help', 'placeholder', 'email_placeholder', 'relation', 'links_help'}
        with translation.override('en'):
            texts = [self.group.label, *(self.group.text(slot) for slot in slots)]
        for language, expected in [('de', 'Projektleitung'), ('de-informal', 'Projektteam'),
                                   ('fr', 'Project leads'), ('en', 'Project leads')]:
            with self.subTest(language=language), translation.override(language):
                self.assertEqual([str(text) for text in texts], [expected] * len(texts))

    def test_formatted_texts_resolve_the_name_when_shown(self):
        with translation.override('en'):
            count = self.group.count_text(3)
            relation = self.group.text('relation')
            anonymity = anonymity_text(self.group)
        with translation.override('de'):
            self.assertEqual(str(count), 'Projektleitung: 3')
            self.assertIn('Projektleitung', str(relation))
            self.assertIn('Projektleitung', str(anonymity))
            self.assertNotIn('Project leads', str(anonymity))

    def test_an_empty_variant_falls_back_to_the_base_language(self):
        group = Group('customers', OTHER, name='Customers', names={'de': 'Kunden', 'de-informal': ''})
        with translation.override('de-informal'):
            self.assertEqual(str(group.label), 'Kunden')

    def test_names_do_not_change_group_equality_or_hashing(self):
        other = Group('leads', MANAGER, name='Project leads', names={'fr': 'Responsables'})
        self.assertEqual(self.group, other)
        self.assertEqual(hash(self.group), hash(other))


class GroupNameViewTests(TestCase):
    def setUp(self):
        profile = UserProfileFactory(user__email='admin@acme.example', organization__name='Acme')
        self.org = profile.organization
        assign_organization_admin(profile.user)
        self.client.force_login(profile.user)

    def test_add_and_change_read_only_configured_language_fields(self):
        response = self.client.post(reverse('reviewer_group_add'), {
            'name': 'Customers', 'kind': OTHER, 'colour': free_colours(self.org)[0],
            'name_de': ' Kunden ', 'name_fr': '', 'name_xx': 'Ignored',
        })
        self.assertEqual(response.status_code, 302)
        row = self.org.reviewer_groups.get(name='Customers')
        self.assertEqual(row.names, {'de': 'Kunden'})
        response = self.client.post(reverse('reviewer_group_change', args=[row.code]), {
            'name_de-informal': 'Team', 'name_de': '', 'name_xx': 'Ignored',
        })
        self.assertEqual(response.status_code, 302)
        row.refresh_from_db()
        self.assertEqual(row.names, {'de-informal': 'Team'})

    def test_toggle_reorder_and_unknown_language_fields_keep_names(self):
        row = add_group(self.org, 'Customers', OTHER, free_colours(self.org)[0], names={'de': 'Kunden'})
        url = reverse('reviewer_group_change', args=[row.code])
        for fields in ({'is_on': '0'}, {'is_on': '1'}, {'name_xx': 'Ignored'}):
            self.assertEqual(self.client.post(url, fields).status_code, 302)
            row.refresh_from_db()
            self.assertEqual(row.names, {'de': 'Kunden'})
        codes = list(self.org.reviewer_groups.values_list('code', flat=True))[::-1]
        self.assertEqual(self.client.post(reverse('reviewer_groups_reorder'), {
            'codes': json.dumps(codes),
        }).status_code, 200)
        row.refresh_from_db()
        self.assertEqual(row.names, {'de': 'Kunden'})
        self.client.post(url, {'name_de': ''})
        row.refresh_from_db()
        self.assertEqual(row.names, {})

    def test_dialog_has_each_language_and_escapes_names_as_json_data(self):
        names = {'de': '</script><b>R&D</b>', 'fr': '"Clients"'}
        add_group(self.org, 'Customers', OTHER, free_colours(self.org)[0], names=names)
        context = reviewer_groups_section(Context({
            'csrf_token': 'test', 'perms': {'accounts': {'can_manage_organization': True}},
        }), self.org)
        html = render_to_string('admin_dashboard/partials/_reviewer_groups.html', context)
        for code, label in settings.LANGUAGES:
            self.assertIn(f'name="name_{code}" maxlength="40"', html)
        self.assertIn('<details data-group-names>', html)
        self.assertNotIn(names['de'], html)
        self.assertIn(r'\u003C/script\u003E\u003Cb\u003ER\u0026D\u003C/b\u003E', html)
