"""A review remembers who was invited, apart from its places."""
from django.test import TestCase

from .factories import ReviewCycleFactory, ReviewerTokenFactory


class RememberInvitedTests(TestCase):
    def setUp(self):
        self.cycle = ReviewCycleFactory(status='active')

    def remembered(self):
        self.cycle.remember_invited()
        self.cycle.refresh_from_db()
        return self.cycle.invited

    def test_an_open_review_has_no_list(self):
        ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email='dana@acme.example')
        self.cycle.refresh_from_db()
        self.assertIsNone(self.cycle.invited)

    def test_keeps_each_address_once_per_group_in_lower_case(self):
        ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email='Dana@acme.example')
        ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email='dana@acme.example')
        ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email='casey@acme.example')
        ReviewerTokenFactory(cycle=self.cycle, category='manager', reviewer_email='blair@acme.example')
        self.assertEqual(self.remembered(), {
            'manager': ['blair@acme.example'],
            'peer': ['casey@acme.example', 'dana@acme.example'],
        })

    def test_leaves_out_a_place_without_an_address(self):
        ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email=None)
        ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email='')
        ReviewerTokenFactory(cycle=self.cycle, category='manager', reviewer_email='blair@acme.example')
        self.assertEqual(self.remembered(), {'manager': ['blair@acme.example']})

    def test_a_review_with_no_address_gets_an_empty_list_not_none(self):
        ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email=None)
        self.assertEqual(self.remembered(), {})

    def test_a_second_write_loses_nobody(self):
        gone = ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email='dana@acme.example')
        ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email='casey@acme.example')
        self.cycle.remember_invited()
        gone.delete()
        self.assertEqual(self.remembered(), {'peer': ['casey@acme.example', 'dana@acme.example']})
