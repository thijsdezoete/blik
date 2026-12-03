"""The email with the links to share, and the count of emailed reviewers on the cycle page."""
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from accounts.factories import RevieweeFactory, UserProfileFactory
from accounts.permissions import assign_organization_admin, ensure_permission_groups
from core.factories import OrganizationFactory, UserFactory
from questionnaires.factories import QuestionnaireFactory
from reviews.factories import ReviewCycleFactory, ReviewerTokenFactory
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


class EmailInvitedCountTests(TestCase):
    def test_a_self_token_is_not_counted_when_the_cycle_does_not_collect_self(self):
        org = OrganizationFactory()
        ensure_permission_groups()
        admin = UserFactory(username='linksadmin')
        UserProfileFactory(user=admin, organization=org, can_create_cycles_for_others=True)
        assign_organization_admin(admin)
        self.client.force_login(admin)
        cycle = ReviewCycleFactory(
            reviewee=RevieweeFactory(organization=org),
            questionnaire=QuestionnaireFactory(organization=org),
            include_self=False,
        )
        ReviewerTokenFactory(cycle=cycle, category='self', reviewer_email='self@acme.example')
        ReviewerTokenFactory(cycle=cycle, category='peer', reviewer_email='peer@acme.example')

        response = self.client.get(reverse('review_cycle_detail', args=[cycle.uuid]))

        self.assertEqual(response.context['email_invited_count'], 1)
