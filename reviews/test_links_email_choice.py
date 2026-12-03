"""The switch for the reviewee's "links to share" email: a default per organization, a choice per review."""
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone

from accounts.models import UserProfile
from accounts.permissions import set_user_permission
from reviews.models import ReviewCycle, ReviewerToken
from reviews.outbox import queue_reviewee_notifications
from reviews.services import send_close_check_emails
from reviews.test_cycle_categories import CycleCategoryTestCase

# What a start form posts when its checkbox is cleared: the marker, and no checkbox
OFF = {'links_email_submitted': '1'}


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


class ChoiceHelperTests(CycleCategoryTestCase):
    def choice(self, data, user=None):
        from blik.admin_views import links_email_choice
        request = RequestFactory().post('/', data)
        request.user = user or self.admin
        return links_email_choice(request)

    def person(self, email):
        user = User.objects.create_user(username=email, email=email, password='pw')
        UserProfile.objects.create(user=user, organization=self.org)
        return user

    def test_a_form_without_the_checkbox_gives_no_choice(self):
        self.assertIsNone(self.choice({}))

    def test_the_checkbox_decides(self):
        self.assertIs(self.choice(OFF), False)
        self.assertIs(self.choice({**OFF, 'send_links_email': 'on'}), True)

    def test_hr_chooses_too(self):
        hr = self.person('hr@acme.example')
        set_user_permission(hr, 'can_view_all_reports', True)

        self.assertIs(self.choice(OFF, hr), False)

    def test_another_person_gets_the_default_of_the_organization(self):
        self.assertIsNone(self.choice(OFF, self.person('dana@acme.example')))


class StartFormTests(CycleCategoryTestCase):
    """Each form that starts a review stores the choice of its checkbox on the cycle."""

    def latest(self):
        return ReviewCycle.objects.latest('created_at')

    def test_the_create_form_stores_the_choice(self):
        self._create_cycle_via_form(**OFF)

        self.assertIs(self.latest().send_links_email, False)

    def test_a_form_without_the_checkbox_follows_the_default(self):
        self.org.send_reviewee_links_email = False
        self.org.save()

        self._create_cycle_via_form()

        self.assertIs(self.latest().send_links_email, False)

    def test_the_start_dialog_stores_the_choice(self):
        self.client.post(reverse('quick_cycle_create', args=[self.reviewee.uuid]),
                         {'questionnaire_id': self.questionnaire.id, **OFF})

        self.assertIs(self.latest().send_links_email, False)

    def test_the_page_of_the_person_stores_the_choice(self):
        self.client.post(reverse('reviewee_detail', args=[self.reviewee.uuid]), {
            'action': 'start', 'questionnaire': self.questionnaire.id, 'categories_submitted': '1',
            'include_self': 'on', 'include_peer': 'on', 'peer_emails': 'pat@acme.example', **OFF})

        self.assertIs(self.latest().send_links_email, False)

    def test_a_bulk_run_keeps_the_choice_until_the_emails_are_queued(self):
        self.client.post(reverse('review_cycle_create'), {
            'creation_mode': 'bulk', 'bulk_source': 'empty', 'questionnaire': self.questionnaire.id, **OFF})
        self.client.post(reverse('bulk_send_invitations'))

        cycle = self.latest()
        self.assertIs(cycle.send_links_email, False)
        self.assertIsNone(cycle.links_email_queued_at)
        self.assertTrue(cycle.tokens.filter(category='self', invitation_queued_at__isnull=False).exists())


class ConfirmationTests(CycleCategoryTestCase):
    """The confirmation of a start form promises the reviewee an email only when one goes out."""

    # No self-assessment and no links email: the reviewee gets nothing
    NOTHING = {'categories_submitted': '1', 'include_peer': 'on', **OFF}

    def promised(self, response):
        return any('emails go out' in str(message) for message in get_messages(response.wsgi_request))

    def test_the_create_form_promises_no_email_when_none_goes_out(self):
        self.assertFalse(self.promised(self._create_cycle_via_form(**self.NOTHING)))
        self.assertTrue(self.promised(self._create_cycle_via_form(categories_submitted='1', include_peer='on')))

    def test_the_start_dialog_promises_no_email_when_none_goes_out(self):
        url = reverse('quick_cycle_create', args=[self.reviewee.uuid])

        self.assertFalse(self.promised(self.client.post(url, {'questionnaire_id': self.questionnaire.id, **self.NOTHING})))
        self.assertTrue(self.promised(self.client.post(
            url, {'questionnaire_id': self.questionnaire.id, 'categories_submitted': '1', 'include_peer': 'on'})))

    def test_the_page_of_the_person_promises_no_email_when_none_goes_out(self):
        url = reverse('reviewee_detail', args=[self.reviewee.uuid])
        start = {'action': 'start', 'questionnaire': self.questionnaire.id}

        self.assertFalse(self.promised(self.client.post(url, {**start, **self.NOTHING})))
        self.assertTrue(self.promised(self.client.post(
            url, {**start, 'categories_submitted': '1', 'include_peer': 'on'})))


class ResendTests(CycleCategoryTestCase):
    def test_the_button_sends_the_links_with_the_switch_off(self):
        cycle = ReviewCycle.objects.create(
            reviewee=self.reviewee, questionnaire=self.questionnaire, send_links_email=False)

        with patch('reviews.services.send_email') as send:
            self.client.post(reverse('send_reviewee_links', args=[cycle.uuid]))

        self.assertEqual(send.call_args.kwargs['recipient_list'], ['dana@acme.example'])


class SettingsTests(CycleCategoryTestCase):
    def test_the_settings_page_saves_the_default(self):
        self.client.post(reverse('settings'), {'section': 'review_emails'})
        self.org.refresh_from_db()
        self.assertIs(self.org.send_reviewee_links_email, False)

        self.client.post(reverse('settings'), {'section': 'review_emails', 'send_reviewee_links_email': 'on'})
        self.org.refresh_from_db()
        self.assertIs(self.org.send_reviewee_links_email, True)


class CloseCheckTests(CycleCategoryTestCase):
    """After a week with answers Blik asks to check the cycle: the reviewee, or without the links email the starter."""

    def check(self, **fields):
        cycle = ReviewCycle.objects.create(reviewee=self.reviewee, questionnaire=self.questionnaire, **fields)
        ReviewCycle.objects.filter(pk=cycle.pk).update(created_at=timezone.now() - timedelta(days=8))
        ReviewerToken.objects.create(cycle=cycle, category='peer', completed_at=timezone.now())

        with patch('reviews.services.send_logged') as send:
            send_close_check_emails()

        return send.call_args.kwargs

    def test_with_the_links_email_the_reviewee_gets_the_check(self):
        self.assertEqual(self.check(created_by=self.admin)['recipient_list'], ['dana@acme.example'])

    def test_without_the_links_email_the_starter_gets_the_check(self):
        email = self.check(created_by=self.admin, send_links_email=False)

        self.assertEqual(email['recipient_list'], ['admin@acme.example'])
        self.assertIn('Dana Doe', email['subject'])

    def test_without_a_starter_the_organization_gets_the_check(self):
        self.assertEqual(self.check(send_links_email=False)['recipient_list'], ['org@acme.example'])
