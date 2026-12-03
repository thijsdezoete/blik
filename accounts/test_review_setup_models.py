from django.db import IntegrityError, transaction
from django.test import TestCase

from accounts.factories import RevieweeFactory
from accounts.models import ReviewSetup, SetupReviewer
from core.factories import OrganizationFactory
from core.gdpr import GDPRDeletionService
from reviews.groups import collected


class ReviewSetupModelTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory()
        self.a = RevieweeFactory(organization=self.org, email='a@acme.example')
        self.b = RevieweeFactory(organization=self.org, email='b@acme.example')
        self.c = RevieweeFactory(organization=self.org, email='c@acme.example')
        self.setup = ReviewSetup.objects.create(reviewee=self.a)

    def test_row_needs_a_person_or_an_email_not_both(self):
        for kwargs in ({'person': self.b, 'email': 'b@acme.example'}, {}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                SetupReviewer.objects.create(setup=self.setup, category='peer', **kwargs)

    def test_same_person_once_per_category(self):
        SetupReviewer.objects.create(setup=self.setup, category='peer', person=self.b)
        SetupReviewer.objects.create(setup=self.setup, category='manager', person=self.b)
        with self.assertRaises(IntegrityError), transaction.atomic():
            SetupReviewer.objects.create(setup=self.setup, category='peer', person=self.b)

    def test_same_email_once_per_category_ignoring_case(self):
        SetupReviewer.objects.create(setup=self.setup, category='peer', email='Ext@Acme.example')
        self.assertEqual(self.setup.reviewers.get().email, 'ext@acme.example')
        with self.assertRaises(IntegrityError), transaction.atomic():
            SetupReviewer.objects.create(setup=self.setup, category='peer', email='EXT@acme.example')

    def test_soft_delete_removes_the_lists(self):
        setup_b = ReviewSetup.objects.create(reviewee=self.b)
        setup_c = ReviewSetup.objects.create(reviewee=self.c)
        SetupReviewer.objects.create(setup=self.setup, category='peer', person=self.b)
        SetupReviewer.objects.create(setup=setup_b, category='peer', person=self.a)
        SetupReviewer.objects.create(setup=setup_b, category='peer', person=self.c)
        SetupReviewer.objects.create(setup=setup_c, category='peer', email='a@acme.example')
        SetupReviewer.objects.create(setup=setup_c, category='peer', email='x@acme.example')

        GDPRDeletionService.delete_reviewee(self.a.id)

        self.assertFalse(ReviewSetup.objects.filter(reviewee=self.a).exists())
        self.assertEqual([r.person for r in setup_b.reviewers.all()], [self.c])
        self.assertEqual([r.email for r in setup_c.reviewers.all()], ['x@acme.example'])

    def test_soft_delete_keeps_rows_of_other_organizations_with_the_same_email(self):
        other = RevieweeFactory(organization=OrganizationFactory(), email='o@other.example')
        other_setup = ReviewSetup.objects.create(reviewee=other)
        SetupReviewer.objects.create(setup=other_setup, category='peer', email='a@acme.example')

        GDPRDeletionService.delete_reviewee(self.a.id)

        self.assertEqual(other_setup.reviewers.count(), 1)

    def test_soft_delete_of_a_reviewee_without_email_keeps_person_rows(self):
        nameless = RevieweeFactory(organization=self.org, email='')
        setup_b = ReviewSetup.objects.create(reviewee=self.b)
        SetupReviewer.objects.create(setup=setup_b, category='peer', person=self.c)

        GDPRDeletionService.delete_reviewee(nameless.id)

        self.assertEqual(setup_b.reviewers.count(), 1)


class SavedListSwitchTests(TestCase):
    def test_a_list_collects_every_group_but_the_ones_left_out(self):
        saved = ReviewSetup.objects.create(reviewee=RevieweeFactory())
        saved.collect({'include_peer': False, 'include_manager': True})
        saved.save()
        saved = ReviewSetup.objects.get(pk=saved.pk)
        self.assertEqual(saved.left_out, ['peer'])
        self.assertEqual((saved.include_peer, saved.collects('manager')), (False, True))
        self.assertEqual([g.code for g in collected(saved)], ['self', 'manager', 'direct_report'])

    def test_a_group_that_is_off_is_not_in_a_list(self):
        saved = ReviewSetup.objects.create(reviewee=RevieweeFactory())
        saved.reviewee.organization.reviewer_groups.filter(code='peer').update(is_on=False)
        self.assertEqual([g.code for g in collected(ReviewSetup.objects.get(pk=saved.pk))],
                         ['self', 'manager', 'direct_report'])

    def test_missing_flags_collect_the_group_again(self):
        saved = ReviewSetup.objects.create(reviewee=RevieweeFactory())
        saved.collect({'include_manager': False})
        self.assertEqual(saved.left_out, ['manager'])
        saved.collect({'include_peer': False})
        self.assertEqual(saved.left_out, ['peer'])
        self.assertTrue(saved.collects('manager'))
        saved.collect({})
        self.assertEqual(saved.left_out, [])
        self.assertTrue(saved.collects('peer'))

    def test_a_code_the_organization_does_not_have_stays_left_out(self):
        saved = ReviewSetup.objects.create(reviewee=RevieweeFactory(), left_out=['g9'])
        saved.collect({'include_peer': False})
        self.assertEqual(saved.left_out, ['peer', 'g9'])
        self.assertFalse(saved.collects('g9'))
        saved.collect({})
        self.assertEqual(saved.left_out, ['g9'])
        self.assertFalse(saved.collects('g9'))
