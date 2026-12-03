"""Unit test for the email preview frame used by capture_screenshots."""
from html import unescape

from django.template.loader import render_to_string
from django.test import SimpleTestCase

from core.management.commands.capture_screenshots import EMAIL_PREVIEWS, INVITATION, render_email_preview
from reviews.email_texts import EMAILS


class EmailPreviewsTests(SimpleTestCase):
    def test_each_review_email_gets_the_texts_that_its_template_shows(self):
        templates = {email.template for email in EMAILS.values()}
        entries = [(template, context) for _, template, _, _, context in EMAIL_PREVIEWS if template in templates]

        self.assertEqual(len(entries), 4)
        for template, context in entries:
            with self.subTest(template=template):
                html = render_to_string(f'{template}.html', context)

                # A heading with text and no placeholder left, and the opening with the name
                self.assertRegex(html, r'<h1[^>]*>[^<{]+</h1>')
                self.assertIn('<strong>Emma Davis</strong>', html)


class RenderEmailPreviewTests(SimpleTestCase):
    def test_embeds_rendered_email_and_escapes_headers(self):
        html = render_email_preview(
            'emails/reviewer_invitation',
            'Feedback for <Emma> & co',
            'peer@example.com',
            # The context of the command's own entry, with a link to look for
            {**INVITATION[1], 'feedback_url': 'https://example.com/feedback/abc/'},
            'dark',
        )

        self.assertIn('Feedback for &lt;Emma&gt; &amp; co', html)
        srcdoc = unescape(html.split('srcdoc="', 1)[1].split('"></iframe>', 1)[0])
        self.assertIn('href="https://example.com/feedback/abc/"', srcdoc)
        self.assertIn('<strong>Emma Davis</strong>', srcdoc)
