"""The texts of an email that an organization can change: Blik's text, the stored text, the checks, the filling."""
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from accounts.models import Reviewee, UserProfile
from core.models import Organization
from core.url import get_absolute_url
from reviews.email_texts import (
    EMAILS, PASSAGES, blik_texts, clean, custom_emails, custom_languages, email_texts, fill, fill_html, problems, reset_texts,
    save_texts,
)
from reviews.models import EmailText, ReviewCycle, ReviewerToken
from reviews.services import email_example, send_bundle_email, send_links_email, send_token_email
from reviews.test_cycle_categories import CycleCategoryTestCase


class OrganizationTestCase(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Acme', email='org@acme.example')


class LookupTests(OrganizationTestCase):
    def test_without_a_row_the_text_is_bliks(self):
        self.assertEqual(email_texts(self.org, 'links', 'en'), blik_texts('links', 'en'))

    def test_a_row_replaces_bliks_text_of_its_passage_only(self):
        EmailText.objects.create(
            organization=self.org, email='links', passage='heading', language='en', text='Ask for feedback')

        texts = email_texts(self.org, 'links', 'en')

        self.assertEqual(texts['heading'], 'Ask for feedback')
        self.assertEqual(texts['opening'], blik_texts('links', 'en')['opening'])

    def test_a_text_counts_for_its_own_language_only(self):
        EmailText.objects.create(
            organization=self.org, email='links', passage='heading', language='de', text='Feedback erbitten')

        self.assertEqual(email_texts(self.org, 'links', 'de-informal'), blik_texts('links', 'de-informal'))
        self.assertEqual(email_texts(self.org, 'links', 'en'), blik_texts('links', 'en'))

    def test_custom_emails_names_the_emails_with_own_text_in_the_language(self):
        EmailText.objects.create(
            organization=self.org, email='links', passage='heading', language='nl', text='Vraag om feedback')

        self.assertEqual(custom_emails(self.org, 'nl'), {'links'})
        self.assertEqual(custom_emails(self.org, 'en'), set())

    def test_bliks_text_follows_the_language(self):
        self.assertNotEqual(blik_texts('links', 'nl')['heading'], blik_texts('links', 'en')['heading'])
        self.assertIn('{full_name}', blik_texts('links', 'nl')['opening'])


class SaveTests(OrganizationTestCase):
    def test_a_text_equal_to_bliks_stores_no_row(self):
        blik = blik_texts('links', 'en')
        windows = {**blik, 'opening': '  ' + blik['opening'].replace('\n', '\r\n') + '\n'}

        save_texts(self.org, 'links', 'en', clean(windows))

        self.assertFalse(EmailText.objects.exists())

    def test_saving_bliks_text_again_removes_the_row(self):
        blik = blik_texts('links', 'en')

        save_texts(self.org, 'links', 'en', {**blik, 'heading': 'Ask for feedback'})
        save_texts(self.org, 'links', 'en', blik)

        self.assertFalse(EmailText.objects.exists())

    def test_an_empty_closing_is_a_text_of_its_own(self):
        save_texts(self.org, 'links', 'en', {**blik_texts('links', 'en'), 'closing': ''})

        self.assertEqual(email_texts(self.org, 'links', 'en')['closing'], '')

    def test_reset_removes_the_texts_of_one_language(self):
        for language in ('en', 'nl'):
            save_texts(self.org, 'links', language, {**blik_texts('links', language), 'heading': 'X'})

        reset_texts(self.org, 'links', 'en')

        self.assertEqual(custom_languages(self.org, 'links'), {'nl'})


class ProblemTests(SimpleTestCase):
    GOOD = {'subject': 'Links for {questionnaire}', 'heading': 'Links', 'opening': 'Hi {name},', 'closing': ''}

    def test_good_texts_have_no_problem(self):
        self.assertEqual(problems('links', self.GOOD), {})

    def test_subject_heading_and_opening_cannot_be_empty(self):
        self.assertEqual(set(problems('links', dict.fromkeys(PASSAGES, ''))), {'subject', 'heading', 'opening'})

    def test_a_text_over_its_limit_is_refused(self):
        self.assertIn('subject', problems('links', {**self.GOOD, 'subject': 'x' * 151}))
        self.assertNotIn('subject', problems('links', {**self.GOOD, 'subject': 'x' * 150}))

    def test_a_line_break_in_the_subject_is_refused(self):
        self.assertIn('subject', problems('links', {**self.GOOD, 'subject': 'Links\nBcc: all@acme.example'}))

    def test_a_soft_line_break_in_the_subject_is_refused(self):
        # Word and PowerPoint copy a soft line break as a vertical tab; a mail header breaks on it too.
        texts = clean({**self.GOOD, 'subject': 'Your links\x0bfor the review'})

        self.assertIn('subject', problems('links', texts))

    def test_clean_gives_one_kind_of_line_end_and_no_control_characters(self):
        self.assertEqual(clean({'opening': 'Hi\x00 {name},\x0bWelcome\r\nBye'})['opening'], 'Hi {name},\nWelcome\nBye')

    def test_braces_that_are_no_placeholder_are_refused(self):
        for opening in ('Hi { name },', 'Hi {full name},', 'Hi {{name}},', 'Hi {},', 'Hi {name'):
            with self.subTest(opening=opening):
                self.assertIn('opening', problems('links', {**self.GOOD, 'opening': opening}))

    def test_an_unknown_placeholder_is_refused_and_named(self):
        message = problems('links', {**self.GOOD, 'opening': 'Hallo {naam},'})['opening']

        self.assertIn('{naam}', message)
        self.assertIn('{name}', message)

    def test_the_forms_email_has_no_reviewee(self):
        message = problems('forms', {**self.GOOD, 'subject': 'Your forms', 'opening': 'Hi {name},'})['opening']

        self.assertIn('{organization}', message)
        self.assertNotIn('{full_name}', message)

    def test_a_placeholder_of_another_email_is_refused(self):
        self.assertIn('opening', problems('links', {**self.GOOD, 'opening': 'Your {group}'}))


class FillTests(SimpleTestCase):
    VALUES = {'name': 'Alex', 'full_name': 'Alex Example', 'organization': 'Acme', 'questionnaire': 'Leadership'}

    def test_placeholders_get_their_values(self):
        self.assertEqual(fill('{name} at {organization}, 100%', self.VALUES), 'Alex at Acme, 100%')

    def test_a_value_is_not_filled_again(self):
        self.assertEqual(fill('Hi {full_name}', {**self.VALUES, 'full_name': '{organization}'}), 'Hi {organization}')

    def test_braces_that_are_no_placeholder_stay(self):
        self.assertEqual(fill('{ name } {} {', self.VALUES), '{ name } {} {')

    def test_html_gets_paragraphs_and_bold_names(self):
        self.assertEqual(fill_html('Hi {name},\n\nLine one\nLine two', self.VALUES),
                         '<p>Hi <strong>Alex</strong>,</p><p>Line one<br>Line two</p>')

    def test_html_in_text_and_values_is_escaped(self):
        html = fill_html('<b>Hi</b> {name}', {**self.VALUES, 'name': '<script>'})

        self.assertNotIn('<b>', html)
        self.assertNotIn('<script>', html)

    def test_a_group_name_is_bold_and_not_filled_again(self):
        html = fill_html('This is a {group}.', {'group': '<b>{name}</b>', 'name': 'Dana'})

        self.assertEqual(html, '<p>This is a <strong>&lt;b&gt;{name}&lt;/b&gt;</strong>.</p>')

    def test_an_empty_text_gives_no_html(self):
        self.assertEqual(fill_html('', self.VALUES), '')


class LinksEmailTests(CycleCategoryTestCase):
    """The links email goes out with Blik's texts, or with the texts of the organization for the reader's language."""

    def setUp(self):
        super().setUp()
        self.cycle = ReviewCycle.objects.create(reviewee=self.reviewee, questionnaire=self.questionnaire)

    def sent(self):
        with patch('reviews.services.send_email') as send:
            send_links_email(self.cycle, ['peer', 'manager'])

        return send.call_args.kwargs

    def test_without_custom_text_the_email_has_bliks_sentences_and_each_link(self):
        email = self.sent()

        self.assertEqual(email['subject'], 'Your links to share with reviewers: Professional Skills')
        self.assertIn('Hi <strong>Dana Doe</strong>,', email['html_message'])
        self.assertIn('Hi Dana Doe,', email['message'])
        for category in ('peer', 'manager'):
            url = get_absolute_url('reviews:claim_token', invitation_token=self.cycle.get_invitation_token(category))
            self.assertIn(url, email['html_message'])
            self.assertIn(url, email['message'])
        # The line for the inbox list
        self.assertIn('Share these links with the people you want feedback from.</div>', email['html_message'])

    def test_custom_texts_go_out_filled(self):
        save_texts(self.org, 'links', 'en', {
            'subject': '100% yours: {questionnaire}', 'heading': 'Ask {organization}',
            'opening': 'Dear {name},\n\nPlease share <these> links.', 'closing': ''})

        email = self.sent()

        self.assertEqual(email['subject'], '100% yours: Professional Skills')
        self.assertIn('Ask Acme', email['html_message'])
        self.assertIn('<p>Dear <strong>Dana</strong>,</p><p>Please share &lt;these&gt; links.</p>', email['html_message'])
        self.assertIn('Dear Dana,\n\nPlease share <these> links.', email['message'])
        self.assertIn('Reviewers stay anonymous.', email['html_message'])

    def test_a_line_break_in_a_name_does_not_break_the_subject(self):
        save_texts(self.org, 'links', 'en', {**blik_texts('links', 'en'), 'subject': 'Links for {full_name}'})
        self.cycle.reviewee.name = 'Dana\nDoe'

        self.assertEqual(self.sent()['subject'], 'Links for Dana Doe')

    def test_the_plain_text_version_does_not_escape(self):
        self.questionnaire.name = 'R&D Review'
        self.questionnaire.save()

        self.assertIn('Questionnaire: R&D Review', self.sent()['message'])

    def test_a_custom_opening_removes_the_line_for_the_inbox_list(self):
        save_texts(self.org, 'links', 'en', {**blik_texts('links', 'en'), 'opening': 'Dear {name},'})

        self.assertNotIn('Share these links with the people you want feedback from.', self.sent()['html_message'])

    def test_the_reader_gets_the_text_of_the_readers_language(self):
        save_texts(self.org, 'links', 'nl', {**blik_texts('links', 'nl'), 'heading': 'Vraag om feedback'})

        self.assertNotIn('Vraag om feedback', self.sent()['html_message'])

        self.reviewee.language = 'nl'
        self.reviewee.save()

        self.assertIn('Vraag om feedback', self.sent()['html_message'])


class ReviewerEmailTests(CycleCategoryTestCase):
    """The reviewer invitation and the reviewer reminder go out with Blik's texts, or with the organization's."""

    def setUp(self):
        super().setUp()
        self.cycle = ReviewCycle.objects.create(reviewee=self.reviewee, questionnaire=self.questionnaire)
        self.token = ReviewerToken.objects.create(
            cycle=self.cycle, category='peer', reviewer_email='pat@acme.example')
        self.url = get_absolute_url('reviews:feedback_form', self.token.token)

    def sent(self, reminder=False):
        with patch('reviews.services.send_email') as send:
            send_token_email(self.token, reminder=reminder)

        return send.call_args.kwargs

    def test_without_own_text_the_invitation_has_bliks_sentences(self):
        email = self.sent()

        self.assertEqual(email['subject'], 'Your feedback for Dana Doe')
        self.assertIn(
            'Acme asks for your honest feedback about <strong>Dana Doe</strong>. '
            'This is a <strong>Peer Review</strong>.', email['html_message'])
        self.assertIn(
            'Your answers are anonymous. Dana Doe never sees your name with them. So you can be honest.',
            email['html_message'])
        self.assertIn(f'href="{self.url}"', email['html_message'])
        self.assertIn(self.url, email['message'])
        self.assertIn('Thank you.', email['message'])
        # The line for the inbox list
        self.assertIn('Your answers are anonymous.</div>', email['html_message'])

    def test_own_texts_of_the_invitation_go_out_filled(self):
        save_texts(self.org, 'invitation', 'en', {
            'subject': '{group}: {name}', 'heading': 'A request from {organization}',
            'opening': 'Dear colleague,\n\nPlease review {full_name}.', 'closing': ''})

        email = self.sent()

        self.assertEqual(email['subject'], 'Peer Review: Dana')
        self.assertIn('A request from Acme</h1>', email['html_message'])
        self.assertIn('<p>Please review <strong>Dana Doe</strong>.</p>', email['html_message'])
        self.assertIn('Please review Dana Doe.', email['message'])
        self.assertIn('Your answers are anonymous.', email['html_message'])
        self.assertNotIn('Thank you.', email['html_message'])
        self.assertNotIn('Thank you.', email['message'])
        self.assertNotIn('Your answers are anonymous.</div>', email['html_message'])

    def test_own_text_of_the_invitation_does_not_change_the_reminder(self):
        save_texts(self.org, 'invitation', 'en', {**blik_texts('invitation', 'en'), 'subject': 'Please review {name}'})

        self.assertEqual(self.sent(reminder=True)['subject'], 'Your feedback for Dana Doe is still open')

    def test_a_reminder_without_counts_has_the_anonymity_line_only(self):
        email = self.sent(reminder=True)

        self.assertIn('Your <strong>Peer Review</strong> for <strong>Dana Doe</strong> is still open.', email['html_message'])
        self.assertIn('<p>Your answers are anonymous.</p>', email['html_message'])

    def test_the_example_of_each_email_fills_every_placeholder(self):
        for key in EMAILS:
            with self.subTest(email=key):
                for part in email_example(key, self.org, 'en', blik_texts(key, 'en')):
                    self.assertNotRegex(part, r'\{\w+\}')


class FormsEmailTests(CycleCategoryTestCase):
    """One reviewer with forms in two reviews gets one email, with Blik's texts or the organization's."""

    def setUp(self):
        super().setUp()
        other = Reviewee.objects.create(organization=self.org, name='Evan Eck', email='evan@acme.example')
        self.tokens = [
            ReviewerToken.objects.create(
                cycle=ReviewCycle.objects.create(reviewee=reviewee, questionnaire=self.questionnaire),
                category='peer', reviewer_email='pat@acme.example')
            for reviewee in (self.reviewee, other)
        ]

    def sent(self, reminder=False):
        with patch('reviews.services.send_email') as send:
            send_bundle_email('pat@acme.example', self.tokens, reminder=reminder)

        return send.call_args.kwargs

    def test_without_own_text_the_forms_email_counts_the_forms(self):
        email = self.sent()

        self.assertEqual(email['subject'], 'Your feedback forms for Acme')
        self.assertIn('<p>Acme asks for your honest feedback.</p>', email['html_message'])
        self.assertIn('You have 2 forms to fill in.', email['html_message'])
        self.assertIn('You have 2 forms to fill in.', email['message'])

    def test_the_reminder_has_texts_of_its_own(self):
        save_texts(self.org, 'forms', 'en', {**blik_texts('forms', 'en'), 'heading': 'Forms from {organization}'})

        email = self.sent(reminder=True)

        self.assertEqual(email['subject'], 'Your feedback forms for Acme are still open')
        self.assertIn('Your feedback forms are still open</h1>', email['html_message'])
        self.assertIn('You still have 2 forms to fill in.', email['html_message'])

    def test_the_reader_of_another_language_gets_the_texts_of_that_language(self):
        save_texts(self.org, 'forms', 'en', {**blik_texts('forms', 'en'), 'opening': 'Dear colleague of {organization},'})
        for token in self.tokens:
            token.language = 'nl'
            token.save()

        email = self.sent()

        self.assertNotIn('Dear colleague', email['message'])
        self.assertTrue(email['message'].startswith(blik_texts('forms', 'nl')['heading']))


class SelfAssessmentEmailTests(CycleCategoryTestCase):
    """The self-assessment email and its reminder go out with Blik's texts, or with the organization's."""

    def setUp(self):
        super().setUp()
        self.cycle = ReviewCycle.objects.create(reviewee=self.reviewee, questionnaire=self.questionnaire)
        self.token = ReviewerToken.objects.create(
            cycle=self.cycle, category='self', reviewer_email='dana@acme.example')
        self.url = get_absolute_url('reviews:feedback_form', self.token.token)

    def sent(self, reminder=False):
        with patch('reviews.services.send_email') as send:
            send_token_email(self.token, reminder=reminder)

        return send.call_args.kwargs

    def test_without_own_text_the_closing_comes_after_the_button(self):
        email = self.sent()
        html = email['html_message']

        self.assertEqual(email['subject'], 'Your self-assessment: Professional Skills')
        self.assertIn('Hi <strong>Dana Doe</strong>,', html)
        self.assertLess(html.index(f'href="{self.url}"'), html.index('Your report puts your view next to theirs.'))
        self.assertIn(self.url, email['message'])

    def test_own_texts_go_out_filled_and_the_reminder_keeps_its_own(self):
        save_texts(self.org, 'self_assessment', 'en', {
            **blik_texts('self_assessment', 'en'), 'heading': 'Start with yourself, {name}'})

        self.assertIn('Start with yourself, Dana</h1>', self.sent()['html_message'])
        self.assertIn('Your self-assessment is still open</h1>', self.sent(reminder=True)['html_message'])


class PreviewTests(CycleCategoryTestCase):
    """The preview of the Emails page: the email with the texts of the fields, saved or not."""

    def post(self, **fields):
        return self.client.post(reverse('email_text_preview'), {'email': 'links', 'language': 'en', **fields})

    def test_shows_the_text_for_the_chosen_group(self):
        for email in ('invitation', 'reminder'):
            for code, name in (('manager', 'Manager Review'), ('direct_report', 'Direct Report Review'),
                               ('unknown', 'Peer Review')):
                with self.subTest(email=email, code=code):
                    text = self.post(email=email, opening='For a {group}', preview_group=code).json()['text']

                    self.assertIn(f'For a {name}', text)

    def member(self):
        member = User.objects.create_user(username='m', email='member@acme.example', password='pw')
        UserProfile.objects.create(user=member, organization=self.org)
        return member

    def test_the_preview_shows_unsaved_texts_in_both_versions_and_saves_nothing(self):
        answer = self.post(subject='Links: {questionnaire}', heading='Ask', opening='Dear {name},', closing='').json()

        # The example questionnaire is the default one of the organization, as in the other previews.
        self.assertRegex(answer['subject'], r'^Links: [^{}]+$')
        self.assertIn('<p>Dear <strong>', answer['html'])
        self.assertIn('Dear ', answer['text'])
        self.assertNotIn('<', answer['text'])
        self.assertFalse(EmailText.objects.exists())

    def test_the_preview_is_for_people_who_manage_the_organization(self):
        self.client.force_login(self.member())

        self.assertNotEqual(self.post(subject='x', heading='x', opening='x').status_code, 200)

    def test_an_unknown_email_is_not_found(self):
        self.assertEqual(self.post(email='report').status_code, 404)

    def test_the_preview_shows_the_chosen_email(self):
        answer = self.post(
            email='forms', subject='Forms', heading='Forms', opening='Dear colleague of {organization},', closing='',
        ).json()

        self.assertIn('<p>Dear colleague of Acme,</p>', answer['html'])
        self.assertIn('forms to fill in.', answer['html'])
        self.assertIn('forms to fill in.', answer['text'])


class PageTests(CycleCategoryTestCase):
    """The Emails page saves the texts of one email in one language, and goes back to Blik's text."""

    GOOD = {'action': 'save', 'email': 'links', 'language': 'nl', 'subject': 'Links: {questionnaire}',
            'heading': 'Vraag om feedback', 'opening': 'Beste {name},', 'closing': ''}
    RESET = {'action': 'reset', 'email': 'links', 'language': 'nl'}

    def post(self, data):
        return self.client.post(reverse('email_texts') + '?lang=nl', data)

    def test_save_stores_the_texts_of_the_language(self):
        self.post(self.GOOD)

        self.assertEqual(email_texts(self.org, 'links', 'nl')['heading'], 'Vraag om feedback')
        self.assertEqual(custom_languages(self.org, 'links'), {'nl'})

    def test_save_stores_the_texts_of_the_chosen_email_and_stays_on_it(self):
        response = self.post({**self.GOOD, 'email': 'reminder'})

        self.assertEqual(response['Location'], reverse('email_texts') + '?email=reminder&lang=nl')
        self.assertEqual(set(EmailText.objects.values_list('email', flat=True)), {'reminder'})

    def test_the_page_shows_the_chosen_email_and_the_first_one_for_an_unknown_name(self):
        page = reverse('email_texts')

        self.assertEqual(self.client.get(page + '?email=forms').context['email'].key, 'forms')
        self.assertEqual(self.client.get(page + '?email=report').context['email'].key, 'links')

    def test_save_with_a_problem_stores_nothing_and_keeps_the_typed_text(self):
        response = self.post({**self.GOOD, 'opening': 'Beste {naam},'})

        self.assertFalse(EmailText.objects.exists())
        self.assertContains(response, 'Beste {naam},')

    def test_reset_goes_back_to_bliks_text(self):
        self.post(self.GOOD)
        self.post(self.RESET)

        self.assertFalse(EmailText.objects.exists())

    def test_the_texts_of_another_organization_stay(self):
        other = Organization.objects.create(name='Globex', email='org@globex.example')
        save_texts(other, 'links', 'nl', {**blik_texts('links', 'nl'), 'heading': 'Globex'})

        self.post(self.RESET)

        self.assertEqual(email_texts(other, 'links', 'nl')['heading'], 'Globex')

    def test_the_page_is_for_people_who_manage_the_organization(self):
        member = User.objects.create_user(username='m', email='member@acme.example', password='pw')
        UserProfile.objects.create(user=member, organization=self.org)
        self.client.force_login(member)

        self.assertNotEqual(self.client.get(reverse('email_texts')).status_code, 200)

        self.post(self.GOOD)

        self.assertFalse(EmailText.objects.exists())
