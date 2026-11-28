from django.test import TestCase

from accounts.factories import RevieweeFactory
from accounts.models import ReviewSetup, SetupReviewer
from core.factories import OrganizationFactory
from questionnaires.factories import QuestionnaireFactory
from reviews.setup import review_setup, save_review_setup, saved_reviewer_counts

ALL_FLAGS = {'include_self': True, 'include_manager': True, 'include_peer': True, 'include_direct_report': True}


class SavedReviewerOfUnknownGroupTests(TestCase):
    """A saved reviewer whose group the organization does not have is left out, never an error."""

    def setUp(self):
        self.org = OrganizationFactory()
        self.default = QuestionnaireFactory(organization=self.org, is_default=True, name='Current review')
        self.alex = RevieweeFactory(organization=self.org, name='Alex Morgan', email='alex@acme.example')
        self.blair = RevieweeFactory(organization=self.org, name='Blair Chen', email='blair@acme.example')
        self.casey = RevieweeFactory(organization=self.org, name='Casey Jones', email='casey@acme.example')
        setup = save_review_setup(
            self.alex, self.default, ALL_FLAGS,
            {'manager': [self.blair], 'peer': [], 'direct_report': []},
            {'manager': [], 'peer': [], 'direct_report': []},
        )
        SetupReviewer.objects.bulk_create([
            SetupReviewer(setup=setup, category='customer', person=self.casey),
            SetupReviewer(setup=setup, category='customer', email='dana@acme.example'),
        ])

    def test_review_setup_leaves_out_the_unknown_group(self):
        setup = review_setup(self.alex)

        self.assertEqual(setup.source, 'saved')
        self.assertEqual(setup.people['manager'], [self.blair])
        self.assertNotIn('customer', setup.people)
        self.assertNotIn('customer', setup.emails)
        everyone = [p for people in setup.people.values() for p in people]
        self.assertNotIn(self.casey, everyone)
        self.assertNotIn('dana@acme.example', [e for emails in setup.emails.values() for e in emails])

    def test_counts_only_the_known_groups(self):
        counts = saved_reviewer_counts(list(ReviewSetup.objects.all()))

        self.assertEqual(counts, {self.alex.id: {'manager': 1, 'peer': 0, 'direct_report': 0}})
