import uuid

from django.test import TestCase

from accounts.factories import RevieweeFactory
from reviews.factories import ReviewCycleFactory, ReviewerTokenFactory
from reviews.groups import BUILT_IN, OTHER, by_code, collected, collected_codes, forget_groups, groups_for
from reviews.models import CycleGroup, ReviewCycle, ReviewerGroup
from reviews.services import cycle_by_link


class CycleCopyTests(TestCase):
    def test_a_new_cycle_copies_the_groups_of_its_organization(self):
        cycle = ReviewCycleFactory()
        self.assertEqual(list(cycle.groups.values_list('code', 'kind', 'position', 'collected')),
                         [('self', 'self', 0, True), ('peer', 'peer', 1, True),
                          ('manager', 'manager', 2, True), ('direct_report', 'direct_report', 3, True)])
        self.assertEqual(len(set(cycle.groups.values_list('invitation_token', flat=True))), 4)

    def test_a_group_that_the_cycle_does_not_collect_keeps_its_link(self):
        cycle = ReviewCycleFactory(include_peer=False)
        self.assertEqual((cycle.include_peer, cycle.collects('peer')), (False, False))
        self.assertEqual(cycle.active_categories, ['self', 'manager', 'direct_report'])
        self.assertEqual(cycle.invitation_token_peer, cycle.groups.get(code='peer').invitation_token)

    def test_a_flag_set_on_a_saved_cycle_is_written_by_save(self):
        cycle = ReviewCycleFactory()
        cycle.include_manager = False
        cycle.save()
        self.assertFalse(ReviewCycle.objects.get(pk=cycle.pk).collects('manager'))

    def test_a_group_that_is_off_is_not_in_a_new_cycle(self):
        reviewee = RevieweeFactory()
        reviewee.organization.reviewer_groups.filter(code='peer').update(is_on=False)
        forget_groups(reviewee.organization)
        cycle = ReviewCycleFactory(reviewee=reviewee, include_peer=True)
        self.assertEqual(cycle.active_categories, ['self', 'manager', 'direct_report'])
        self.assertEqual((cycle.include_peer, cycle.get_invitation_token('peer')), (False, None))

    def test_a_change_of_the_settings_does_not_reach_a_cycle_that_exists(self):
        reviewee = RevieweeFactory()
        org = reviewee.organization
        ReviewerGroup.objects.create(organization=org, code='g1', name='Customers', kind=OTHER, colour='pink', position=4)
        forget_groups(org)
        cycle = ReviewCycleFactory(reviewee=reviewee)
        org.reviewer_groups.filter(code='manager').update(name='Boss', position=9)
        org.reviewer_groups.filter(code='peer').update(is_on=False)
        org.reviewer_groups.filter(code='g1').delete()
        groups = groups_for(ReviewCycle.objects.get(pk=cycle.pk))
        self.assertEqual([g.code for g in groups], ['self', 'peer', 'manager', 'direct_report', 'g1'])
        self.assertEqual(str(by_code(groups)['manager'].text('review')), 'Manager Review')
        self.assertEqual((by_code(groups)['g1'].name, by_code(groups)['g1'].kind), ('Customers', OTHER))

    def test_the_groups_of_a_cycle_cost_no_query_after_create_or_prefetch(self):
        made = ReviewCycleFactory()
        with self.assertNumQueries(0):
            groups_for(made), made.collects('peer')
        fetched = list(ReviewCycle.objects.prefetch_related('groups'))
        with self.assertNumQueries(0):
            [collected(cycle) for cycle in fetched]

    def test_a_deferred_field_keeps_groups_and_pending_flags_until_a_full_refresh(self):
        made = ReviewCycleFactory()
        cycle = ReviewCycle.objects.defer('status').prefetch_related('groups').get(pk=made.pk)
        with self.assertNumQueries(0):
            self.assertEqual(groups_for(cycle), groups_for(made))
        cycle.include_peer = False

        with self.assertNumQueries(1):
            self.assertEqual(cycle.status, 'active')
        with self.assertNumQueries(0):
            self.assertEqual(groups_for(cycle), groups_for(made))
            self.assertFalse(cycle.collects('peer'))
        cycle.save()
        self.assertFalse(cycle.groups.get(code='peer').collected)

        cycle.include_peer = True
        cycle.refresh_from_db()
        with self.assertNumQueries(1):
            self.assertEqual(groups_for(cycle), groups_for(made))
            self.assertFalse(cycle.collects('peer'))

    def test_a_cycle_that_is_not_saved_has_the_built_in_groups_and_its_flags(self):
        self.assertEqual(groups_for(ReviewCycle()), BUILT_IN)
        self.assertEqual(ReviewCycle(include_peer=False).active_categories, ['self', 'manager', 'direct_report'])

    def test_a_token_of_a_group_the_cycle_does_not_have_is_its_own_label(self):
        token = ReviewerTokenFactory(cycle=ReviewCycleFactory(), category='customer')
        self.assertEqual((token.group, token.category_label), (None, 'customer'))

    def test_the_flags_of_a_form(self):
        self.assertEqual(collected_codes(BUILT_IN, {'include_peer': False}), ['self', 'manager', 'direct_report'])


class LinkTests(TestCase):
    def test_a_link_gives_its_cycle_and_group_in_one_query(self):
        cycle = ReviewCycleFactory()
        link = cycle.get_invitation_token('peer')
        with self.assertNumQueries(1):
            found, group = cycle_by_link(link)
        self.assertEqual((found.pk, group.code), (cycle.pk, 'peer'))

    def test_an_unknown_link_and_the_link_of_a_completed_cycle_give_nothing(self):
        done = ReviewCycleFactory(status='completed')
        self.assertIsNone(cycle_by_link(uuid.uuid4()))
        self.assertIsNone(cycle_by_link(done.get_invitation_token('peer')))
