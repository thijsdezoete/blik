from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import translation
from django.utils.html import escape

from accounts.factories import UserProfileFactory
from core.factories import OrganizationFactory
from notifications.utils import send_feedback_invitation
from questionnaires.factories import QuestionFactory
from reviews.factories import ReviewCycleFactory, ReviewerTokenFactory
from reviews.groups import forget_groups, groups_for
from reviews.models import ReviewerGroup, Response
from reviews.services import feedback_overview_url, reviewer_relation, send_bundle_email, send_token_email


OLD = 'Your answers are anonymous.'
NEW = 'Your answers are shown as the answers of the group %s, also when you are the only one in it.'
GENERAL = 'Your answers are anonymous. The people you review never see your name with them. So you can be honest.'
COMPLETE = 'Your anonymous feedback has been recorded and will contribute to their performance review.'


class AnonymitySentenceTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory(name='Acme', email='admin@acme.example', default_language='en')
        UserProfileFactory(organization=self.org, user__email='admin@acme.example')
        ReviewerGroup.objects.create(
            organization=self.org, code='customers', name='Customers', kind='other', colour='pink', position=4,
        )
        ReviewerGroup.objects.create(
            organization=self.org, code='leads', name='Project leads', kind='manager', colour='teal', position=5,
        )
        self.cycle = ReviewCycleFactory(
            reviewee__organization=self.org, reviewee__name='Alex', reviewee__email='alex@acme.example',
            questionnaire__organization=self.org, created_by__email='admin@acme.example',
        )

    def token(self, category):
        return ReviewerTokenFactory(
            cycle=self.cycle, category=category, reviewer_email='reviewer@acme.example', language='en',
        )

    def parts(self):
        message = mail.outbox[-1]
        self.assertEqual(message.to, ['reviewer@acme.example'])
        self.assertEqual(message.alternatives[0].mimetype, 'text/html')
        return message.body, message.alternatives[0].content

    def assert_manager_email(self, name='Manager'):
        text, html = self.parts()
        self.assertIn(NEW % name, text)
        self.assertIn(escape(NEW % name), html)
        for part in (text, html):
            self.assertNotIn('anonymous', part)

    def test_peer_invitation_keeps_the_anonymous_sentence(self):
        send_token_email(self.token('peer'))
        for part in self.parts():
            self.assertIn(OLD, part)
            self.assertNotIn('Your answers are shown', part)

    def test_manager_invitation_replaces_all_anonymous_claims(self):
        send_token_email(self.token('manager'))
        self.assert_manager_email()

    def test_added_manager_group_uses_its_name_and_kind(self):
        send_token_email(self.token('leads'))
        self.assert_manager_email('Project leads')

    def test_invitation_uses_the_group_name_in_the_reviewers_language(self):
        self.cycle.groups.filter(code='leads').update(names={'de': 'Projektleitung'})
        forget_groups(self.cycle)
        token = self.token('leads')
        token.language = 'de'
        token.save(update_fields=['language'])
        with translation.override('en'):
            send_token_email(token)
        for part in self.parts():
            self.assertIn('Projektleitung', part)
            self.assertNotIn('Project leads', part)

    def test_manager_reminder_replaces_all_anonymous_claims(self):
        send_token_email(self.token('manager'), reminder=True)
        self.assert_manager_email()

    def test_bundle_without_manager_keeps_the_general_sentence(self):
        send_bundle_email('reviewer@acme.example', [self.token('peer'), self.token('customers')])
        text, html = self.parts()
        self.assertEqual(text.count(OLD), 1)
        for part in (text, html):
            self.assertEqual(part.count(GENERAL), 1)
            self.assertNotIn('Your answers are shown', part)
            self.assertIn('group: Customers', part)

    def test_mixed_bundle_places_the_sentence_under_each_form(self):
        peer, manager = self.token('peer'), self.token('manager')
        for reminder in (False, True):
            with self.subTest(reminder=reminder):
                send_bundle_email('reviewer@acme.example', [peer, manager], reminder=reminder)
                for part in self.parts():
                    self.assertNotIn(GENERAL, part)
                    self.assertEqual(part.count(OLD), 1)
                    self.assertEqual(part.count(NEW % 'Manager'), 1)
                    peer_start = part.index('Alex, your colleague')
                    manager_start = part.index('Alex, your direct report')
                    self.assertIn(OLD, part[peer_start:manager_start])
                    self.assertNotIn('Your answers are shown', part[peer_start:manager_start])
                    self.assertIn(NEW % 'Manager', part[manager_start:])
                    self.assertNotIn(OLD, part[:peer_start])

    def test_old_cycle_keeps_manager_name_after_settings_are_renamed(self):
        self.org.reviewer_groups.filter(code='manager').update(name='Boss')
        forget_groups(self.org)
        send_token_email(self.token('manager'))
        self.assert_manager_email()
        for part in self.parts():
            self.assertNotIn('Boss', part)

    def test_all_email_paths_keep_apostrophes_in_text_and_escape_html(self):
        self.cycle.groups.filter(code='leads').update(name="O'Neil's team")
        forget_groups(self.cycle)
        token = self.token('leads')
        for sender in (
            lambda: send_token_email(token),
            lambda: send_token_email(token, reminder=True),
            lambda: send_bundle_email('reviewer@acme.example', [token]),
            lambda: send_feedback_invitation(token, 'reviewer@acme.example'),
        ):
            with self.subTest(sender=sender):
                sender()
                text, html = self.parts()
                self.assertIn(NEW % "O'Neil's team", text)
                self.assertIn(escape(NEW % "O'Neil's team"), html)
                self.assertNotIn('&#', text)

    def test_notification_manager_invitation_replaces_anonymous_claim(self):
        self.assertTrue(send_feedback_invitation(self.token('manager'), 'reviewer@acme.example'))
        self.assert_manager_email()

    def test_form_submission_and_reopening_use_the_cycle_anonymity(self):
        question = QuestionFactory(section__questionnaire=self.cycle.questionnaire)
        ReviewerTokenFactory(cycle=self.cycle, category='peer', reviewer_email=None)
        for category, name in (('manager', 'Manager'), ('peer', None), ('leads', "O'Neil's <team>")):
            with self.subTest(category=category):
                if category == 'leads':
                    self.cycle.groups.filter(code=category).update(name=name)
                    forget_groups(self.cycle)
                token = self.token(category)
                form_url = reverse('reviews:feedback_form', args=[token.token])
                form = self.client.get(form_url)
                self.assertEqual(form.status_code, 200)
                token.refresh_from_db()
                self.assertIsNotNone(token.claimed_at)
                self.assertEqual(form.context['anonymity'], NEW % name if name else '')
                if name:
                    self.assertContains(form, escape(NEW % name))
                else:
                    self.assertNotContains(form, 'Your answers are shown')
                submitted = self.client.post(
                    reverse('reviews:submit_feedback', args=[token.token]), {f'question_{question.pk}': '4'},
                )
                self.assertEqual(submitted.status_code, 200)
                token.refresh_from_db()
                self.assertTrue(token.is_completed)
                self.assertEqual(Response.objects.get(token=token).answer_data, {'value': 4})
                for url in (submitted.json()['redirect'], form_url):
                    complete = self.client.get(url)
                    self.assertEqual(complete.context['anonymity'], NEW % name if name else '')
                    if name:
                        self.assertContains(complete, 'Your feedback has been recorded.')
                        self.assertContains(complete, escape(NEW % name))
                        self.assertNotContains(complete, 'anonymous')
                    else:
                        self.assertContains(complete, COMPLETE)
                        self.assertNotContains(complete, 'Your answers are shown')

    def test_relations_use_cycle_groups_in_bundle_and_overview(self):
        token = self.token('leads')
        self.org.reviewer_groups.filter(code='leads').update(name='Boss')
        forget_groups(self.org)
        self.assertEqual(reviewer_relation('leads', groups_for(self.cycle)), 'group: Project leads')
        self.assertEqual(reviewer_relation('manager'), 'your direct report')
        send_bundle_email('reviewer@acme.example', [token])
        for part in self.parts():
            self.assertIn('group: Project leads', part)
            self.assertNotIn('Boss', part)
        overview = self.client.get(feedback_overview_url('reviewer@acme.example', self.org))
        self.assertEqual(overview.context['items'][0]['relation'], 'group: Project leads')
        self.assertEqual(overview.context['items'][0]['state'], 'start')
