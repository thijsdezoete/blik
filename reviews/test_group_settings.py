from unittest.mock import patch

from django.conf import settings
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils.translation import override

from accounts.factories import RevieweeFactory
from accounts.models import ReviewSetup, SetupReviewer
from core.factories import OrganizationFactory
from core.models import Organization
from reviews.factories import ReviewCycleFactory
from reviews.group_settings import GroupError, add_group, change_group, delete_group, free_colours, reorder_groups
from reviews.groups import BUILT_IN, DIRECT_REPORT, MANAGER, OTHER, PEER, by_code, groups_for
from reviews.models import CycleGroup, ReviewCycle, ReviewerGroup


class GroupSettingsTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory()

    def add(self, name='Customers', kind=OTHER):
        return add_group(self.org, name, kind, free_colours(self.org)[0])

    def assert_refused(self, function, *args, **kwargs):
        models = (ReviewerGroup, SetupReviewer, CycleGroup)
        before = [list(model.objects.order_by('pk').values()) for model in models]
        with self.assertRaises(GroupError):
            function(*args, **kwargs)
        self.assertEqual([list(model.objects.order_by('pk').values()) for model in models], before)

    def test_add_strips_the_name_and_puts_an_enabled_group_last(self):
        row = self.add(' Customers ')
        row.refresh_from_db()
        self.assertEqual((row.name, row.kind, row.position, row.is_on), ('Customers', OTHER, 4, True))
        self.assertRegex(row.code, r'^g[0-9a-f]{6}$')

    def test_add_refuses_empty_and_long_names(self):
        for name in ('', '   ', 'C' * 41):
            with self.subTest(name=name):
                self.assert_refused(add_group, self.org, name, OTHER, 'berry')
        self.assertEqual(self.add(' C' + 'c' * 39 + ' ').name, 'C' + 'c' * 39)

    def test_add_refuses_names_of_enabled_groups_and_unnamed_built_ins(self):
        self.add()
        for name in ('customers', ' peers '):
            with self.subTest(name=name):
                self.assert_refused(add_group, self.org, name, OTHER, 'olive')

    def test_add_refuses_used_and_unknown_colours(self):
        for colour in ('green', 'nope'):
            with self.subTest(colour=colour):
                self.assert_refused(add_group, self.org, 'Customers', OTHER, colour)

    def test_add_refuses_self_assessment_names_in_every_language(self):
        for language, _ in settings.LANGUAGES:
            with override(language):
                names = [str(BUILT_IN[0].label), str(BUILT_IN[0].text('short')),
                         str(BUILT_IN[0].text('review'))]
            for name in names:
                with self.subTest(language=language, name=name), override('en'):
                    with self.assertRaisesMessage(GroupError, 'A group with this name exists already.'):
                        add_group(OrganizationFactory(), f' {name.upper()} ', OTHER, 'berry')

    def test_change_refuses_self_assessment_names_in_every_language(self):
        row = self.add()
        for language, _ in settings.LANGUAGES:
            with override(language):
                names = [str(BUILT_IN[0].label), str(BUILT_IN[0].text('short')),
                         str(BUILT_IN[0].text('review'))]
            for name in names:
                with self.subTest(language=language, name=name), override('en'):
                    with self.assertRaisesMessage(GroupError, 'A group with this name exists already.'):
                        change_group(self.org, row.code, name=f' {name.upper()} ')

    def test_add_refuses_unknown_and_self_kinds(self):
        for kind in ('self', 'boss'):
            with self.subTest(kind=kind):
                self.assert_refused(add_group, self.org, 'Customers', kind, 'berry')

    def test_add_limit_is_eight_enabled_groups(self):
        rows = [self.add(f'Customers {index}') for index in range(5)]
        self.assert_refused(add_group, self.org, 'Project leads', OTHER, 'berry')
        change_group(self.org, rows[0].code, is_on=False)
        row = self.add('Project leads')
        self.assertEqual((row.position, row.is_on), (9, True))
        self.assertEqual(self.org.reviewer_groups.filter(is_on=True).count(), 8)

    def test_built_in_rename_and_reset_keep_its_kind(self):
        groups_for(self.org)
        change_group(self.org, 'manager', name=' Line manager ')
        manager = by_code(groups_for(self.org))['manager']
        self.assertEqual((manager.name, manager.kind), ('Line manager', MANAGER))
        change_group(self.org, 'manager', name='')
        manager = by_code(groups_for(self.org))['manager']
        self.assertEqual((str(manager.label), manager.kind), ('Manager', MANAGER))

    def test_built_in_kind_change_and_deletion_are_refused(self):
        self.assert_refused(change_group, self.org, 'manager', kind=PEER)
        self.assert_refused(delete_group, self.org, 'peer')

    def test_added_group_can_change_kind_and_become_exempt(self):
        row = self.add()
        change_group(self.org, row.code, kind=MANAGER)
        self.assertTrue(by_code(groups_for(self.org))[row.code].exempt)
        self.assertEqual(self.org.reviewer_groups.get(pk=row.pk).kind, MANAGER)

    def test_last_enabled_group_cannot_be_switched_off(self):
        change_group(self.org, 'peer', is_on=False)
        change_group(self.org, 'manager', is_on=False)
        self.assert_refused(change_group, self.org, 'direct_report', is_on=False)

    def test_enabling_replaces_a_taken_colour_with_the_first_free_colour(self):
        row = self.add()
        change_group(self.org, row.code, is_on=False)
        other = self.add('Project leads')
        self.assertEqual(other.colour, row.colour)
        first_free = free_colours(self.org)[0]
        changed = change_group(self.org, row.code, is_on=True)
        self.assertEqual((changed.is_on, changed.colour), (True, first_free))

    def test_enabling_a_group_with_a_taken_name_is_refused(self):
        row = self.add()
        change_group(self.org, row.code, is_on=False)
        self.add('customers')
        self.assert_refused(change_group, self.org, row.code, is_on=True)

    def test_delete_removes_only_its_organizations_saved_reviewers_with_this_code(self):
        row = self.add()
        setup = ReviewSetup.objects.create(reviewee=RevieweeFactory(organization=self.org))
        removed = SetupReviewer.objects.create(setup=setup, category=row.code, email='customer@acme.example')
        kept = SetupReviewer.objects.create(setup=setup, category=PEER, email='peer@acme.example')
        other_setup = ReviewSetup.objects.create(reviewee=RevieweeFactory())
        other = SetupReviewer.objects.create(setup=other_setup, category=row.code, email='other@acme.example')
        delete_group(self.org, row.code)
        self.assertFalse(ReviewerGroup.objects.filter(pk=row.pk).exists())
        self.assertFalse(SetupReviewer.objects.filter(pk=removed.pk).exists())
        self.assertEqual(set(SetupReviewer.objects.values_list('pk', flat=True)), {kept.pk, other.pk})

    def test_delete_preserves_the_cycle_copy_and_reserves_its_code(self):
        row = self.add()
        cycle = ReviewCycleFactory(reviewee=RevieweeFactory(organization=self.org))
        delete_group(self.org, row.code)
        copied = by_code(groups_for(ReviewCycle.objects.get(pk=cycle.pk)))[row.code]
        self.assertEqual((copied.name, copied.kind, copied.colour), ('Customers', OTHER, row.colour))
        change_group(self.org, 'peer', is_on=False)

        def choose_code(taken):
            self.assertEqual(set(taken), {'self', 'peer', 'manager', 'direct_report', row.code})
            return 'gabcdef'

        with patch('reviews.group_settings.new_code', side_effect=choose_code):
            added = self.add('Project leads')
        self.assertEqual(added.code, 'gabcdef')

    def test_reorder_changes_the_order_seen_by_groups_for(self):
        groups_for(self.org)
        reorder_groups(self.org, ['direct_report', 'peer', 'manager'])
        self.assertEqual([group.code for group in groups_for(self.org)],
                         ['self', 'direct_report', 'peer', 'manager'])
        self.assertEqual(list(self.org.reviewer_groups.values_list('position', flat=True)), [1, 2, 3])

    def test_reorder_refuses_missing_duplicate_and_unknown_codes(self):
        for codes in (['peer', 'manager'], ['peer', 'peer', 'manager'], ['peer', 'manager', 'unknown']):
            with self.subTest(codes=codes):
                self.assert_refused(reorder_groups, self.org, codes)

    def test_every_write_refreshes_groups_on_the_same_prefetched_organization(self):
        self.org = Organization.objects.prefetch_related('reviewer_groups').get(pk=self.org.pk)
        groups_for(self.org)
        row = add_group(self.org, 'Customers', OTHER, 'berry')
        self.assertIn(row.code, by_code(groups_for(self.org)))
        change_group(self.org, row.code, name='Project leads')
        self.assertEqual(by_code(groups_for(self.org))[row.code].name, 'Project leads')
        reorder_groups(self.org, [row.code, 'peer', 'manager', 'direct_report'])
        self.assertEqual(groups_for(self.org)[1].code, row.code)
        delete_group(self.org, row.code)
        self.assertNotIn(row.code, by_code(groups_for(self.org)))

    def test_free_colours_excludes_only_enabled_groups_and_can_leave_out_a_code(self):
        self.assertEqual(free_colours(self.org), ['berry', 'olive', 'purple', 'brown', 'sky'])
        self.assertEqual(free_colours(self.org, but='peer'), ['green', 'berry', 'olive', 'purple', 'brown', 'sky'])
        change_group(self.org, 'manager', is_on=False)
        self.assertEqual(free_colours(self.org), ['amber', 'berry', 'olive', 'purple', 'brown', 'sky'])

    def test_built_in_labels_are_compared_in_every_language(self):
        labels = {'peers', 'kolleg:innen'}
        for language, language_name in settings.LANGUAGES:
            with override(language):
                labels.update(str(group.label).casefold() for group in BUILT_IN if not group.is_self)
        groups_for(self.org)
        with override('de'):
            for label in sorted(labels):
                with self.subTest(label=label):
                    org = OrganizationFactory()
                    self.assert_refused(add_group, org, label, OTHER, 'berry')

    def test_change_refuses_invalid_names_kinds_and_colours_without_partial_changes(self):
        row = self.add()
        for changes in ({'name': ''}, {'name': ' '}, {'name': 'C' * 41}, {'name': 'peers'},
                        {'name': 'Project leads', 'kind': 'self'}, {'kind': 'boss'},
                        {'name': 'Project leads', 'colour': 'green'}, {'colour': 'nope'}):
            with self.subTest(changes=changes):
                self.assert_refused(change_group, self.org, row.code, **changes)
        self.assert_refused(change_group, self.org, 'manager', name='C' * 41)

    def test_change_none_leaves_fields_unchanged(self):
        row = self.add()
        changed = change_group(self.org, row.code, name=None, kind=None, colour=None, is_on=None)
        self.assertEqual((changed.name, changed.kind, changed.colour, changed.is_on),
                         ('Customers', OTHER, 'berry', True))

    def test_change_accepts_a_new_name_kind_and_free_colour(self):
        row = self.add()
        changed = change_group(self.org, row.code, name=' Project leads ', kind=DIRECT_REPORT, colour='olive')
        self.assertEqual((changed.name, changed.kind, changed.colour), ('Project leads', DIRECT_REPORT, 'olive'))

    def test_resetting_a_built_in_name_cannot_duplicate_an_enabled_name(self):
        change_group(self.org, 'manager', name='Line manager')
        self.add('Manager')
        self.assert_refused(change_group, self.org, 'manager', name='')

    def test_disabled_groups_can_hold_duplicate_names(self):
        row = self.add()
        change_group(self.org, row.code, is_on=False)
        changed = change_group(self.org, row.code, name='peers')
        self.assertEqual((changed.name, changed.is_on), ('peers', False))
        self.assert_refused(change_group, self.org, row.code, is_on=True)
        self.assertTrue(change_group(self.org, row.code, name='Project leads', is_on=True).is_on)

    def test_enabling_cannot_exceed_eight_but_an_enabled_group_can_stay_on(self):
        row = self.add()
        change_group(self.org, row.code, is_on=False)
        for index in range(5):
            self.add(f'Project leads {index}')
        self.assert_refused(change_group, self.org, row.code, is_on=True)
        self.assertTrue(change_group(self.org, 'peer', is_on=True).is_on)

    def test_last_enabled_added_group_cannot_be_deleted(self):
        row = self.add()
        for code in ('peer', 'manager', 'direct_report'):
            change_group(self.org, code, is_on=False)
        self.assert_refused(delete_group, self.org, row.code)

    def test_disabled_group_can_be_deleted_when_only_one_group_is_on(self):
        row = self.add()
        for code in (row.code, 'peer', 'manager'):
            change_group(self.org, code, is_on=False)
        delete_group(self.org, row.code)
        self.assertFalse(ReviewerGroup.objects.filter(pk=row.pk).exists())

    def test_reorder_must_include_disabled_groups(self):
        change_group(self.org, 'peer', is_on=False)
        self.assert_refused(reorder_groups, self.org, ['manager', 'direct_report'])
        reorder_groups(self.org, ['manager', 'direct_report', 'peer'])
        change_group(self.org, 'peer', is_on=True)
        self.assertEqual([group.code for group in groups_for(self.org)],
                         ['self', 'manager', 'direct_report', 'peer'])

    def test_unknown_codes_and_codes_from_another_organization_do_not_find_a_row(self):
        other_org = OrganizationFactory()
        row = add_group(other_org, 'Customers', OTHER, 'berry')
        for code in ('unknown', row.code):
            for function in (change_group, delete_group):
                with self.subTest(code=code, function=function.__name__):
                    with self.assertRaises(ReviewerGroup.DoesNotExist):
                        function(self.org, code)
        self.assertTrue(ReviewerGroup.objects.filter(pk=row.pk).exists())

    def test_names_and_colours_are_scoped_to_the_organization(self):
        other_org = OrganizationFactory()
        add_group(other_org, 'Customers', OTHER, 'berry')
        self.assertEqual(self.add().colour, 'berry')

    def test_add_uses_the_highest_position_even_when_that_group_is_off(self):
        self.org.reviewer_groups.filter(code='peer').update(position=10, is_on=False)
        self.assertEqual(self.add().position, 11)

    def test_add_initializes_missing_built_in_rows(self):
        self.org.reviewer_groups.all().delete()
        groups_for(self.org)
        row = add_group(self.org, 'Customers', OTHER, 'berry')
        self.assertEqual(row.position, 4)
        self.assertEqual([group.code for group in groups_for(self.org)],
                         ['self', 'peer', 'manager', 'direct_report', row.code])
        self.assertEqual(list(self.org.reviewer_groups.exclude(pk=row.pk)
                              .values_list('code', 'kind', 'name', 'colour', 'position', 'is_on')),
                         [('peer', PEER, '', 'green', 1, True),
                          ('manager', MANAGER, '', 'amber', 2, True),
                          ('direct_report', DIRECT_REPORT, '', 'blue', 3, True)])

    def test_change_initializes_missing_built_in_rows(self):
        self.org.reviewer_groups.all().delete()
        groups_for(self.org)
        row = change_group(self.org, 'manager', name='Line manager')
        self.assertEqual((row.name, row.kind, row.position), ('Line manager', MANAGER, 2))
        self.assertEqual(by_code(groups_for(self.org))['manager'].name, 'Line manager')
        self.assertEqual(self.org.reviewer_groups.count(), 3)

    def test_reorder_initializes_missing_built_in_rows(self):
        self.org.reviewer_groups.all().delete()
        groups_for(self.org)
        reorder_groups(self.org, ['direct_report', 'peer', 'manager'])
        self.assertEqual([group.code for group in groups_for(self.org)],
                         ['self', 'direct_report', 'peer', 'manager'])
        self.assertEqual(list(self.org.reviewer_groups.values_list('code', 'position')),
                         [('direct_report', 1), ('peer', 2), ('manager', 3)])

    def test_delete_still_protects_built_ins_when_their_rows_are_missing(self):
        self.org.reviewer_groups.all().delete()
        self.assert_refused(delete_group, self.org, 'peer')

    def test_free_colours_uses_built_ins_without_creating_missing_rows(self):
        self.org.reviewer_groups.all().delete()
        self.assertEqual(free_colours(self.org), ['berry', 'olive', 'purple', 'brown', 'sky'])
        self.assertEqual(free_colours(self.org, but='peer'), ['green', 'berry', 'olive', 'purple', 'brown', 'sky'])
        self.assertFalse(self.org.reviewer_groups.exists())

    def test_change_checks_other_languages_when_renaming_enabling_and_resetting(self):
        row = self.add()
        with override('de'):
            self.assert_refused(change_group, self.org, row.code, name='peers')
            change_group(self.org, row.code, is_on=False, name='peers')
            self.assert_refused(change_group, self.org, row.code, is_on=True)
            change_group(self.org, 'manager', name='Line manager')
            self.add('Manager')
            self.assert_refused(change_group, self.org, 'manager', name='')

    def test_add_reserves_codes_left_out_of_its_organizations_saved_lists(self):
        row = self.add()
        setup = ReviewSetup.objects.create(
            reviewee=RevieweeFactory(organization=self.org), left_out=[row.code])
        ReviewSetup.objects.create(reviewee=RevieweeFactory(), left_out=['g123456'])
        delete_group(self.org, row.code)
        self.assertFalse(CycleGroup.objects.filter(code=row.code).exists())

        def choose_code(taken):
            self.assertEqual(set(taken), {'peer', 'manager', 'direct_report', row.code})
            return 'gabcdef'

        with patch('reviews.group_settings.new_code', side_effect=choose_code):
            added = self.add('Project leads')
        setup.refresh_from_db()
        self.assertEqual(setup.left_out, [row.code])
        self.assertTrue(setup.collects(added.code))

    def test_free_colours_only_reads_without_a_lock_or_transaction(self):
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(free_colours(self.org), ['berry', 'olive', 'purple', 'brown', 'sky'])
        self.assertEqual(len(queries), 1)
        self.assertTrue(queries[0]['sql'].startswith('SELECT'))
        self.assertNotIn('FOR UPDATE', queries[0]['sql'])

    def test_free_colours_preserves_group_caches(self):
        self.org = Organization.objects.prefetch_related('reviewer_groups').get(pk=self.org.pk)
        cached_groups = groups_for(self.org)
        free_colours(self.org)
        with self.assertNumQueries(0):
            self.assertIs(groups_for(self.org), cached_groups)
            self.assertEqual(len(self.org.reviewer_groups.all()), 3)

    def test_all_name_length_errors_use_the_same_message(self):
        row = self.add()
        message = 'A group name must have 1 to 40 characters.'
        with override('en'):
            for name in ('', 'C' * 41):
                with self.subTest(name=name):
                    with self.assertRaisesMessage(GroupError, message):
                        add_group(self.org, name, OTHER, 'olive')
                    with self.assertRaisesMessage(GroupError, message):
                        change_group(self.org, row.code, name=name)
            with self.assertRaisesMessage(GroupError, message):
                change_group(self.org, 'manager', name='C' * 41)
