"""The switch for the reviewee's "links to share" email: a default per organization, a choice per review."""
from django.urls import reverse

from reviews.models import ReviewCycle, ReviewerToken
from reviews.outbox import queue_reviewee_notifications
from reviews.test_cycle_categories import CycleCategoryTestCase


class CycleChoiceTests(CycleCategoryTestCase):
    def new_cycle(self, **fields):
        return ReviewCycle.objects.create(reviewee=self.reviewee, questionnaire=self.questionnaire, **fields)

    def default_off(self):
        self.org.send_reviewee_links_email = False
        self.org.save()

    def test_a_new_cycle_takes_the_default_of_its_organization(self):
        on = self.new_cycle()
        self.default_off()
        off = self.new_cycle()

        self.assertIs(on.send_links_email, True)
        self.assertIs(off.send_links_email, False)

    def test_a_given_choice_wins_over_the_default(self):
        self.default_off()

        self.assertIs(self.new_cycle(send_links_email=True).send_links_email, True)

    def test_a_later_save_keeps_the_choice(self):
        cycle = self.new_cycle()
        self.default_off()
        cycle.save()
        cycle.refresh_from_db()

        self.assertIs(cycle.send_links_email, True)


class QueueTests(CycleCategoryTestCase):
    def test_switched_off_queues_only_the_self_assessment(self):
        cycle = ReviewCycle.objects.create(
            reviewee=self.reviewee, questionnaire=self.questionnaire, send_links_email=False)

        queued = queue_reviewee_notifications(cycle)

        self.assertEqual(queued, 1)
        self.assertIsNone(cycle.links_email_queued_at)
        self.assertTrue(ReviewerToken.objects.filter(
            cycle=cycle, category='self', invitation_queued_at__isnull=False).exists())

    def test_switched_off_without_a_self_assessment_queues_nothing(self):
        cycle = ReviewCycle.objects.create(
            reviewee=self.reviewee, questionnaire=self.questionnaire, send_links_email=False, include_self=False)

        self.assertEqual(queue_reviewee_notifications(cycle), 0)
        self.assertIsNone(cycle.links_email_queued_at)


class SettingsTests(CycleCategoryTestCase):
    def test_the_settings_page_saves_the_default(self):
        self.client.post(reverse('settings'), {'section': 'review_emails'})
        self.org.refresh_from_db()
        self.assertIs(self.org.send_reviewee_links_email, False)

        self.client.post(reverse('settings'), {'section': 'review_emails', 'send_reviewee_links_email': 'on'})
        self.org.refresh_from_db()
        self.assertIs(self.org.send_reviewee_links_email, True)
