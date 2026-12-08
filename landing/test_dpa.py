from datetime import date

from django.test import SimpleTestCase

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

    def test_pdf_renders(self):
        self.assertTrue(dpa.render_dpa_pdf(DETAILS, DAY).startswith(b'%PDF'))

    def test_filename(self):
        self.assertEqual(dpa.dpa_filename('Acme Tools B.V.', DAY), 'blik-dpa-acme-tools-bv-2026-12-08.pdf')
        self.assertEqual(dpa.dpa_filename('上海', DAY), 'blik-dpa-2026-12-08.pdf')
