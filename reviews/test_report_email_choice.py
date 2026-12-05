"""The choice at the start of a review: does the reviewee get the report by email when the review closes?"""
from django.contrib.auth.models import User
from django.test import RequestFactory
from django.urls import reverse

from accounts.models import UserProfile
from reviews.models import ReviewCycle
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
