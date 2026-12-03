"""The texts of an email that an organization can change: Blik's text, the stored text, the checks, the filling."""
from django.test import SimpleTestCase, TestCase

from core.models import Organization
from reviews.email_texts import (
    PASSAGES, blik_texts, clean, custom_languages, email_texts, fill, fill_html, problems, reset_texts, save_texts,
)
from reviews.models import EmailText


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

    def test_an_empty_text_gives_no_html(self):
        self.assertEqual(fill_html('', self.VALUES), '')
