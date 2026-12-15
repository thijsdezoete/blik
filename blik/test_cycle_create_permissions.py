"""Who may start a cycle for whom: only themselves, their direct reports too, or everyone."""
from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse

from accounts.models import Reviewee, UserProfile
from accounts.people import make_reviewee, make_reviewer_only
from accounts.permissions import assign_organization_member, ensure_permission_groups
from core.models import Organization
from questionnaires.factories import QuestionnaireFactory
from reviews.models import ReviewCycle, ReviewerToken

from .admin_views import creatable_reviewees


class CycleCreatePermissionTests(TestCase):
    def setUp(self):
        ensure_permission_groups()
        self.org = Organization.objects.create(name='Acme', email='org@acme.example')
        self.member = User.objects.create_user(username='m', email='member@acme.example', password='pw')
        UserProfile.objects.create(user=self.member, organization=self.org)
        assign_organization_member(self.member)
        self.own = make_reviewee(self.org, email='member@acme.example')[0]
        self.colleague = Reviewee.objects.create(organization=self.org, email='colleague@acme.example', name='Colleague')
        self.questionnaire = QuestionnaireFactory(organization=self.org)

    def test_member_may_only_create_for_themselves(self):
        self.assertEqual(list(creatable_reviewees(self.member, self.org)), [self.own])

    def with_permission_and_a_direct_report(self):
        """The member may create cycles for others and manages a unit with one member."""
        from accounts.factories import OrgUnitFactory, OrgUnitMembershipFactory
        self.member.profile.can_create_cycles_for_others = True
        self.member.profile.save()
        report = Reviewee.objects.create(organization=self.org, email='report@acme.example', name='Report')
        unit = OrgUnitFactory(organization=self.org)
        OrgUnitMembershipFactory(unit=unit, reviewee=self.own, row=0, col=0)
        OrgUnitMembershipFactory(unit=unit, reviewee=report, row=1, col=0)
        return report

    def test_member_with_permission_may_create_for_themselves_and_their_direct_reports(self):
        report = self.with_permission_and_a_direct_report()

        self.assertEqual(set(creatable_reviewees(self.member, self.org)), {self.own, report})

    def test_admin_with_permission_may_create_for_anyone(self):
        from accounts.permissions import assign_organization_admin
        self.member.profile.can_create_cycles_for_others = True
        self.member.profile.save()
        assign_organization_admin(self.member)
        admin = User.objects.get(pk=self.member.pk)  # without the cached permissions

        self.assertEqual(set(creatable_reviewees(admin, self.org)), {self.own, self.colleague})

    def test_bulk_of_a_manager_creates_for_the_own_team_only(self):
        report = self.with_permission_and_a_direct_report()
        self.client.force_login(self.member)

        self.client.post(reverse('review_cycle_create'), {
            'bulk_source': 'empty', 'questionnaire': self.questionnaire.id})

        self.assertEqual({c.reviewee for c in ReviewCycle.objects.all()}, {self.own, report})

    def test_a_manager_runs_the_cycles_of_their_direct_reports_and_no_others(self):
        from reviews.factories import ReviewCycleFactory
        report = self.with_permission_and_a_direct_report()
        self.client.force_login(self.member)

        def opens(reviewee):
            cycle = ReviewCycleFactory(reviewee=reviewee, questionnaire=self.questionnaire)
            return self.client.get(reverse('review_cycle_detail', args=[cycle.uuid])).status_code

        self.assertEqual((opens(report), opens(self.colleague)), (200, 404))

    def test_a_manager_who_does_not_see_the_reviewer_status_cannot_run_from_the_previous_review(self):
        # The places left on a closed review tell who answered.
        from reviews.factories import ReviewCycleFactory, ReviewerTokenFactory
        report = self.with_permission_and_a_direct_report()
        closed = ReviewCycleFactory(reviewee=report, questionnaire=self.questionnaire, status='completed')
        ReviewerTokenFactory(cycle=closed, category='peer', reviewer_email='pal@acme.example')
        self.client.force_login(self.member)

        self.client.post(reverse('review_cycle_create'), {'bulk_source': 'previous'})

        self.assertEqual(list(ReviewCycle.objects.all()), [closed])
        self.assertEqual(ReviewerToken.objects.filter(reviewer_email='pal@acme.example').count(), 1)

    def put_member_under_colleague(self):
        from accounts.factories import OrgUnitFactory, OrgUnitMembershipFactory
        unit = OrgUnitFactory(organization=self.org)
        OrgUnitMembershipFactory(unit=unit, reviewee=self.colleague, row=0, col=0)
        OrgUnitMembershipFactory(unit=unit, reviewee=self.own, row=1, col=0)

    def test_a_member_cannot_post_a_run(self):
        # A self-only member with a place in the org chart posts what the old form sent.
        self.put_member_under_colleague()
        self.client.force_login(self.member)

        self.client.post(reverse('review_cycle_create'), {
            'bulk_source': 'chart', 'questionnaire': self.questionnaire.id, 'categories_submitted': '1',
            'include_manager': 'on'})

        self.assertFalse(ReviewCycle.objects.filter(reviewee=self.own).exists())

    def test_a_post_for_one_person_makes_no_review(self):
        # A form from before this change, still open in a browser: the org chart gives the report a manager.
        report = self.with_permission_and_a_direct_report()
        self.client.force_login(self.member)

        self.client.post(reverse('review_cycle_create'), {
            'creation_mode': 'single', 'reviewee': report.id, 'questionnaire': self.questionnaire.id,
            'bulk_source': 'chart', 'categories_submitted': '1', 'include_manager': 'on'})

        self.assertFalse(ReviewCycle.objects.exists())

    def test_new_cycle_sends_a_self_only_member_to_their_own_page(self):
        self.client.force_login(self.member)

        response = self.client.get(reverse('review_cycle_create'))

        self.assertRedirects(response, reverse('reviewee_detail', args=[self.own.uuid]),
                             fetch_redirect_response=False)

    def test_new_cycle_finds_the_own_record_when_the_emails_differ_in_letter_case(self):
        self.member.email = 'Member@Acme.example'
        self.member.save()
        self.client.force_login(self.member)

        response = self.client.get(reverse('review_cycle_create'))

        self.assertRedirects(response, reverse('reviewee_detail', args=[self.own.uuid]),
                             fetch_redirect_response=False)

    def test_new_cycle_tells_a_member_without_a_reviewee_record_and_does_not_fail(self):
        self.member.email = 'nobody@acme.example'
        self.member.save()
        self.client.force_login(self.member)

        response = self.client.get(reverse('review_cycle_create'))

        self.assertRedirects(response, reverse('admin_dashboard'), fetch_redirect_response=False)
        self.assertEqual(len(get_messages(response.wsgi_request)), 1)

    def test_new_cycle_offers_a_first_test_to_an_admin_who_is_only_a_reviewer(self):
        from accounts.permissions import assign_organization_admin
        make_reviewer_only(self.own)
        self.client.force_login(self.member)
        self.assertRedirects(self.client.get(reverse('review_cycle_create')), reverse('admin_dashboard'),
                             fetch_redirect_response=False)

        self.member.profile.can_create_cycles_for_others = True
        self.member.profile.save()
        assign_organization_admin(self.member)
        Reviewee.objects.filter(pk=self.colleague.pk).delete()
        self.assertEqual(self.client.get(reverse('review_cycle_create')).context['yourself'], self.own)

        response = self.client.post(reverse('reviewee_make', args=[self.own.uuid]))

        self.assertRedirects(response, reverse('reviewee_detail', args=[self.own.uuid]), fetch_redirect_response=False)
        self.assertEqual(list(Reviewee.objects.reviewees(self.org)), [self.own])
        self.assertIsNone(self.client.get(reverse('review_cycle_create')).context['yourself'])

    def test_new_cycle_with_a_person_leads_to_the_page_of_that_person(self):
        report = self.with_permission_and_a_direct_report()
        self.client.force_login(self.member)

        response = self.client.get(reverse('review_cycle_create'), {'person': str(report.uuid)})

        self.assertRedirects(response, reverse('reviewee_detail', args=[report.uuid]),
                             fetch_redirect_response=False)

    def test_new_cycle_refuses_a_person_the_user_may_not_start_a_review_for(self):
        self.with_permission_and_a_direct_report()
        self.client.force_login(self.member)

        response = self.client.get(reverse('review_cycle_create'), {'person': str(self.colleague.uuid)})

        self.assertEqual(response.status_code, 404)

    def test_new_cycle_refuses_a_value_that_is_no_uuid(self):
        self.with_permission_and_a_direct_report()
        self.client.force_login(self.member)

        response = self.client.get(reverse('review_cycle_create'), {'person': 'not-a-uuid'})

        self.assertEqual(response.status_code, 404)
