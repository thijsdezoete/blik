from django.test import TestCase

from core.factories import OrganizationFactory
from core.models import Organization
from reviews.groups import BUILT_IN, MANAGER, OTHER, by_code, chart_group, forget_groups, groups_for
from reviews.models import ReviewerGroup


class OrganizationGroupTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory()

    def test_a_new_organization_has_the_three_built_in_groups(self):
        rows = list(self.org.reviewer_groups.values_list('code', 'kind', 'colour', 'position', 'is_on', 'name'))
        self.assertEqual(rows, [('peer', 'peer', 'green', 1, True, ''), ('manager', 'manager', 'amber', 2, True, ''),
                                ('direct_report', 'direct_report', 'blue', 3, True, '')])

    def test_its_groups_are_self_and_the_rows_with_the_wordings_of_today(self):
        groups = groups_for(self.org)
        self.assertEqual([g.code for g in groups], ['self', 'peer', 'manager', 'direct_report'])
        self.assertEqual(str(by_code(groups)['peer'].text('review')), 'Peer Review')
        self.assertEqual(by_code(groups)['peer'].count_text(3), '3 peers')

    def test_a_group_that_is_off_is_left_out_and_the_position_gives_the_order(self):
        self.org.reviewer_groups.filter(code='peer').update(is_on=False)
        self.org.reviewer_groups.filter(code='direct_report').update(position=0)
        forget_groups(self.org)
        self.assertEqual([g.code for g in groups_for(self.org)], ['self', 'direct_report', 'manager'])

    def test_an_added_group_has_one_name_and_the_rules_of_its_kind(self):
        ReviewerGroup.objects.create(organization=self.org, code='g1', name='Customers', kind=OTHER, colour='pink', position=4)
        ReviewerGroup.objects.create(organization=self.org, code='g2', name='Leads', kind=MANAGER, colour='teal', position=5)
        forget_groups(self.org)
        groups = groups_for(self.org)
        customers, leads = by_code(groups)['g1'], by_code(groups)['g2']
        self.assertEqual(str(customers.text('short')), 'Customers')
        self.assertEqual(customers.count_text(3), 'Customers: 3')
        self.assertEqual((customers.exempt, customers.min_valid), (False, 2))
        self.assertEqual((leads.exempt, leads.min_valid), (True, 1))
        self.assertEqual(chart_group(groups, MANAGER).code, 'manager')    # the first of its kind

    def test_a_renamed_built_in_group_keeps_its_kind(self):
        self.org.reviewer_groups.filter(code='manager').update(name='Line manager')
        forget_groups(self.org)
        manager = by_code(groups_for(self.org))['manager']
        self.assertEqual((str(manager.text('review')), manager.exempt), ('Line manager', True))

    def test_an_organization_without_rows_has_the_built_in_groups(self):
        self.org.reviewer_groups.all().delete()
        forget_groups(self.org)
        self.assertEqual(groups_for(self.org), BUILT_IN)

    def test_the_rows_are_read_once_per_object(self):
        org = Organization.objects.get(pk=self.org.pk)
        with self.assertNumQueries(1):
            groups_for(org)
            groups_for(org)
