"""The choice at the start of a review: does the reviewee get the report by email when the review closes?"""
from django.contrib.auth.models import User
from django.test import RequestFactory
from django.urls import reverse

from accounts.models import UserProfile
from reviews.models import ReviewCycle, ReviewerToken
from reviews.test_cycle_categories import CycleCategoryTestCase

# What a start form posts: the marker of the partial, with the checkbox or without it
ON = {'links_email_submitted': '1', 'send_report_email': 'on'}
OFF = {'links_email_submitted': '1'}


class ChoiceHelperTests(CycleCategoryTestCase):
    def choice(self, data, user=None):
        from blik.admin_views import report_email_choice
        request = RequestFactory().post('/', data)
        request.user = user or self.admin
        return report_email_choice(request)

    def person(self, email):
        user = User.objects.create_user(username=email, email=email, password='pw')
        UserProfile.objects.create(user=user, organization=self.org)
        return user

    def test_a_form_without_the_checkbox_gives_no_choice(self):
        self.assertIsNone(self.choice({}))
        self.assertIsNone(self.choice({'send_report_email': 'on'}))

    def test_the_checkbox_decides(self):
        self.assertIs(self.choice(OFF), False)
        self.assertIs(self.choice(ON), True)

    def test_another_person_gets_the_default_of_the_organization(self):
        self.assertIsNone(self.choice(ON, self.person('pat@acme.example')))


class StartFormTests(CycleCategoryTestCase):
    """Each form that starts a review stores the choice of its checkbox on the cycle."""

    def setUp(self):
        super().setUp()
        self.org.auto_send_report_email = True
        self.org.save()

    def latest(self):
        return ReviewCycle.objects.latest('created_at')

    def start_dialog(self, data):
        self.client.post(reverse('quick_cycle_create', args=[self.reviewee.uuid]),
                         {'questionnaire_id': self.questionnaire.id, **data})

    def test_the_start_dialog_stores_the_choice(self):
        self.start_dialog(OFF)

        self.assertIs(self.latest().send_report_email, False)

    def test_the_page_of_the_person_stores_the_choice(self):
        self.client.post(reverse('reviewee_detail', args=[self.reviewee.uuid]), {
            'action': 'start', 'questionnaire': self.questionnaire.id, 'categories_submitted': '1',
            'include_self': 'on', 'include_peer': 'on', 'peer_emails': 'pat@acme.example', **OFF})

        self.assertIs(self.latest().send_report_email, False)

    def test_a_bulk_run_stores_the_choice(self):
        self.client.post(reverse('review_cycle_create'), {
            'bulk_source': 'empty', 'questionnaire': self.questionnaire.id, **OFF})

        self.assertIs(self.latest().send_report_email, False)

    def test_a_form_without_the_checkbox_stores_no_choice(self):
        self._create_cycle_via_form()

        self.assertIsNone(self.latest().send_report_email)

    def test_the_review_keeps_the_choice_when_the_organization_changes(self):
        self.start_dialog(ON)
        self.org.auto_send_report_email = False
        self.org.save()

        self.assertIs(self.latest().sends_report_email, True)


class ReturnTests(CycleCategoryTestCase):
    def setUp(self):
        super().setUp()
        self.cycle = ReviewCycle.objects.create(reviewee=self.reviewee, questionnaire=self.questionnaire)
        self.url = reverse('set_report_email', args=[self.cycle.uuid])

    def test_the_choice_returns_to_the_page_it_came_from(self):
        page = reverse('reviewee_detail', args=[self.reviewee.uuid])
        response = self.client.post(self.url, {'next': page})
        self.assertRedirects(response, page, fetch_redirect_response=False)

    def test_an_address_of_another_site_goes_to_the_cycle_page(self):
        for next_page in ('https://evil.example/', '//evil.example/', ''):
            with self.subTest(next=next_page):
                response = self.client.post(self.url, {'next': next_page})
                self.assertRedirects(
                    response, reverse('review_cycle_detail', args=[self.cycle.uuid]),
                    fetch_redirect_response=False)

    def test_a_bare_word_is_an_address_not_a_url_name(self):
        response = self.client.post(self.url, {'next': 'logout'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], 'logout')


class ClosesByItselfTests(CycleCategoryTestCase):
    def setUp(self):
        super().setUp()
        self.cycle = ReviewCycle.objects.create(reviewee=self.reviewee, questionnaire=self.questionnaire)

    def test_a_review_with_an_address_for_every_place_closes_by_itself(self):
        ReviewerToken.objects.create(cycle=self.cycle, category='peer', reviewer_email='pat@acme.example')
        self.assertTrue(self.cycle.closes_by_itself)

    def test_a_review_with_a_place_for_the_shared_link_does_not(self):
        ReviewerToken.objects.create(cycle=self.cycle, category='peer', reviewer_email='pat@acme.example')
        ReviewerToken.objects.create(cycle=self.cycle, category='peer', reviewer_email=None)
        self.assertFalse(self.cycle.closes_by_itself)

    def test_a_review_without_places_does_not(self):
        self.assertFalse(self.cycle.closes_by_itself)
