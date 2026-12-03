"""Unit test for the email preview frame used by capture_screenshots."""
from html import unescape

from django.template.loader import render_to_string
from django.test import SimpleTestCase

from core.management.commands.capture_screenshots import EMAIL_PREVIEWS, render_email_preview
from reviews.email_texts import blik_texts


class EmailPreviewsTests(SimpleTestCase):
    def test_the_links_email_gets_the_texts_that_its_template_shows(self):
        template, context = next(
            (template, context) for name, template, _, _, context in EMAIL_PREVIEWS
            if name == 'email_reviewee_invitation_links')
        html = render_to_string(f'{template}.html', context)

        self.assertIn(f">{blik_texts('links', 'en')['heading']}</h1>", html)
        self.assertIn('<strong>Emma Davis</strong>', html)


class RenderEmailPreviewTests(SimpleTestCase):
    def test_embeds_rendered_email_and_escapes_headers(self):
        html = render_email_preview(
            'emails/reviewer_invitation',
            'Feedback for <Emma> & co',
            'peer@example.com',
            {'reviewee_name': 'Emma Davis', 'category': 'Peer',
             'feedback_url': 'https://example.com/feedback/abc/',
             'questionnaire_name': 'Software Engineering 360 Review'},
            'dark',
        )

        self.assertIn('Feedback for &lt;Emma&gt; &amp; co', html)
        srcdoc = unescape(html.split('srcdoc="', 1)[1].split('"></iframe>', 1)[0])
        self.assertIn('href="https://example.com/feedback/abc/"', srcdoc)
        self.assertIn('<strong>Emma Davis</strong>', srcdoc)
