"""Who may start a cycle for whom: only themselves, their direct reports too, or everyone."""
from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse

from accounts.models import Reviewee, UserProfile
from accounts.permissions import assign_organization_member, ensure_permission_groups
from core.models import Organization
from questionnaires.factories import QuestionnaireFactory
from reviews.models import ReviewCycle

from .admin_views import creatable_reviewees


class CycleCreatePermissionTests(TestCase):
    def setUp(self):
        ensure_permission_groups()
        self.org = Organization.objects.create(name='Acme', email='org@acme.example')
        self.member = User.objects.create_user(username='m', email='member@acme.example', password='pw')
        UserProfile.objects.create(user=self.member, organization=self.org)
        assign_organization_member(self.member)
        self.own, _ = Reviewee.objects.get_or_create(
            organization=self.org, email='member@acme.example', defaults={'name': 'Member'})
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
            'creation_mode': 'bulk', 'bulk_source': 'empty', 'questionnaire': self.questionnaire.id})

        self.assertEqual({c.reviewee for c in ReviewCycle.objects.all()}, {self.own, report})

    def test_a_manager_runs_the_cycles_of_their_direct_reports_and_no_others(self):
        from reviews.factories import ReviewCycleFactory
        report = self.with_permission_and_a_direct_report()
        self.client.force_login(self.member)

        def opens(reviewee):
            cycle = ReviewCycleFactory(reviewee=reviewee, questionnaire=self.questionnaire)
            return self.client.get(reverse('review_cycle_detail', args=[cycle.uuid])).status_code

        self.assertEqual((opens(report), opens(self.colleague)), (200, 404))

    def test_member_cannot_post_a_cycle_for_a_colleague(self):
        self.client.force_login(self.member)
        self.client.post(reverse('review_cycle_create'), {
            'creation_mode': 'single', 'questionnaire': self.questionnaire.id, 'reviewee': self.colleague.id})

        self.assertFalse(ReviewCycle.objects.filter(reviewee=self.colleague).exists())

    def test_bulk_of_a_member_creates_for_themselves_only(self):
        self.client.force_login(self.member)
        self.client.post(reverse('review_cycle_create'), {
            'creation_mode': 'bulk', 'bulk_source': 'empty', 'questionnaire': self.questionnaire.id})

        self.assertEqual([c.reviewee for c in ReviewCycle.objects.all()], [self.own])

    def test_member_reuses_the_reviewers_of_their_previous_cycle(self):
        from reviews.factories import ReviewCycleFactory
        from reviews.models import ReviewerToken
        previous = ReviewCycleFactory(reviewee=self.own, questionnaire=self.questionnaire)
        ReviewerToken.objects.create(cycle=previous, category='peer', reviewer_email='colleague@acme.example')
        self.client.force_login(self.member)

        self.client.post(reverse('review_cycle_create'), {'bulk_source': 'previous'})

        new = ReviewCycle.objects.exclude(pk=previous.pk).get()
        self.assertEqual(
            list(new.tokens.filter(category='peer').values_list('reviewer_email', flat=True)),
            ['colleague@acme.example'])

    def test_member_who_selects_the_reviewers_themselves_gets_a_cycle_with_those(self):
        self.client.force_login(self.member)

        self.client.post(reverse('review_cycle_create'), {
            'bulk_source': 'manual', 'questionnaire': self.questionnaire.id, 'reviewee': self.own.id,
            'peer_emails': 'colleague@acme.example'})

        cycle = ReviewCycle.objects.get()
        self.assertEqual(
            list(cycle.tokens.filter(category='peer').values_list('reviewer_email', flat=True)),
            ['colleague@acme.example'])

    def managers(self, cycle):
        return sorted(cycle.tokens.filter(category='manager').values_list('reviewer_email', flat=True))

    def put_member_under_colleague(self):
        from accounts.factories import OrgUnitFactory, OrgUnitMembershipFactory
        unit = OrgUnitFactory(organization=self.org)
        OrgUnitMembershipFactory(unit=unit, reviewee=self.colleague, row=0, col=0)
        OrgUnitMembershipFactory(unit=unit, reviewee=self.own, row=1, col=0)

    def test_member_who_takes_the_org_chart_gets_no_reviewers_of_their_saved_list(self):
        self.put_member_under_colleague()
        self.client.force_login(self.member)
        # The first cycle: their own selection with one more manager, saved as their list.
        self.client.post(reverse('review_cycle_create'), {
            'bulk_source': 'manual', 'questionnaire': self.questionnaire.id, 'reviewee': self.own.id,
            'manager_emails': 'colleague@acme.example, other@acme.example', 'save_reviewer_list': '1'})
        first = ReviewCycle.objects.get()
        self.assertEqual(self.managers(first), ['colleague@acme.example', 'other@acme.example'])

        self.client.post(reverse('review_cycle_create'), {
            'bulk_source': 'chart', 'questionnaire': self.questionnaire.id})

        second = ReviewCycle.objects.exclude(pk=first.pk).get()
        self.assertEqual(self.managers(second), ['colleague@acme.example'])

    def test_member_who_takes_the_previous_cycle_gets_no_reviewers_of_their_saved_list(self):
        from reviews.factories import ReviewCycleFactory
        from reviews.models import ReviewerToken
        from reviews.setup import save_review_setup
        previous = ReviewCycleFactory(reviewee=self.own, questionnaire=self.questionnaire)
        ReviewerToken.objects.create(cycle=previous, category='manager', reviewer_email='colleague@acme.example')
        save_review_setup(
            self.own, self.questionnaire, {}, {}, {'manager': ['other@acme.example']})
        self.client.force_login(self.member)

        self.client.post(reverse('review_cycle_create'), {'bulk_source': 'previous'})

        self.assertEqual(self.managers(ReviewCycle.objects.exclude(pk=previous.pk).get()), ['colleague@acme.example'])

    def test_member_gets_the_reviewers_of_the_org_chart(self):
        from accounts.factories import OrgUnitFactory, OrgUnitMembershipFactory
        unit = OrgUnitFactory(organization=self.org)
        OrgUnitMembershipFactory(unit=unit, reviewee=self.colleague, row=0, col=0)
        OrgUnitMembershipFactory(unit=unit, reviewee=self.own, row=1, col=0)
        self.client.force_login(self.member)

        self.client.post(reverse('review_cycle_create'), {
            'bulk_source': 'chart', 'questionnaire': self.questionnaire.id})

        cycle = ReviewCycle.objects.get()
        self.assertEqual(
            list(cycle.tokens.filter(category='manager').values_list('reviewer_email', flat=True)),
            ['colleague@acme.example'])

    def test_new_cycle_sends_a_self_only_member_to_their_own_page(self):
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
        self.assertIn('You are not in the list of reviewees', str(list(get_messages(response.wsgi_request))[0]))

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

    def test_new_cycle_shows_the_page_to_a_user_who_may_create_for_others(self):
        self.with_permission_and_a_direct_report()
        self.client.force_login(self.member)

        response = self.client.get(reverse('review_cycle_create'))

        self.assertEqual(response.status_code, 200)
        self.assertNotIn('own_sources', response.context)
