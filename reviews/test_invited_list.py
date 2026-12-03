"""A review remembers who was invited, apart from its places."""
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User, UserProfile
from accounts.permissions import assign_organization_admin

from .factories import ReviewCycleFactory, ReviewerTokenFactory


class RememberInvitedTests(TestCase):
    def setUp(self):
        self.cycle = ReviewCycleFactory(status='active')

    def remembered(self):
        self.cycle.remember_invited()
        self.cycle.refresh_from_db()
        return self.cycle.invited_addresses

    def test_an_open_review_has_no_list(self):
        ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email='dana@acme.example')
        self.cycle.refresh_from_db()
        self.assertIsNone(self.cycle.invited_addresses)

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

    def test_a_write_from_a_stale_copy_of_the_review_loses_nobody(self):
        ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email='dana@acme.example')
        gone = ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email='casey@acme.example')
        stale = type(self.cycle).objects.get(pk=self.cycle.pk)
        self.cycle.remember_invited()
        gone.delete()
        stale.remember_invited()
        self.cycle.refresh_from_db()
        self.assertEqual(self.cycle.invited_addresses, {'peer': ['casey@acme.example', 'dana@acme.example']})

    def test_leaves_out_an_address_that_the_deletion_of_a_person_replaced(self):
        from core.gdpr import GDPRDeletionService
        ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email='dana@acme.example')
        ReviewerTokenFactory(cycle=self.cycle, category='peer',
                             reviewer_email=GDPRDeletionService._generate_anonymized_email())
        self.assertEqual(self.remembered(), {'peer': ['dana@acme.example']})


class ListAtClosingTests(TestCase):
    def setUp(self):
        self.cycle = ReviewCycleFactory(status='active')
        admin = User.objects.create_user(username='admin')
        UserProfile.objects.create(user=admin, organization=self.cycle.reviewee.organization)
        assign_organization_admin(admin)
        self.client.force_login(admin)

    def invited(self):
        self.cycle.refresh_from_db()
        return self.cycle.invited_addresses

    def test_closing_by_hand_keeps_the_reviewer_who_never_opened_the_form(self):
        ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email='dana@acme.example',
                             claimed_at=timezone.now(), completed_at=timezone.now())
        never_opened = ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email='casey@acme.example')

        self.client.post(reverse('close_cycle', args=[self.cycle.uuid]))

        self.assertFalse(self.cycle.tokens.filter(pk=never_opened.pk).exists())
        self.assertEqual(self.invited(), {'peer': ['casey@acme.example', 'dana@acme.example']})

    def test_the_last_answer_closes_the_review_and_writes_the_list(self):
        token = ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email='dana@acme.example')
        self.client.logout()

        self.client.post(reverse('reviews:submit_feedback', args=[token.token]))

        self.assertEqual(self.invited(), {'peer': ['dana@acme.example']})
        self.assertEqual(self.cycle.status, 'completed')

    def test_removing_the_last_open_place_closes_the_review_without_the_removed_address(self):
        ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email='dana@acme.example',
                             claimed_at=timezone.now(), completed_at=timezone.now())
        removed = ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email='casey@acme.example')

        self.client.post(reverse('remove_reviewer_token', args=[self.cycle.uuid, removed.id]))

        self.assertEqual(self.invited(), {'peer': ['dana@acme.example']})
        self.assertEqual(self.cycle.status, 'completed')

    def test_closing_a_review_that_is_closed_already_writes_nothing(self):
        self.cycle.status = 'completed'
        self.cycle.save()
        ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email='dana@acme.example',
                             claimed_at=timezone.now(), completed_at=timezone.now())

        self.client.post(reverse('close_cycle', args=[self.cycle.uuid]))

        self.assertIsNone(self.invited())


class ListAndGdprTests(TestCase):
    def test_the_full_deletion_of_a_person_clears_the_lists_of_their_reviews(self):
        from core.gdpr import GDPRDeletionService
        cycle = ReviewCycleFactory(status='completed')
        ReviewerTokenFactory(cycle=cycle, category='peer', reviewer_email='dana@acme.example')
        cycle.remember_invited()

        GDPRDeletionService.delete_reviewee_and_anonymize_reviewer_emails(cycle.reviewee_id)

        cycle.refresh_from_db()
        self.assertIsNone(cycle.invited_addresses)
        self.assertNotIn('dana@acme.example', list(cycle.tokens.values_list('reviewer_email', flat=True)))

    def test_the_deletion_of_a_person_takes_their_address_out_of_the_lists_of_other_reviews(self):
        from accounts.models import Reviewee
        from core.gdpr import GDPRDeletionService
        for hard_delete in (False, True):
            with self.subTest(hard_delete=hard_delete):
                cycle = ReviewCycleFactory(status='completed')
                casey = Reviewee.objects.create(
                    organization=cycle.reviewee.organization, name='Casey', email='casey@acme.example')
                ReviewerTokenFactory(cycle=cycle, category='peer', reviewer_email='Casey@acme.example')
                ReviewerTokenFactory(cycle=cycle, category='peer', reviewer_email='dana@acme.example')
                cycle.remember_invited()

                GDPRDeletionService.delete_reviewee(casey.id, hard_delete=hard_delete)

                cycle.refresh_from_db()
                self.assertEqual(cycle.invited_addresses, {'peer': ['dana@acme.example']})
