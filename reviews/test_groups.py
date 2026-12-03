"""The reviewer groups and their rules (reviews/groups.py)."""
import gettext
from dataclasses import replace
from unittest.mock import patch

from django.conf import settings
from django.template import Context, Template
from django.test import SimpleTestCase, TestCase
from django.utils import translation

from reviews.factories import ReviewCycleFactory
from reviews.templatetags.feedback_tags import category_label, sort_categories
from reviews.groups import (
    BUILT_IN, CATEGORY_ORDER, MANAGER, OTHER, RESERVED_CODES, TRANSLATED_SLOTS, Group, anonymity_text,
    by_code, chart_group, chart_places, collected, exempt_codes, form_order, group_names, groups_for,
    is_default, keeper, label_of, min_valid_for, new_code, others, sorted_codes,
)


class DefinitionTests(SimpleTestCase):
    def test_the_built_in_groups_in_the_order_of_the_reports(self):
        self.assertEqual([g.code for g in groups_for()], ['self', 'peer', 'manager', 'direct_report'])
        self.assertEqual(CATEGORY_ORDER, ('self', 'peer', 'manager', 'direct_report'))

    def test_self_and_manager_are_exempt_and_need_one_answer(self):
        self.assertEqual(exempt_codes(groups_for()), ['self', 'manager'])
        self.assertEqual({g.code: g.min_valid for g in groups_for()},
                         {'self': 1, 'peer': 2, 'manager': 1, 'direct_report': 2})

    def test_the_others_are_all_groups_but_self(self):
        self.assertEqual([g.code for g in others(groups_for())], ['peer', 'manager', 'direct_report'])

    def test_the_forms_keep_their_order_of_today(self):
        self.assertEqual([g.code for g in form_order(groups_for())], ['manager', 'peer', 'direct_report'])

    def test_the_chart_fills_the_first_group_of_a_kind(self):
        extra = Group('leads', MANAGER)
        self.assertEqual(chart_group(groups_for() + (extra,), MANAGER).code, 'manager')
        self.assertIsNone(chart_group(groups_for(), OTHER))

    def test_manager_keeps_a_person_before_direct_report_before_peer(self):
        self.assertEqual(keeper(groups_for(), ['peer', 'direct_report', 'manager']), 'manager')
        self.assertEqual(keeper(groups_for(), ['peer', 'direct_report']), 'direct_report')

    def test_only_manager_and_direct_report_offer_a_place_in_the_chart(self):
        self.assertEqual([g.code for g in groups_for() if g.offers_chart_place], ['manager', 'direct_report'])


class UnknownCodeTests(SimpleTestCase):
    def test_an_unknown_code_is_its_own_label_sorts_last_and_is_not_exempt(self):
        groups = groups_for()
        self.assertEqual(label_of(groups, 'customer', 'short'), 'customer')
        self.assertEqual(sorted_codes(groups, ['customer', 'manager', 'self']), ['self', 'manager', 'customer'])
        self.assertEqual(min_valid_for(groups, 'customer'), 2)
        self.assertNotIn('customer', exempt_codes(groups))


class WordingTests(SimpleTestCase):
    def test_the_wordings_of_today(self):
        peer = by_code(groups_for())['peer']
        self.assertEqual(str(peer.text('review')), 'Peer Review')
        self.assertEqual(str(peer.text('relation')), 'your colleague')
        self.assertEqual(peer.count_text(1), '1 peer')
        self.assertEqual(peer.count_text(3), '3 peers')
        self.assertEqual(str(by_code(groups_for())['manager'].text('picker')), 'Manager/Supervisor')

    def test_an_unknown_slot_is_an_error(self):
        with self.assertRaises(KeyError):
            groups_for()[0].text('nonsense')

    def test_every_translated_wording_is_a_msgid_of_the_german_catalogue(self):
        with open(settings.LOCALE_PATHS[0] / 'de' / 'LC_MESSAGES' / 'django.mo', 'rb') as file:
            catalogue = gettext.GNUTranslations(file)._catalog   # as core/test_languages.py does
        with translation.override(None):
            missing = [(g.code, slot) for g in groups_for() for slot in TRANSLATED_SLOTS
                       if g.text(slot) and str(g.text(slot)) not in catalogue]
        self.assertEqual(missing, [])

    def test_the_sentence_about_anonymity_is_translated_with_its_group(self):
        with translation.override(None):
            msgid = str(anonymity_text(Group('g1', MANAGER, name='Project leads'))).replace('Project leads', '%(group)s')
        # fr, es and it are not here: their catalogues are not updated in this stage
        for locale in ('de', 'de_Informal', 'nl'):
            with open(settings.LOCALE_PATHS[0] / locale / 'LC_MESSAGES' / 'django.mo', 'rb') as file:
                text = gettext.GNUTranslations(file)._catalog.get(msgid, '')
            self.assertIn('%(group)s', text, locale)


class CollectedTests(TestCase):
    def test_a_cycle_collects_the_groups_that_are_included(self):
        cycle = ReviewCycleFactory(include_peer=False)
        self.assertEqual([g.code for g in collected(cycle)], ['self', 'manager', 'direct_report'])


class DisplayTagTests(SimpleTestCase):
    def test_an_old_report_without_an_order_shows_the_groups_in_report_order(self):
        scores = {'manager': 4, 'direct_report': 3, 'self': 5, 'peer': 2}
        self.assertEqual([code for code, _ in sort_categories(scores)], ['self', 'peer', 'manager', 'direct_report'])

    def test_an_unknown_group_keeps_its_code_and_comes_last(self):
        self.assertEqual([code for code, _ in sort_categories({'customer': 1, 'self': 5})], ['self', 'customer'])
        self.assertEqual(category_label('customer'), 'customer')


