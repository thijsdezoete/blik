"""
Tests for `derive_reviewers` — the org-chart → four-reviewer-bucket mapper
used by Phase 2 of the org chart feature.

Rules under test (from the plan):

    self           = {P}
    managers(P)    = ⋃ over T where P is MEMBER  → managers(T)
    peers(P)       = (⋃ over T where P is MEMBER  → members(T) \\ {P})
                   ∪ (⋃ over T where P is MANAGER → managers(T) \\ {P})
    direct_reports = ⋃ over T where P is MANAGER → members(T)

    Dedup priority: self > manager > direct_report > peer.
"""
from django.test import TestCase

from accounts.factories import (
    RevieweeFactory,
    OrgUnitFactory,
    OrgUnitMembershipFactory,
)
from core.factories import OrganizationFactory
from accounts.models import Reviewee
from reviews.groups import groups_for
from reviews.services import chart_reviewer_counts, derive_reviewers


class DeriveReviewersTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory()

    def _make_reviewee(self, name):
        return RevieweeFactory(organization=self.org, name=name)

    def _add(self, unit, reviewee, row, col):
        return OrgUnitMembershipFactory(
            unit=unit, reviewee=reviewee, row=row, col=col)

    def _uuids(self, people):
        return sorted(str(p.uuid) for p in people)

    def test_solo_reviewee_not_in_any_unit(self):
        alice = self._make_reviewee('Alice')
        result = derive_reviewers(alice)
        self.assertEqual([p.uuid for p in result['self']], [alice.uuid])
        self.assertEqual(result['manager'], [])
        self.assertEqual(result['peer'], [])
        self.assertEqual(result['direct_report'], [])

    def test_simple_pyramid(self):
        """Two managers on top, two members below."""
        ceo = self._make_reviewee('CEO')
        cfo = self._make_reviewee('CFO')
        alice = self._make_reviewee('Alice')
        bob = self._make_reviewee('Bob')

        unit = OrgUnitFactory(organization=self.org, name='Leadership')
        self._add(unit, ceo, row=0, col=0)
        self._add(unit, cfo, row=0, col=1)
        self._add(unit, alice, row=1, col=0)
        self._add(unit, bob, row=1, col=1)

        # From a member's perspective
        result = derive_reviewers(alice)
        self.assertEqual(self._uuids(result['manager']),
                         self._uuids([ceo, cfo]))
        self.assertEqual(self._uuids(result['peer']),
                         self._uuids([bob]))
        self.assertEqual(result['direct_report'], [])

        # From a manager's perspective
        result = derive_reviewers(ceo)
        self.assertEqual(self._uuids(result['direct_report']),
                         self._uuids([alice, bob]))
        self.assertEqual(self._uuids(result['peer']),
                         self._uuids([cfo]))
        self.assertEqual(result['manager'], [])

    def test_multi_unit_membership(self):
        """A person in two units sees both sets of relationships."""
        ceo = self._make_reviewee('CEO')
        cfo = self._make_reviewee('CFO')
        vp_eng = self._make_reviewee('VP Eng')
        vp_sales = self._make_reviewee('VP Sales')
        alice = self._make_reviewee('Alice')
        bob = self._make_reviewee('Bob')

        leadership = OrgUnitFactory(organization=self.org, name='Leadership')
        self._add(leadership, ceo, row=0, col=0)
        self._add(leadership, cfo, row=0, col=1)
        self._add(leadership, vp_eng, row=1, col=0)
        self._add(leadership, vp_sales, row=1, col=1)

        engineering = OrgUnitFactory(organization=self.org, name='Engineering')
        self._add(engineering, vp_eng, row=0, col=0)
        self._add(engineering, alice, row=1, col=0)
        self._add(engineering, bob, row=1, col=1)

        # VP Eng is a member of Leadership AND manager of Engineering.
        result = derive_reviewers(vp_eng)
        # Managers: those above in Leadership
        self.assertEqual(self._uuids(result['manager']),
                         self._uuids([ceo, cfo]))
        # Peers: fellow member of Leadership
        self.assertEqual(self._uuids(result['peer']),
                         self._uuids([vp_sales]))
        # Direct reports: members of Engineering
        self.assertEqual(self._uuids(result['direct_report']),
                         self._uuids([alice, bob]))

    def test_co_managers_are_peers(self):
        """Two co-managers of the same unit see each other as peers."""
        a = self._make_reviewee('A')
        b = self._make_reviewee('B')
        c = self._make_reviewee('C')
        t = OrgUnitFactory(organization=self.org, name='T')
        self._add(t, a, row=0, col=0)
        self._add(t, b, row=0, col=1)
        self._add(t, c, row=1, col=0)

        result = derive_reviewers(a)
        self.assertEqual(self._uuids(result['peer']), self._uuids([b]))
        self.assertEqual(self._uuids(result['direct_report']),
                         self._uuids([c]))
        self.assertEqual(result['manager'], [])

    def test_dedup_priority_manager_over_peer(self):
        """
        If X is a manager of P via one unit AND a peer of P via another,
        X should end up only under `manager` (higher priority).
        """
        x = self._make_reviewee('X')
        p = self._make_reviewee('P')

        # Unit1: X is manager of P (P is member, X is manager).
        t1 = OrgUnitFactory(organization=self.org, name='T1')
        self._add(t1, x, row=0, col=0)
        self._add(t1, p, row=1, col=0)

        # Unit2: X and P are both members → would normally be peers.
        t2 = OrgUnitFactory(organization=self.org, name='T2')
        # Give t2 a manager so it's a complete pyramid (not required but realistic)
        owner = self._make_reviewee('Owner')
        self._add(t2, owner, row=0, col=0)
        self._add(t2, x, row=1, col=0)
        self._add(t2, p, row=1, col=1)

        result = derive_reviewers(p)
        manager_uuids = {r.uuid for r in result['manager']}
        peer_uuids = {r.uuid for r in result['peer']}
        self.assertIn(x.uuid, manager_uuids)
        self.assertNotIn(x.uuid, peer_uuids)

    def test_dedup_priority_direct_report_over_peer(self):
        """
        If Y reports to P via OrgUnit A AND Y is a co-member-peer of P in OrgUnit B,
        Y should only appear under `direct_report`.
        """
        p = self._make_reviewee('P')
        y = self._make_reviewee('Y')

        t_a = OrgUnitFactory(organization=self.org, name='A')
        self._add(t_a, p, row=0, col=0)
        self._add(t_a, y, row=1, col=0)

        t_b = OrgUnitFactory(organization=self.org, name='B')
        boss = self._make_reviewee('Boss')
        self._add(t_b, boss, row=0, col=0)
        self._add(t_b, p, row=1, col=0)
        self._add(t_b, y, row=1, col=1)

        result = derive_reviewers(p)
        dr_uuids = {r.uuid for r in result['direct_report']}
        peer_uuids = {r.uuid for r in result['peer']}
        self.assertIn(y.uuid, dr_uuids)
        self.assertNotIn(y.uuid, peer_uuids)

    def test_self_always_contains_only_the_reviewee(self):
        a = self._make_reviewee('A')
        b = self._make_reviewee('B')
        t = OrgUnitFactory(organization=self.org)
        self._add(t, a, row=0, col=0)
        self._add(t, b, row=1, col=0)

        result = derive_reviewers(a)
        self.assertEqual([p.uuid for p in result['self']], [a.uuid])

    def test_ordering_is_alphabetical_by_name(self):
        p = self._make_reviewee('P')
        zara = self._make_reviewee('Zara')
        alice = self._make_reviewee('Alice')
        marie = self._make_reviewee('Marie')

        t = OrgUnitFactory(organization=self.org)
        self._add(t, p, row=0, col=0)
        self._add(t, zara, row=1, col=0)
        self._add(t, alice, row=1, col=1)
        self._add(t, marie, row=1, col=2)

        result = derive_reviewers(p)
        names = [r.name for r in result['direct_report']]
        self.assertEqual(names, ['Alice', 'Marie', 'Zara'])

    def test_deactivated_people_are_in_no_bucket(self):
        """A person who left keeps the place in the chart, but reviews nobody."""
        p = self._make_reviewee('P')
        boss, peer, report = (RevieweeFactory(organization=self.org, name=name, is_active=False)
                              for name in ('Boss', 'Peer', 'Report'))
        above = OrgUnitFactory(organization=self.org, name='Above')
        self._add(above, boss, row=0, col=0)
        self._add(above, p, row=1, col=0)
        self._add(above, peer, row=1, col=1)
        below = OrgUnitFactory(organization=self.org, name='Below')
        self._add(below, p, row=0, col=0)
        self._add(below, report, row=1, col=0)

        result = derive_reviewers(p)
        self.assertEqual((result['manager'], result['peer'], result['direct_report']), ([], [], []))


