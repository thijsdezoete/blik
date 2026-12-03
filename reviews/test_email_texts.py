"""The texts of an email that an organization can change: Blik's text, the stored text, the checks, the filling."""
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from accounts.models import UserProfile
from core.models import Organization
from core.url import get_absolute_url
from reviews.email_texts import (
    PASSAGES, blik_texts, clean, custom_emails, custom_languages, email_texts, fill, fill_html, problems, reset_texts,
    save_texts,
)
from reviews.models import EmailText, ReviewCycle
from reviews.services import send_links_email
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


class PreviewTests(CycleCategoryTestCase):
    """The preview of the Emails page: the email with the texts of the fields, saved or not."""

    def post(self, **fields):
        return self.client.post(reverse('email_text_preview'), {'email': 'links', 'language': 'en', **fields})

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