class NamedGroupTests(SimpleTestCase):
    customers = Group('g1', OTHER, name='Customers', colour='green')
    leads = Group('g2', MANAGER, name='Project leads', colour='nope')

    def test_a_group_with_a_name_shows_that_name_in_every_label(self):
        for slot in ('review', 'short', 'plural', 'card', 'picker', 'column', 'links_title'):
            self.assertEqual(str(self.customers.text(slot)), 'Customers')
        self.assertEqual(self.customers.label, 'Customers')
        self.assertEqual(str(self.customers.text('relation')), 'group: Customers')
        self.assertEqual(str(self.customers.text('description')), '')
        self.assertEqual(str(self.customers.text('picker_help')), '')
        self.assertEqual(str(self.customers.text('placeholder')), 'Search for a person…')
        self.assertEqual(self.customers.text('email_placeholder'), 'name@example.com')
        self.assertEqual(str(self.customers.text('links_help')),
                         'For the people of this group. Each person who opens it gets their own review.')
        self.assertEqual(self.customers.count_text(3), 'Customers: 3')
        with self.assertRaises(KeyError):
            self.customers.text('nonsense')

    def test_a_built_in_group_without_a_name_keeps_its_wordings(self):
        peer = by_code(BUILT_IN)['peer']
        self.assertEqual((peer.label, str(peer.text('relation'))), ('Peers', 'your colleague'))

    def test_only_a_group_of_kind_manager_gets_the_other_sentence_about_anonymity(self):
        for group in (self.customers, None, BUILT_IN[0], by_code(BUILT_IN)['direct_report']):
            self.assertEqual(anonymity_text(group), '')
        self.assertEqual(str(anonymity_text(self.leads)), 'Your answers are shown as the answers of the group '
                         'Project leads, also when you are the only one in it.')
        self.assertIn('the group Manager,', str(anonymity_text(by_code(BUILT_IN)['manager'])))

    def test_the_default_groups(self):
        self.assertTrue(is_default(BUILT_IN))
        self.assertTrue(is_default(tuple(reversed(others(BUILT_IN)))))
        self.assertFalse(is_default(BUILT_IN + (self.customers,)))
        self.assertFalse(is_default(tuple(g for g in BUILT_IN if g.code != 'peer')))
        self.assertFalse(is_default(tuple(replace(g, name='Customers') if g.code == 'peer' else g
                                          for g in BUILT_IN)))
        self.assertEqual(group_names(BUILT_IN + (self.customers,)), 'Peers, Manager, Direct Reports, Customers')
        self.assertEqual(group_names((BUILT_IN[0],)), '')

    def test_the_chart_offers_a_place_only_in_the_first_group_of_a_kind(self):
        self.assertEqual([g.code for g in chart_places(BUILT_IN + (self.leads,))], ['manager', 'direct_report'])
        self.assertEqual(chart_places(tuple(g for g in BUILT_IN if g.code != 'manager')),
                         (by_code(BUILT_IN)['direct_report'],))
        self.assertEqual(chart_places((self.customers,)), ())

    def test_a_new_code_is_free_and_fits(self):
        code = new_code({'peer', 'g1'})
        self.assertRegex(code, r'^g[0-9a-f]{6}$')
        self.assertNotIn(code, {'peer', 'g1'} | RESERVED_CODES)
        self.assertEqual(RESERVED_CODES, frozenset({
            'self', 'others', 'others_avg', 'emails', 'source', 'flags', 'questionnaire', 'groups',
        }))

    def test_a_new_code_retries_a_collision(self):
        with patch('reviews.groups.secrets.token_hex', side_effect=['abcdef', '123456']) as token_hex:
            self.assertEqual(new_code({'gabcdef'}), 'g123456')
        self.assertEqual(token_hex.call_args_list, [((3,),), ((3,),)])

    def test_the_colour_class(self):
        self.assertEqual([self.customers.colour_class, self.leads.colour_class, BUILT_IN[0].colour_class],
                         ['group-green', 'group-none', 'group-self'])
        self.assertEqual(replace(BUILT_IN[0], colour='green').colour_class, 'group-self')
        self.assertEqual(replace(self.customers, colour='').colour_class, 'group-none')

    def test_template_filters_use_the_supplied_groups(self):
        rendered = Template(
            '{% load group_texts %}{{ groups|default_groups }}|{{ groups|group_names }}|'
            '{{ groups|exempt_names }}|{{ code|group_class:groups }}|'
            '{{ missing|group_class:groups }}|{{ empty|group_class:groups }}'
        ).render(Context({'groups': BUILT_IN + (self.customers, self.leads), 'code': 'g1',
                          'missing': 'nope', 'empty': None}))
        self.assertEqual(rendered, 'False|Peers, Manager, Direct Reports, Customers, Project leads|'
                         'Manager, Project leads|group-green|group-none|group-none')

    def test_groups_of_returns_the_source_groups(self):
        from reviews.templatetags.group_texts import groups_of

        self.assertIs(groups_of(None), BUILT_IN)
        self.assertEqual(Template('{% load group_texts %}{% groups_of source as groups %}'
                                  '{{ groups|default_groups }}').render(Context({'source': None})), 'True')

    def test_names_remain_escaped_in_templates(self):
        group = replace(self.customers, name='<b>Customers</b>')
        rendered = Template('{% load group_texts %}{{ group.label }}|{{ groups|group_names }}|{{ relation }}').render(
            Context({'group': group, 'groups': (group,), 'relation': group.text('relation')}))
        self.assertEqual(rendered, '&lt;b&gt;Customers&lt;/b&gt;|&lt;b&gt;Customers&lt;/b&gt;|'
                         'group: &lt;b&gt;Customers&lt;/b&gt;')