class DeriveReviewersDepthTests(TestCase):
    """Director > Lead > (Senior, Engineer); Senior > Junior."""

    def setUp(self):
        self.org = OrganizationFactory()
        people = self.people = {n: RevieweeFactory(organization=self.org, name=n)
                                for n in ('Director', 'Lead', 'Senior', 'Engineer', 'Junior')}
        self.director = people['Director']
        for manager, members in (('Director', ['Lead']), ('Lead', ['Senior', 'Engineer']),
                                 ('Senior', ['Junior'])):
            unit = OrgUnitFactory(organization=self.org, name=manager)
            OrgUnitMembershipFactory(unit=unit, reviewee=people[manager], row=0, col=0)
            for col, member in enumerate(members):
                OrgUnitMembershipFactory(unit=unit, reviewee=people[member], row=1, col=col)

    def reports(self, depth, managers_only):
        self.org.chart_depth, self.org.chart_managers_only = depth, managers_only
        self.org.save()
        return [p.name for p in derive_reviewers(self.director)['direct_report']]

    def test_one_level_is_the_own_team(self):
        self.assertEqual(self.reports(1, True), ['Lead'])
        self.assertEqual(self.reports(1, False), ['Lead'])

    def test_entire_teams_stop_at_the_depth(self):
        self.assertEqual(self.reports(2, False), ['Engineer', 'Lead', 'Senior'])

    def test_only_managers_below_the_first_level(self):
        self.assertEqual(self.reports(2, True), ['Lead', 'Senior'])
        # Junior manages nobody, so all the way down adds nobody.
        self.assertEqual(self.reports(None, True), ['Lead', 'Senior'])

    def test_all_the_way_down(self):
        self.assertEqual(self.reports(None, False), ['Engineer', 'Junior', 'Lead', 'Senior'])

    def test_the_team_of_a_deactivated_lead_stays_below_the_director(self):
        lead = self.people['Lead']
        lead.is_active = False
        lead.save()
        self.assertEqual(self.reports(2, False), ['Engineer', 'Senior'])

    def test_a_chart_that_loops_ends(self):
        # The director reports to the junior: a loop.
        junior_unit = OrgUnitFactory(organization=self.org, name='Junior')
        junior = self.people['Junior']
        OrgUnitMembershipFactory(unit=junior_unit, reviewee=junior, row=0, col=0)
        OrgUnitMembershipFactory(unit=junior_unit, reviewee=self.director, row=1, col=0)
        # The junior is now the director's manager, and a manager is not also a report.
        self.assertEqual(self.reports(None, False), ['Engineer', 'Lead', 'Senior'])


