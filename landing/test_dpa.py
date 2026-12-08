from datetime import date
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from landing import dpa

DETAILS = {
    'legal_name': 'Acme <b>Tools</b> & Co B.V.', 'address': 'Main Street 1\n1234 AB Amsterdam',
    'registration_number': '', 'signatory_name': 'Alex Example',
    'signatory_title': '', 'email': 'alex@acme.example',
}
DAY = date(2026, 12, 8)


class DpaDocumentTests(SimpleTestCase):
    def test_document_names_both_parties_and_every_annex_subprocessor(self):
        html = dpa.render_dpa_html(DETAILS, DAY)
        self.assertIn('Alex Example', html)
        self.assertIn('alex@acme.example', html)
        self.assertIn(dpa.PROCESSOR['registration'], html)
        self.assertIn(dpa.DPA_VERSION, html)
        for entry in dpa.annex_subprocessors():
            self.assertIn(entry['entity'], html)

    def test_only_annex_subprocessors_are_in_the_document(self):
        html = dpa.render_dpa_html(DETAILS, DAY)
        for entry in dpa.SUBPROCESSORS:
            if not entry['annex']:
                self.assertNotIn(entry['entity'], html)

    def test_markup_in_a_field_is_escaped(self):
        html = dpa.render_dpa_html(DETAILS, DAY)
        self.assertIn('Acme &lt;b&gt;Tools&lt;/b&gt; &amp; Co B.V.', html)
        self.assertNotIn('<b>Tools</b>', html)

    def test_document_carries_the_colour_scheme_of_the_application(self):
        scheme = dpa.colour_scheme_css()
        self.assertTrue(scheme.startswith(':root'))
        for name in ('--text-primary:', '--text-secondary:', '--text-tertiary:', '--border:'):
            self.assertIn(name, scheme)
        self.assertNotIn('data-theme', scheme)  # the light theme only: the document is for paper
        self.assertIn(scheme, dpa.render_dpa_html(DETAILS, DAY))

    def test_pdf_renders(self):
        self.assertTrue(dpa.render_dpa_pdf(DETAILS, DAY).startswith(b'%PDF'))

    def test_filename(self):
        self.assertEqual(dpa.dpa_filename('Acme Tools B.V.', DAY), 'blik-dpa-acme-tools-bv-2026-12-08.pdf')
        self.assertEqual(dpa.dpa_filename('上海', DAY), 'blik-dpa-2026-12-08.pdf')


FORM = {'legal_name': 'Acme Tools B.V.', 'address': 'Main Street 1, 1234 AB Amsterdam',
        'signatory_name': 'Alex Example', 'email': 'alex@acme.example'}


@override_settings(DPA_REQUEST_EMAIL='owner@acme.example')
class DpaRequestTests(TestCase):
    def setUp(self):
        cache.clear()  # the rate limit counts in the cache
        self.url = reverse('landing:dpa')

    def test_valid_request_mails_the_pdf_to_the_owner_only(self):
        response = self.client.post(self.url, FORM)
        self.assertRedirects(response, self.url + '?sent=1')
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ['owner@acme.example'])
        self.assertEqual(message.cc + message.bcc, [])
        self.assertEqual(message.reply_to, ['alex@acme.example'])
        name, content, mimetype = message.attachments[0]
        self.assertEqual(mimetype, 'application/pdf')
        self.assertTrue(name.startswith('blik-dpa-acme-tools-bv-'))
        self.assertTrue(content.startswith(b'%PDF'))

    def test_missing_required_field_sends_nothing(self):
        for field in ('legal_name', 'address', 'signatory_name', 'email'):
            response = self.client.post(self.url, {**FORM, field: ''})
            self.assertEqual(response.status_code, 200)
        self.assertEqual(mail.outbox, [])

    def test_invalid_email_or_too_long_field_sends_nothing(self):
        self.client.post(self.url, {**FORM, 'email': 'not-an-address'})
        self.client.post(self.url, {**FORM, 'legal_name': 'A' * 201})
        self.assertEqual(mail.outbox, [])

    def test_filled_honeypot_sends_nothing_but_looks_like_success(self):
        response = self.client.post(self.url, {**FORM, 'website': 'https://spam.example'})
        self.assertRedirects(response, self.url + '?sent=1')
        self.assertEqual(mail.outbox, [])

    def test_line_break_in_the_name_gives_a_one_line_subject(self):
        self.client.post(self.url, {**FORM, 'legal_name': 'Acme\r\nBcc: x@spam.example'})
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn('\n', mail.outbox[0].subject)
        self.assertEqual(mail.outbox[0].bcc, [])

    def test_failed_send_shows_the_fallback_address(self):
        with mock.patch('django.core.mail.EmailMessage.send', side_effect=OSError), \
                self.assertLogs('landing.views', level='ERROR'):
            response = self.client.post(self.url, FORM)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'privacy@blik360.com')
        self.assertNotContains(response, 'Your request is sent')

    def test_failed_render_shows_the_fallback_address(self):
        with mock.patch('landing.dpa.render_dpa_pdf', side_effect=OSError), \
                self.assertLogs('landing.views', level='ERROR'):
            response = self.client.post(self.url, FORM)
        self.assertContains(response, 'privacy@blik360.com')
        self.assertEqual(mail.outbox, [])

    def test_request_over_the_rate_limit_shows_the_fallback_address(self):
        for _ in range(5):
            self.client.post(self.url, {**FORM, 'email': ''})
        response = self.client.post(self.url, FORM)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'privacy@blik360.com')
        self.assertEqual(mail.outbox, [])
