"""The people who only review others, on the screens: the list, the form, the page and the bulk cycles."""
import json

from django.test import TestCase
from django.urls import reverse

from accounts.factories import OrgUnitFactory, RevieweeFactory, UserProfileFactory
from accounts.models import OrgUnitMembership, Reviewee
from accounts.permissions import assign_organization_admin, assign_organization_member, creatable_reviewees
from core.factories import OrganizationFactory, UserFactory
from questionnaires.factories import QuestionnaireFactory
from reviews.factories import ReviewCycleFactory
from reviews.models import ReviewCycle


class OnlyReviewersTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory()
        self.admin = UserFactory(email='admin@acme.example')
        UserProfileFactory(user=self.admin, organization=self.org)
        assign_organization_admin(self.admin)
        self.member = UserFactory(email='member@acme.example')
        UserProfileFactory(user=self.member, organization=self.org)
        assign_organization_member(self.member)
        self.dana = RevieweeFactory(organization=self.org, name='Dana Doe', email='dana@acme.example',
                                    department='Sales', is_reviewee=False)
        self.client.force_login(self.admin)

    def names(self, **query):
        return {row['reviewee'].name for row in
                self.client.get(reverse('reviewee_list'), query).context['reviewees_with_latest']}

    def test_the_list_keeps_reviewers_in_a_tab_of_their_own(self):
        self.assertNotIn('Dana Doe', self.names())
        self.assertNotIn('Dana Doe', self.names(stage='not_started'))
        self.assertEqual(self.names(stage='reviewers'), {'Dana Doe'})

    def test_nobody_is_in_a_run_for_everyone_as_a_reviewer(self):
        self.assertNotIn(self.dana, creatable_reviewees(self.admin, self.org))

    def test_no_review_starts_for_a_reviewer(self):
        self.client.post(reverse('quick_cycle_create', args=[self.dana.uuid]),
                         {'questionnaire_id': QuestionnaireFactory(organization=self.org).pk})
        self.assertFalse(ReviewCycle.objects.filter(reviewee=self.dana).exists())

    def test_the_form_suggests_reviewers_to_admins_only(self):
        url = reverse('reviewee_create')
        suggested = json.loads(self.client.get(url).context['reviewers_by_email'])
        self.assertEqual([option['text'] for option in suggested], ['dana@acme.example'])

        self.client.force_login(self.member)
        self.assertNotIn('reviewers_by_email', self.client.get(url).context)

    def test_the_form_leaves_the_place_in_the_chart_when_the_department_stays(self):
        unit = OrgUnitFactory(organization=self.org, name='Field team')
        OrgUnitMembership.objects.create(unit=unit, reviewee=self.dana, row=0, col=0)

        self.client.post(reverse('reviewee_create'),
                         {'name': 'Dana Doe', 'email': 'dana@acme.example', 'department': 'Sales'})

        self.dana.refresh_from_db()
        self.assertTrue(self.dana.is_reviewee)
        self.assertEqual(list(self.dana.unit_memberships.values_list('unit', 'row')), [(unit.pk, 0)])

    def test_the_buttons_change_the_person_for_admins_only(self):
        make = reverse('reviewee_make', args=[self.dana.uuid])
        undo = reverse('reviewee_only_reviewer', args=[self.dana.uuid])

        def is_reviewee_after(user, url):
            self.client.force_login(user)
            self.client.post(url)
            return Reviewee.objects.get(pk=self.dana.pk).is_reviewee

        self.assertFalse(is_reviewee_after(self.member, make))
        self.assertTrue(is_reviewee_after(self.admin, make))
        self.assertTrue(is_reviewee_after(self.member, undo))
        cycle = ReviewCycleFactory(reviewee=self.dana, status='active')
        self.assertTrue(is_reviewee_after(self.admin, undo))  # refused: a review runs
        ReviewCycle.objects.filter(pk=cycle.pk).update(status='completed')
        self.assertFalse(is_reviewee_after(self.admin, undo))