class ChartSettingsFormTests(TestCase):
    def setUp(self):
        from django.contrib.auth.models import User
        from accounts.factories import UserProfileFactory
        from accounts.permissions import assign_organization_admin
        self.org = OrganizationFactory()
        admin = User.objects.create_user(username='chart_admin', password='pw')
        UserProfileFactory(user=admin, organization=self.org)
        assign_organization_admin(admin)
        self.client.force_login(admin)

    def post(self, **data):
        from django.urls import reverse
        self.client.post(reverse('settings'), {'section': 'chart', **data})
        self.org.refresh_from_db()
        return self.org.chart_depth, self.org.chart_managers_only

    def test_default_is_one_level_and_only_managers(self):
        self.assertEqual((self.org.chart_depth, self.org.chart_managers_only), (1, True))

    def test_levels_and_teams_are_saved(self):
        self.assertEqual(self.post(chart_depth='3', chart_who='teams'), (3, False))

    def test_all_the_way_down_is_saved_as_no_limit(self):
        # A disabled number input is not sent at all.
        self.assertEqual(self.post(chart_depth_all='on', chart_who='managers'), (None, True))

    def test_a_wrong_number_changes_nothing(self):
        self.assertEqual(self.post(chart_depth='0', chart_who='teams'), (1, True))


class ChartReviewerCountsTests(TestCase):
    """`chart_reviewer_counts` reads the chart a second time, for numbers: it must agree with `derive_reviewers`."""

    def setUp(self):
        self.org = OrganizationFactory()
        people = {name: RevieweeFactory(organization=self.org, name=name) for name in (
            'ceo', 'coo', 'dir_a', 'dir_b', 'lead', 'ann', 'bob', 'cara', 'dan', 'eve', 'yan', 'zed')}
        # ann is deactivated and leads nobody; lead is deactivated and has a team below
        for name in ('ann', 'lead'):
            people[name].is_active = False
            people[name].save()
        # managers in row 0, members below; dir_a leads two units, bob is in two, cara leads the ceo (a loop),
        # yan is alone in a unit and zed is in none
        for managers, members in (
            (['ceo', 'coo'], ['dir_a', 'dir_b']),
            (['dir_a'], ['lead', 'ann', 'bob']),
            (['lead'], ['cara', 'dan']),
            (['dir_b', 'dir_a'], ['bob', 'eve']),
            (['cara'], ['ceo']),
            ([], ['yan']),
        ):
            unit = OrgUnitFactory(organization=self.org)
            for col, name in enumerate(managers):
                OrgUnitMembershipFactory(unit=unit, reviewee=people[name], row=0, col=col)
            for col, name in enumerate(members):
                OrgUnitMembershipFactory(unit=unit, reviewee=people[name], row=1, col=col)

    def test_the_numbers_are_those_of_derive_reviewers_for_every_depth(self):
        for depth in (1, 2, 3, None):
            for managers_only in (True, False):
                self.org.chart_depth, self.org.chart_managers_only = depth, managers_only
                self.org.save()
                expected = {}
                for person in Reviewee.objects.filter(organization=self.org):
                    buckets = derive_reviewers(person)
                    numbers = {c: len(buckets[c]) for c in ('manager', 'peer', 'direct_report')}
                    if any(numbers.values()):
                        expected[person.id] = numbers
                everyone = list(Reviewee.objects.filter(organization=self.org).values_list('id', flat=True))
                groups_for(self.org)    # a request reads the groups of its organization once
                with self.subTest(depth=depth, managers_only=managers_only):
                    with self.assertNumQueries(1):
                        counts = chart_reviewer_counts(self.org, everyone)
                    self.assertEqual(counts, expected)
                    self.assertGreater(len(expected), 8)
