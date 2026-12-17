from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.factories import RevieweeFactory, UserProfileFactory
from accounts.models import Reviewee
from accounts.permissions import assign_organization_admin, assign_organization_member
from notifications.models import SentEmail
from questionnaires.factories import QuestionnaireFactory
from reports.models import Report
from reviews.emails_sent import emails_sent
from reviews.factories import ReviewCycleFactory
from reviews.groups import groups_for, label_of
from reviews.models import ReviewCycle, ReviewerToken


class EmailsSentTests(TestCase):
    def setUp(self):
        self.person = RevieweeFactory(name='Alex Morgan', email='alex@acme.example')
        self.org = self.person.organization
        self.cycle = ReviewCycleFactory(
            reviewee=self.person, questionnaire=QuestionnaireFactory(organization=self.org))
        self.cycle.tokens.all().delete()
        self.early = timezone.now() - timedelta(days=5)
        self.late = timezone.now() - timedelta(days=1)

    def token(self, category='peer', email='dana@acme.example', **fields):
        return ReviewerToken.objects.create(
            cycle=self.cycle, category=category, reviewer_email=email, **fields)

    def test_invitations_count_the_addressed_tokens_of_each_group_with_the_latest_date(self):
        self.token(email='dana@acme.example', invitation_sent_at=self.early)
        self.token(email='eli@acme.example', invitation_sent_at=self.late)
        self.token(email='fay@acme.example')
        self.token(category='manager', email='hank@acme.example', invitation_sent_at=self.early)

        rows = emails_sent(self.cycle)['invitations']

        groups = groups_for(self.cycle)
        self.assertEqual(
            [(r['group'], r['sent'], r['total'], r['at']) for r in rows],
            [(label_of(groups, code, 'review'), *numbers) for code, numbers in sorted(
                {'peer': (2, 3, self.late), 'manager': (1, 1, self.early)}.items(),
                key=lambda item: [g.code for g in groups].index(item[0]))],
            'one row per group, in the order and with the labels of the review')

    def test_a_group_with_addresses_and_no_invitation_sent_has_no_date(self):
        self.token(email='fay@acme.example')

        rows = emails_sent(self.cycle)['invitations']

        self.assertEqual([(r['sent'], r['total'], r['at']) for r in rows], [(0, 1, None)])

    def test_a_shared_link_token_is_no_invitation(self):
        self.token(email=None)
        self.token(email='')

        self.assertEqual(emails_sent(self.cycle)['invitations'], [])

    def test_reminders_show_only_groups_with_a_reminder_and_the_latest_date(self):
        self.token(email='dana@acme.example', invitation_sent_at=self.early, last_reminder_sent_at=self.early)
        self.token(email='eli@acme.example', invitation_sent_at=self.early, last_reminder_sent_at=self.late)
        self.token(category='manager', email='hank@acme.example', invitation_sent_at=self.early)

        rows = emails_sent(self.cycle)['reminders']

        self.assertEqual([(r['sent'], r['at']) for r in rows], [(2, self.late)])

    def test_a_closed_review_has_no_numbers_per_group(self):
        self.token(email='dana@acme.example', invitation_sent_at=self.early, last_reminder_sent_at=self.late)
        ReviewCycle.objects.filter(pk=self.cycle.pk).update(status='completed')

        facts = emails_sent(ReviewCycle.objects.get(pk=self.cycle.pk))

        self.assertEqual((facts['invitations'], facts['reminders']), ([], []),
                         'closing a review deletes the places nobody opened, so the numbers would be too low')

    def test_a_group_code_the_review_does_not_know_gets_its_code_as_the_label(self):
        self.token(category='gone', email='dana@acme.example', invitation_sent_at=self.early)

        self.assertEqual([r['group'] for r in emails_sent(self.cycle)['invitations']], ['gone'])

    def test_the_summary_and_the_report_email_come_from_the_sent_emails(self):
        report = Report.objects.create(cycle=self.cycle, report_data={})
        nothing = emails_sent(self.cycle, report)
        self.assertEqual((nothing['summary_at'], nothing['report_at']), (None, None))

        summary = SentEmail.objects.create(kind=SentEmail.CYCLE_SUMMARY, object_id=self.cycle.pk)
        ready = SentEmail.objects.create(kind=SentEmail.REPORT_READY, object_id=report.pk)
        SentEmail.objects.create(kind=SentEmail.REPORT_READY, object_id=report.pk + 1000)

        facts = emails_sent(self.cycle, report)
        self.assertEqual((facts['summary_at'], facts['report_at']), (summary.sent_at, ready.sent_at))

    def test_a_review_without_a_report_has_no_report_email(self):
        SentEmail.objects.create(kind=SentEmail.REPORT_READY, object_id=self.cycle.pk)

        self.assertIsNone(emails_sent(self.cycle)['report_at'],
                          'a report email of the report with the same number as the cycle is not this one')


class ReportEmailOutcomeTests(TestCase):
    def setUp(self):
        self.person = RevieweeFactory(email='alex@acme.example')
        self.org = self.person.organization
        self.cycle = ReviewCycleFactory(
            reviewee=self.person, questionnaire=QuestionnaireFactory(organization=self.org))

    def outcome(self, send, attach=True, email='alex@acme.example'):
        self.org.attach_report_pdf = attach
        self.org.save()
        Reviewee.objects.filter(pk=self.person.pk).update(email=email)
        ReviewCycle.objects.filter(pk=self.cycle.pk).update(send_report_email=send)
        return ReviewCycle.objects.get(pk=self.cycle.pk).report_email_outcome

    def test_the_outcomes(self):
        self.assertEqual(self.outcome(send=False), 'off')
        self.assertEqual(self.outcome(send=True, attach=True), 'pdf')
        self.assertEqual(self.outcome(send=True, attach=False), 'link')
        self.assertEqual(self.outcome(send=True, email=''), 'no_address')

    def test_no_choice_on_the_review_follows_the_organization(self):
        self.org.auto_send_report_email = False
        self.org.save()
        self.assertEqual(self.outcome(send=None), 'off')


class OverviewVisibilityTests(TestCase):
    def setUp(self):
        self.admin = UserProfileFactory().user
        self.org = self.admin.profile.organization
        assign_organization_admin(self.admin)
        self.person = RevieweeFactory(organization=self.org, email='alex@acme.example')
        self.cycle = ReviewCycleFactory(
            reviewee=self.person, questionnaire=QuestionnaireFactory(organization=self.org))
        self.url = reverse('review_cycle_detail', args=[self.cycle.uuid])

    def context(self, user):
        self.client.force_login(user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        return response.context

    def test_an_admin_gets_the_overview(self):
        self.assertIn('emails_sent', self.context(self.admin))

    def test_the_reviewee_gets_no_overview(self):
        reviewee = UserProfileFactory(organization=self.org, user__email='alex@acme.example').user
        assign_organization_member(reviewee)

        self.assertNotIn('emails_sent', self.context(reviewee),
                         'reminder numbers per group tell who did not answer')
