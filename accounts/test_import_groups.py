import json

from django.test import TestCase
from django.utils import translation

from accounts import import_service
from accounts.factories import RevieweeFactory
from accounts.services import export_organization_data
from core.factories import OrganizationFactory
from core.models import Organization
from questionnaires.factories import QuestionnaireFactory
from reviews.group_settings import add_group, change_group, delete_group, reorder_groups
from reviews.groups import groups_for
from reviews.models import CycleGroup, ReviewCycle, ReviewerToken
from reviews.palette import PALETTE


GROUP_FIELDS = ('code', 'name', 'names', 'kind', 'colour', 'position', 'is_on')
CYCLE_FIELDS = (*GROUP_FIELDS[:-1], 'collected')


def group_row(code='customers', **changes):
    return dict(code=code, name='Customers', names={}, kind='other', colour='berry',
                position=4, is_on=True) | changes


class GroupExportTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory(email='admin@acme.example')
        change_group(self.org, 'manager', name='Line manager')
        self.customers = add_group(self.org, 'Customers', 'other', 'berry', names={'de': 'Kunden'})
        self.leads = add_group(self.org, 'Project leads', 'manager', 'olive')
        change_group(self.org, 'peer', is_on=False)
        reorder_groups(self.org, [self.customers.code, 'peer', 'manager', 'direct_report', self.leads.code])
        reviewee = RevieweeFactory(organization=self.org, name='Acme lead', email='lead@acme.example')
        questionnaire = QuestionnaireFactory(organization=self.org)
        self.first = ReviewCycle.objects.create(reviewee=reviewee, questionnaire=questionnaire,
                                               include_direct_report=False)
        ReviewerToken.objects.create(cycle=self.first, category=self.leads.code,
                                     reviewer_email='reviewer@acme.example')
        delete_group(self.org, self.leads.code)
        self.second = ReviewCycle.objects.create(reviewee=reviewee, questionnaire=questionnaire)

    def test_export_contains_ordered_organization_rows(self):
        rows = export_organization_data(self.org)['reviewer_groups']
        self.assertEqual([row['code'] for row in rows],
                         [self.customers.code, 'peer', 'manager', 'direct_report'])
        self.assertEqual(set(rows[0]), set(GROUP_FIELDS))
        self.assertEqual(rows[0]['names'], {'de': 'Kunden'})
        self.assertFalse(rows[1]['is_on'])
        self.assertEqual(rows[2]['name'], 'Line manager')

    def test_export_contains_cycle_history_without_private_links_or_emails(self):
        data = export_organization_data(self.org)
        first = next(cycle for cycle in data['review_cycles'] if cycle['tokens'])
        second = next(cycle for cycle in data['review_cycles'] if not cycle['tokens'])
        self.assertEqual([row['code'] for row in first['groups']],
                         ['self', self.customers.code, 'manager', 'direct_report', self.leads.code])
        self.assertEqual(set(first['groups'][0]), set(CYCLE_FIELDS))
        self.assertFalse(first['groups'][3]['collected'])
        self.assertEqual(first['groups'][4]['kind'], 'manager')
        self.assertEqual(len(second['groups']), 4)
        text = json.dumps(data)
        for token in CycleGroup.objects.filter(cycle__in=[self.first, self.second]).values_list('invitation_token', flat=True):
            self.assertNotIn(str(token), text)
        self.assertNotIn('invitation_token', text)
        self.assertNotIn('reviewer@acme.example', text)

    def test_round_trip_preserves_deleted_group_only_in_its_cycle(self):
        target = OrganizationFactory(email='target@acme.example')
        result = import_service.import_organization_data(target, export_organization_data(self.org))
        self.assertTrue(result['success'], result)
        self.assertEqual(result['warnings'], [])
        self.assertEqual(list(target.reviewer_groups.values(*GROUP_FIELDS)),
                         list(self.org.reviewer_groups.values(*GROUP_FIELDS)))
        self.assertEqual(groups_for(target), groups_for(self.org))
        first = ReviewCycle.objects.get(reviewee__organization=target, tokens__category=self.leads.code)
        second = ReviewCycle.objects.filter(reviewee__organization=target).exclude(pk=first.pk).get()
        self.assertEqual(list(first.groups.values(*CYCLE_FIELDS)), list(self.first.groups.values(*CYCLE_FIELDS)))
        self.assertEqual(list(second.groups.values(*CYCLE_FIELDS)), list(self.second.groups.values(*CYCLE_FIELDS)))
        self.assertFalse(first.include_direct_report)
        self.assertFalse(target.reviewer_groups.filter(code=self.leads.code).exists())
        old_links = set(CycleGroup.objects.filter(cycle__in=[self.first, self.second]).values_list('invitation_token', flat=True))
        new_links = set(CycleGroup.objects.filter(cycle__in=[first, second]).values_list('invitation_token', flat=True))
        self.assertTrue(old_links.isdisjoint(new_links))


class GroupImportTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory(email='admin@acme.example')

    def import_rows(self, rows):
        return import_service.import_reviewer_groups(self.org, rows)

    def test_missing_organization_rows_are_created_before_import(self):
        self.org.reviewer_groups.all().delete()
        result = self.import_rows([group_row('manager', name='Line manager', kind='peer', colour='amber')])
        self.assertEqual(result, {'imported': 1, 'warnings': []})
        self.assertEqual(self.org.reviewer_groups.count(), 3)
        manager = self.org.reviewer_groups.get(code='manager')
        self.assertEqual((manager.name, manager.kind), ('Line manager', 'manager'))

    def test_invalid_codes_and_kind_are_skipped_with_one_warning_each(self):
        result = self.import_rows([group_row('self'), group_row('Has Space'), group_row('boss', kind='boss'), group_row()])
        self.assertEqual(result['imported'], 1)
        self.assertEqual(len(result['warnings']), 3)
        self.assertTrue(self.org.reviewer_groups.filter(code='customers').exists())

    def test_colours_are_free_palette_colours(self):
        self.import_rows([group_row(colour='nope'), group_row('leads', name='Project leads', colour='green'),
                          group_row('suppliers', name='Suppliers', colour='green')])
        colours = list(self.org.reviewer_groups.filter(is_on=True).values_list('colour', flat=True))
        self.assertEqual(len(colours), 6)
        self.assertEqual(len(set(colours)), 6)
        self.assertTrue(set(colours) <= set(PALETTE))

    def test_only_eight_groups_stay_on(self):
        rows = list(self.org.reviewer_groups.values(*GROUP_FIELDS))
        rows.extend(group_row(f'customers{i}', name=f'Customers {i}', position=i + 4) for i in range(9))
        result = self.import_rows(rows)
        self.assertEqual(result['imported'], 12)
        self.assertEqual(self.org.reviewer_groups.filter(is_on=True).count(), 8)
        self.assertEqual(self.org.reviewer_groups.filter(is_on=False).count(), 4)
        self.assertEqual(len(result['warnings']), 4)

    def test_duplicate_names_are_off_in_position_order(self):
        result = self.import_rows([group_row('later', position=5), group_row(position=4)])
        self.assertEqual(len(result['warnings']), 1)
        self.assertTrue(self.org.reviewer_groups.get(code='customers').is_on)
        self.assertFalse(self.org.reviewer_groups.get(code='later').is_on)

    def test_translated_and_self_names_use_settings_checks(self):
        result = self.import_rows([group_row(names={'de': 'Kunden'}),
                                  group_row('leads', name='Project leads', names={'de': 'kunden'}),
                                  group_row('self_name', name='Self Assessment')])
        self.assertEqual(len(result['warnings']), 2)
        self.assertFalse(self.org.reviewer_groups.get(code='leads').is_on)
        self.assertFalse(self.org.reviewer_groups.get(code='self_name').is_on)

    def test_invalid_names_and_shapes_do_not_stop_import(self):
        bad = [group_row('long', name='C' * 41), group_row('empty', name=''),
               group_row('translation', names={'de': 'K' * 41}), group_row('language', names={'xx': 'Customers'}),
               group_row('names_list', names=[]), group_row('not_text', name=None),
               group_row('name_number', names={'de': 3}), group_row('position', position=-1),
               group_row('flag', is_on='false'), group_row(['customers'])]
        result = self.import_rows(bad + [group_row()])
        self.assertEqual(result['imported'], 1)
        self.assertEqual(len(result['warnings']), len(bad))

    def test_all_off_keeps_built_in_rows_unchanged(self):
        before = list(self.org.reviewer_groups.values(*GROUP_FIELDS))
        result = self.import_rows([dict(row, is_on=False, name='Changed') for row in before])
        self.assertEqual(len(result['warnings']), 1)
        self.assertEqual(list(self.org.reviewer_groups.values(*GROUP_FIELDS)), before)

    def test_existing_custom_kind_can_change_and_cache_is_cleared(self):
        self.import_rows([group_row()])
        groups_for(self.org)
        self.import_rows([group_row(kind='manager', name='Project leads', names={'de': 'Projektleitung'})])
        group = next(group for group in groups_for(self.org) if group.code == 'customers')
        self.assertEqual((group.name, group.kind, group.names), ('Project leads', 'manager', {'de': 'Projektleitung'}))

    def test_import_reads_locked_rows_instead_of_prefetched_rows(self):
        self.org = Organization.objects.prefetch_related('reviewer_groups').get(pk=self.org.pk)
        list(self.org.reviewer_groups.all())
        add_group(Organization.objects.get(pk=self.org.pk), 'Customers', 'other', 'berry')
        result = self.import_rows([group_row('leads', name='Customers', colour='berry')])
        self.assertEqual(len(result['warnings']), 1)
        self.assertFalse(self.org.reviewer_groups.get(code='leads').is_on)

    def test_duplicate_codes_keep_first_row_in_position_order(self):
        result = self.import_rows([group_row(name='Later', position=5), group_row(position=4)])
        self.assertEqual(result['imported'], 1)
        self.assertEqual(len(result['warnings']), 1)
        self.assertEqual(self.org.reviewer_groups.get(code='customers').name, 'Customers')

    def test_groups_follow_import_options_and_warnings_reach_page_result(self):
        data = {'organization': {'name': 'Acme', 'email': 'admin@acme.example'},
                'reviewer_groups': [group_row(), group_row('self')]}
        result = import_service.import_organization_data(self.org, data, import_options={'reviewees': True})
        self.assertTrue(result['success'], result)
        self.assertFalse(self.org.reviewer_groups.filter(code='customers').exists())
        for options in ({'questionnaires': True}, {'cycles': True}):
            with self.subTest(options=options):
                result = import_service.import_organization_data(self.org, data, import_options=options)
                self.assertTrue(result['success'], result)
                self.assertTrue(self.org.reviewer_groups.filter(code='customers').exists())
                self.assertTrue(any('self' in warning for warning in result['warnings']))

    def test_validation_requires_list_of_objects(self):
        for rows in ({}, None, [3]):
            with self.subTest(rows=rows):
                result = import_service.validate_import_data({'organization': {'name': 'Acme'}, 'reviewer_groups': rows})
                self.assertFalse(result['valid'])


class CycleGroupImportTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory(email='admin@acme.example')
        self.reviewee = RevieweeFactory(organization=self.org, name='Acme lead', email='lead@acme.example')
        self.questionnaire = QuestionnaireFactory(organization=self.org)
        self.data = {'reviewee': self.reviewee.name, 'questionnaire': self.questionnaire.name, 'status': 'active'}

    def import_cycle(self, **changes):
        result = import_service.import_review_cycles(self.org, [self.data | changes], {})
        self.assertEqual(result['errors'], [])
        self.assertEqual(result['created'], 1)
        return result, result['imported_cycles'][0]

    def test_old_file_keeps_organization_and_copies_its_groups(self):
        add_group(self.org, 'Customers', 'other', 'berry')
        before = list(self.org.reviewer_groups.values(*GROUP_FIELDS))
        result, cycle = self.import_cycle()
        self.assertEqual(result['warnings'], [])
        self.assertEqual(list(self.org.reviewer_groups.values(*GROUP_FIELDS)), before)
        self.assertEqual(groups_for(cycle), groups_for(self.org))

    def test_old_peer_token_restores_only_cycle_row(self):
        change_group(self.org, 'peer', is_on=False)
        result, cycle = self.import_cycle(tokens=[{'category': 'peer'}, {'category': 'deleted_custom'}])
        self.assertEqual(result['warnings'], [])
        self.assertTrue(cycle.groups.get(code='peer').collected)
        with translation.override('en'):
            self.assertEqual(str(cycle.tokens.get(category='peer').category_label), 'Peer Review')
            self.assertEqual(str(cycle.tokens.get(category='deleted_custom').category_label), 'deleted_custom')
        self.assertNotIn('peer', [group.code for group in groups_for(self.org)])
        self.assertFalse(cycle.groups.filter(code='deleted_custom').exists())

    def test_restored_peer_uses_free_colour_and_position(self):
        change_group(self.org, 'peer', is_on=False)
        customers = add_group(self.org, 'Customers', 'other', 'green')
        reorder_groups(self.org, [customers.code, 'manager', 'direct_report', 'peer'])
        for changes, expected in (
            ({}, ('berry', 4)),
            ({'groups': [group_row(colour='green', position=1)]}, ('amber', 2)),
        ):
            with self.subTest(changes=changes):
                result, cycle = self.import_cycle(tokens=[{'category': 'peer'}], **changes)
                self.assertEqual(result['warnings'], [])
                colours = list(cycle.groups.values_list('colour', flat=True))
                positions = list(cycle.groups.values_list('position', flat=True))
                with self.subTest(field='colour'):
                    self.assertEqual(len(colours), len(set(colours)))
                with self.subTest(field='position'):
                    self.assertEqual(len(positions), len(set(positions)))
                peer = cycle.groups.get(code='peer')
                self.assertTrue(peer.collected)
                self.assertEqual((peer.colour, peer.position), expected)

    def test_old_file_keeps_default_colours_and_positions(self):
        result, cycle = self.import_cycle(tokens=[{'category': 'peer'}])
        self.assertEqual(result['warnings'], [])
        self.assertEqual(list(cycle.groups.values_list('code', 'colour', 'position')), [
            ('self', '', 0), ('peer', 'green', 1), ('manager', 'amber', 2), ('direct_report', 'blue', 3),
        ])

    def test_invalid_cycle_rows_are_skipped_and_self_stays(self):
        result, cycle = self.import_cycle(groups=[group_row('boss', kind='boss'), group_row('Has Space'),
                                                 group_row(collected=False)])
        self.assertEqual(len(result['warnings']), 2)
        self.assertEqual(list(cycle.groups.values_list('code', flat=True)), ['self', 'customers'])
        self.assertFalse(cycle.groups.get(code='customers').collected)

    def test_exported_self_collection_flag_is_restored_with_fresh_link(self):
        result, cycle = self.import_cycle(groups=[{'code': 'self', 'kind': 'self', 'collected': False}])
        self.assertEqual(result['warnings'], [])
        self.assertEqual(cycle.groups.count(), 1)
        self.assertFalse(cycle.include_self)

    def test_built_in_cycle_codes_keep_their_kinds(self):
        result, cycle = self.import_cycle(groups=[
            group_row('peer', name='', kind='manager', colour='green', position=1),
            group_row('manager', name='', kind='other', colour='amber', position=2),
        ])
        self.assertEqual(result['warnings'], [])
        self.assertEqual(list(cycle.groups.values_list('code', 'kind')),
                         [('self', 'self'), ('peer', 'peer'), ('manager', 'manager')])

    def test_non_list_cycle_groups_keep_the_organization_copy(self):
        customers = add_group(self.org, 'Customers', 'other', 'berry')
        for rows in (None, 5, {}):
            with self.subTest(rows=rows):
                result, cycle = self.import_cycle(groups=rows)
                self.assertEqual(len(result['warnings']), 1)
                self.assertEqual([group.code for group in groups_for(cycle)],
                                 ['self', 'peer', 'manager', 'direct_report', customers.code])

    def test_peer_tokens_restore_rows_after_invalid_or_empty_cycle_groups(self):
        change_group(self.org, 'peer', is_on=False)
        for rows in (None, []):
            with self.subTest(rows=rows):
                result, cycle = self.import_cycle(groups=rows, tokens=[{'category': 'peer'}])
                self.assertTrue(cycle.groups.filter(code='peer', kind='peer', collected=True).exists())
                with translation.override('en'):
                    self.assertEqual(str(cycle.tokens.get(category='peer').category_label), 'Peer Review')
                self.assertEqual(len(result['warnings']), 1 if rows is None else 0)
                self.assertNotIn('peer', [group.code for group in groups_for(self.org)])

    def test_invalid_cycle_group_warnings_identify_the_input_rows(self):
        with translation.override('en'):
            result, cycle = self.import_cycle(groups=[
                [], 5, None, {}, {'code': ''}, {'code': None}, {'code': []}, {'code': 'Has Space'},
                group_row(),
            ])
        self.assertEqual(result['warnings'], [
            'Reviewer group at index 0 must be an object',
            'Reviewer group at index 1 must be an object',
            'Reviewer group at index 2 must be an object',
            'Skipped reviewer group 3: invalid group data.',
            'Skipped reviewer group 4: invalid group data.',
            'Skipped reviewer group 5: invalid group data.',
            'Skipped reviewer group 6: invalid group data.',
            'Skipped reviewer group 7: invalid group data.',
        ])
        self.assertEqual(list(cycle.groups.values_list('code', flat=True)), ['self', 'customers'])

    def test_non_list_cycle_groups_use_the_existing_array_warning(self):
        with translation.override('en'):
            result, cycle = self.import_cycle(groups=None)
        self.assertEqual(result['warnings'], ["'groups' must be an array"])
