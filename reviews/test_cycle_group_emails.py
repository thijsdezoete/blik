from django.core import mail
from django.test import TestCase
from django.utils import translation
from django.utils.html import escape

from accounts.factories import UserProfileFactory
from core.factories import OrganizationFactory
from notifications.utils import send_feedback_invitation
from reviews.factories import ReviewCycleFactory, ReviewerTokenFactory
from reviews.groups import forget_groups, groups_for
from reviews.models import ReviewerGroup
from reviews.email_texts import blik_texts
from reviews.services import (
    email_example, feedback_overview_url, reviewer_invitation_example, reviewer_relation, send_bundle_email,
    send_token_email,
)


class CycleGroupEmailTests(TestCase):
    """The emails to a reviewer name the group as the review has it."""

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

    def test_the_emails_name_a_group_with_a_name_as_a_review(self):
        token = self.token('leads')
        for reminder in (False, True):
            with self.subTest(reminder=reminder):
                send_token_email(token, reminder=reminder)
                self.assertIn('Project leads review', self.parts()[0])

    def test_the_previews_name_a_group_with_a_name_as_a_review(self):
        self.org.reviewer_groups.filter(code='peer').update(is_on=False)
        self.org.reviewer_groups.filter(code='customers').update(position=0)
        forget_groups(self.org)
        with translation.override('en'):
            text = email_example('invitation', self.org, 'en', blik_texts('invitation', 'en'))[1]
            html = reviewer_invitation_example(self.org, self.cycle.created_by)[1]
        self.assertIn('Customers review', text)
        self.assertIn('Customers review', html)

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

    def test_every_email_keeps_an_apostrophe_of_a_group_name_in_text_and_escapes_it_in_html(self):
        name = "O'Neil's team"
        self.cycle.groups.filter(code='leads').update(name=name)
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
                self.assertIn(name, text)
                self.assertIn(escape(name), html)
                self.assertNotIn('&#', text)
