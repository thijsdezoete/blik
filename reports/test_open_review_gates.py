import tempfile
from unittest import mock

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import OrgUnit, OrgUnitMembership, Reviewee, UserProfile
from accounts.permissions import assign_organization_admin, assign_organization_member
from core.factories import OrganizationFactory
from reviews.factories import ReviewCycleFactory, ReviewerTokenFactory

from .models import Report
from .services import generate_report


class OpenReviewCase(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(PRIVATE_MEDIA_ROOT=tmp.name)
        override.enable()
        self.addCleanup(override.disable)
        render = mock.patch('reports.pdf.render_report_pdf', return_value=b'%PDF-1.7 test')
        render.start()
        self.addCleanup(render.stop)

        self.organization = OrganizationFactory(auto_send_report_email=True)
        self.cycle = ReviewCycleFactory(status='active', reviewee__organization=self.organization,
                                        reviewee__email='dana@acme.example')
        ReviewerTokenFactory(cycle=self.cycle, completed_at=None)

    def user(self, email, organization=None, admin=False):
        user = User.objects.create_user(username=email, email=email, password='pw')
        UserProfile.objects.create(user=user, organization=organization or self.organization)
        (assign_organization_admin if admin else assign_organization_member)(user)
        return user

    def manager(self):
        user = self.user('robin@acme.example')
        UserProfile.objects.filter(user=user).update(can_create_cycles_for_others=True)
        unit = OrgUnit.objects.create(organization=self.organization, name='Sales')
        OrgUnitMembership.objects.create(
            unit=unit, role=OrgUnitMembership.MANAGER, row=0, col=0, reviewee=Reviewee.objects.get(email=user.email))
        OrgUnitMembership.objects.create(
            unit=unit, role=OrgUnitMembership.MEMBER, row=1, col=0, reviewee=self.cycle.reviewee)
        return User.objects.get(pk=user.pk)


class BuildAndSendReportTests(OpenReviewCase):
    def build(self):
        return self.client.get(reverse('generate_report', args=[self.cycle.uuid]))

    def send(self):
        return self.client.post(reverse('send_report_email', args=[self.cycle.uuid]))

    def test_a_reviewee_cannot_build_or_send_the_report_of_their_open_review(self):
        self.client.force_login(self.user('dana@acme.example'))

        self.assertEqual(self.build().status_code, 403)
        self.assertFalse(Report.objects.exists())

        generate_report(self.cycle)
        self.assertEqual(self.send().status_code, 403)
        self.assertEqual(mail.outbox, [])

    def test_the_page_of_an_open_review_offers_the_report_only_to_who_may_build_it(self):
        page = reverse('review_cycle_detail', args=[self.cycle.uuid])
        build = reverse('generate_report', args=[self.cycle.uuid])
        for user, offered in ((self.user('dana@acme.example'), False),
                              (self.user('hr@acme.example', admin=True), True)):
            with self.subTest(user=user.email):
                self.client.force_login(user)
                self.assertEqual(build in self.client.get(page).content.decode(), offered)

    def test_an_admin_and_a_manager_who_runs_the_review_can(self):
        for user in (self.user('hr@acme.example', admin=True), self.manager()):
            with self.subTest(user=user.email):
                mail.outbox.clear()
                self.client.force_login(user)
                self.assertEqual(self.build().status_code, 302)
                self.assertEqual(self.send().status_code, 302)
                self.assertEqual([m.to for m in mail.outbox if m.to != ['hr@acme.example']],
                                 [['dana@acme.example']] * 2)

    def test_a_reviewee_can_send_themselves_the_report_of_a_completed_review(self):
        self.cycle.status = 'completed'
        self.cycle.save()
        generate_report(self.cycle)
        self.client.force_login(self.user('dana@acme.example'))

        self.assertEqual(self.send().status_code, 302)
        self.assertEqual(len(mail.outbox), 1)


class ReportLinkOfAnOpenReviewTests(OpenReviewCase):
    def opens(self, user):
        self.client.force_login(user)
        response = self.client.get(reverse('reports:reviewee_report', args=[generate_report(self.cycle).access_token]))
        return 'reports/reviewee_report.html' in [t.name for t in response.templates]

    def test_only_an_admin_of_the_same_organization_passes_the_not_ready_page(self):
        self.assertTrue(self.opens(self.user('hr@acme.example', admin=True)))
        self.assertFalse(self.opens(self.user('hr@other.example', OrganizationFactory(), admin=True)))
        self.assertFalse(self.opens(self.user('dana@acme.example')))
