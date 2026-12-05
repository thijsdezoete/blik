"""The email with the links to share."""
from unittest.mock import patch

from django.test import TestCase

from accounts.factories import RevieweeFactory
from core.factories import OrganizationFactory
from questionnaires.factories import QuestionnaireFactory
from reviews.factories import ReviewCycleFactory
from reviews.services import send_links_email


class LinksEmailTests(TestCase):
    @patch('reviews.services.send_email')
    def test_the_text_part_prints_the_wordings_unescaped(self, send):
        org = OrganizationFactory()
        cycle = ReviewCycleFactory(
            reviewee=RevieweeFactory(organization=org, language='nl'),
            questionnaire=QuestionnaireFactory(organization=org),
        )

        send_links_email(cycle, cycle.active_categories)

        message = send.call_args.kwargs['message']
        self.assertNotIn('&#', message)
        self.assertIn("collega's", message)
