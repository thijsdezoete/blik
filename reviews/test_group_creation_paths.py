from django.test import TestCase
from django.urls import reverse

from accounts.factories import RevieweeFactory, UserProfileFactory
from accounts.models import SetupReviewer
from accounts.permissions import assign_organization_admin
from blik.admin_views import form_groups, labelled_progress, reviewer_state
from questionnaires.factories import QuestionnaireFactory
from reviews.factories import ReviewCycleFactory, ReviewerTokenFactory
from reviews.group_settings import add_group, change_group, reorder_groups
from reviews.groups import groups_for
from reviews.models import ReviewCycle
from reviews.setup import review_setup, save_review_setup
from reviews.templatetags.reviewer_groups import start_groups


class GroupCreationPathsTests(TestCase):
    def setUp(self):
        profile = UserProfileFactory()
        self.org = profile.organization
        assign_organization_admin(profile.user)
        self.client.force_login(profile.user)
        self.questionnaire = QuestionnaireFactory(organization=self.org, is_default=True)
        self.alex = RevieweeFactory(organization=self.org, name='Alex Morgan', email='alex@acme.example')
        self.blair = RevieweeFactory(organization=self.org, name='Blair Chen', email='blair@acme.example')
        self.casey = RevieweeFactory(organization=self.org, name='Casey Jones', email='casey@acme.example')
        self.customers = add_group(self.org, 'Customers', 'other', 'berry').code
        self.flags = {f'include_{code}': True for code in (
            'self', 'peer', 'manager', 'direct_report', self.customers)}
        self.saved = save_review_setup(
            self.alex, self.questionnaire, self.flags,
            {'peer': [self.blair], self.customers: [self.casey]}, {})
        change_group(self.org, 'peer', is_on=False)

    def post_quick(self, **fields):
        return self.client.post(reverse('quick_cycle_create', args=[self.alex.uuid]), {
            'questionnaire_id': self.questionnaire.pk, **fields})

    def previous_cycle(self):
        change_group(self.org, 'peer', is_on=True)
        cycle = ReviewCycleFactory(reviewee=self.alex, questionnaire=self.questionnaire)
        ReviewerTokenFactory(cycle=cycle, category='peer', reviewer_email='blair@acme.example')
        ReviewerTokenFactory(cycle=cycle, category=self.customers, reviewer_email='casey@acme.example')
        change_group(self.org, 'peer', is_on=False)
        return cycle

    def test_cycle_form_ignores_posted_disabled_groups(self):
        response = self.client.post(reverse('review_cycle_create'), {
            'creation_mode': 'single', 'questionnaire': self.questionnaire.pk, 'reviewee': self.alex.pk,
            'categories_submitted': '1',
            **{key: 'on' for key in self.flags},
            'self_emails': 'alex@acme.example', 'peer_emails': 'blair@acme.example',
            'manager_emails': 'manager@acme.example', 'direct_report_emails': 'report@acme.example',
            f'{self.customers}_emails': 'casey@acme.example',
        })

        self.assertEqual(response.status_code, 302)
        cycle = ReviewCycle.objects.get(reviewee=self.alex)
        self.assertEqual(cycle.active_categories, ['self', 'manager', 'direct_report', self.customers])
        self.assertTrue(cycle.tokens.filter(category=self.customers, reviewer_email='casey@acme.example').exists())
        self.assertFalse(cycle.tokens.filter(category='peer').exists())

    def test_start_dialog_allocates_link_tokens_only_for_enabled_chart_kinds(self):
        self.saved.delete()

        response = self.post_quick(categories_submitted='1', **{key: 'on' for key in self.flags})

        self.assertEqual(response.status_code, 302)
        cycle = ReviewCycle.objects.get(reviewee=self.alex)
        self.assertEqual(cycle.active_categories, ['self', 'manager', 'direct_report', self.customers])
        self.assertEqual(list(cycle.tokens.filter(reviewer_email__isnull=True).values_list('category', flat=True)),
                         ['manager'])

    def test_start_dialog_without_peer_or_manager_allocates_no_link_tokens(self):
        self.saved.delete()
        change_group(self.org, 'manager', is_on=False)

        self.post_quick()

        cycle = ReviewCycle.objects.get(reviewee=self.alex)
        self.assertEqual(cycle.active_categories, ['self', 'direct_report', self.customers])
        self.assertFalse(cycle.tokens.filter(reviewer_email__isnull=True).exists())

    def test_bulk_saved_list_leaves_out_disabled_groups(self):
        self.assertEqual(review_setup(self.alex).source, 'saved')
        response = self.client.post(reverse('review_cycle_create'), {
            'creation_mode': 'bulk', 'bulk_source': 'chart', 'questionnaire': self.questionnaire.pk,
            'categories_submitted': '1', **{key: 'on' for key in self.flags},
        })

        self.assertRedirects(response, reverse('bulk_send_invitations'), fetch_redirect_response=False)
        cycle = ReviewCycle.objects.get(reviewee=self.alex)
        self.assertFalse(cycle.tokens.filter(category='peer').exists())
        self.assertTrue(cycle.tokens.filter(category=self.customers, reviewer_email='casey@acme.example').exists())

    def test_saved_list_omits_disabled_group_and_keeps_customers(self):
        setup = review_setup(self.alex)

        self.assertNotIn('peer', setup.people)
        self.assertEqual(setup.people[self.customers], [self.casey])
        self.assertNotIn(self.blair, [person for people in setup.people.values() for person in people])

    def test_saving_a_disabled_group_creates_no_reviewer_row(self):
        save_review_setup(self.alex, self.questionnaire, self.flags, {'peer': [self.blair]}, {})

        self.assertFalse(SetupReviewer.objects.filter(setup__reviewee=self.alex, category='peer').exists())

    def test_quick_create_does_not_restore_peers_from_previous_review(self):
        self.saved.delete()
        previous = self.previous_cycle()

        self.post_quick(source_cycle_uuid=previous.uuid)

        cycle = self.alex.review_cycles.first()
        self.assertNotEqual(cycle.pk, previous.pk)
        self.assertFalse(cycle.collects('peer'))
        self.assertFalse(cycle.tokens.filter(category='peer').exists())
        self.assertTrue(cycle.tokens.filter(category=self.customers).exists())

    def test_manager_keeps_a_person_who_also_fits_customers(self):
        saved = save_review_setup(self.alex, self.questionnaire, self.flags,
                                  {self.customers: [self.blair], 'manager': [self.blair]}, {})

        self.assertEqual(list(saved.reviewers.values_list('category', 'person_id')), [('manager', self.blair.pk)])

    def test_previous_setup_reads_flags_only_for_current_groups(self):
        self.saved.delete()
        self.previous_cycle()

        setup = review_setup(self.alex, source='previous', with_previous=True)

        self.assertEqual(setup.source, 'previous')
        self.assertEqual(setup.flags, {'include_self': True, 'include_manager': True,
                                      'include_direct_report': True, f'include_{self.customers}': True})

    def test_bulk_previous_filters_disabled_groups_with_and_without_saved_list(self):
        previous = self.previous_cycle()
        for saved in (True, False):
            with self.subTest(saved=saved):
                if not saved:
                    self.saved.delete()
                response = self.client.post(reverse('review_cycle_create'), {
                    'creation_mode': 'bulk', 'bulk_source': 'previous',
                })
                self.assertRedirects(response, reverse('bulk_send_invitations'), fetch_redirect_response=False)
                cycle = self.alex.review_cycles.first()
                self.assertNotEqual(cycle.pk, previous.pk)
                self.assertFalse(cycle.collects('peer'))
                self.assertFalse(cycle.tokens.filter(category='peer').exists())
                self.assertTrue(cycle.tokens.filter(category=self.customers, reviewer_email='casey@acme.example').exists())
                cycle.delete()

    def test_forms_follow_custom_order_and_names(self):
        change_group(self.org, 'manager', name='Project leads')
        reorder_groups(self.org, [self.customers, 'direct_report', 'manager', 'peer'])

        rows = form_groups(groups_for(self.org))

        self.assertEqual([row['code'] for row in rows], ['self', self.customers, 'direct_report', 'manager'])
        self.assertEqual(rows[1]['card'], 'Customers')
        self.assertEqual(rows[1]['description'], 'You add the reviewers by hand')
        self.assertEqual(rows[1]['picker_help'], '')
        self.assertEqual(rows[-1]['picker'], 'Project leads')
        self.assertEqual([row['code'] for row in start_groups(self.org)],
                         ['self', self.customers, 'direct_report', 'manager'])

    def test_start_dialog_selects_current_groups_without_a_saved_list_or_cycle(self):
        self.saved.delete()

        response = self.client.get(reverse('reviewee_list'))

        item = next(item for item in response.context['reviewees_with_latest'] if item['reviewee'] == self.alex)
        self.assertEqual(item['start_categories'], ['self', 'manager', 'direct_report', self.customers])

    def test_bulk_preview_keeps_the_created_cycles_groups_after_settings_change(self):
        reorder_groups(self.org, [self.customers, 'direct_report', 'manager', 'peer'])
        cycle = ReviewCycleFactory(reviewee=self.alex, questionnaire=self.questionnaire)
        ReviewerTokenFactory(cycle=cycle, category=self.customers, reviewer_email='casey@acme.example')
        session = self.client.session
        session['pending_invitation_cycles'] = [str(cycle.uuid)]
        session['pending_bulk_source'] = 'chart'
        session.save()
        change_group(self.org, self.customers, name='Project leads')
        reorder_groups(self.org, ['manager', 'peer', 'direct_report', self.customers])

        response = self.client.get(reverse('bulk_send_invitations'))

        self.assertEqual(response.context['columns'], ['Self', 'Customers', 'Direct reports', 'Manager'])
        self.assertEqual(response.context['cycle_summaries'][0]['counts'], [0, 1, 0, 0])

    def test_progress_uses_cycle_order_names_and_colours_after_settings_change(self):
        reorder_groups(self.org, [self.customers, 'direct_report', 'manager', 'peer'])
        cycle = ReviewCycleFactory(reviewee=self.alex, questionnaire=self.questionnaire)
        change_group(self.org, self.customers, name='Project leads', colour='olive')
        reorder_groups(self.org, ['manager', 'peer', 'direct_report', self.customers])

        rows = labelled_progress(cycle)

        self.assertEqual([row['category'] for row in rows], ['self', self.customers, 'direct_report', 'manager'])
        self.assertEqual(rows[1]['label'], 'Customers')
        self.assertEqual(rows[1]['colour_class'], 'group-berry')

    def test_reviewee_counts_follow_current_order_for_each_source(self):
        reorder_groups(self.org, [self.customers, 'direct_report', 'manager', 'peer'])
        for source in ('saved', 'chart', 'previous'):
            with self.subTest(source=source):
                counts = [(source, {self.alex.pk: {
                    'peer': 3, 'manager': 1, 'direct_report': 2, self.customers: 4}})]

                state = reviewer_state(self.alex, counts, groups_for(self.org))

                self.assertEqual(state, {'source': source, 'counts': [
                    ('Customers', 4), ('Direct Reports', 2), ('Manager', 1)]})

    def test_invitation_groups_and_tokens_follow_the_cycle_order(self):
        reorder_groups(self.org, [self.customers, 'direct_report', 'manager', 'peer'])
        cycle = ReviewCycleFactory(reviewee=self.alex, questionnaire=self.questionnaire)
        for code in ('self', 'manager', 'direct_report', self.customers):
            ReviewerTokenFactory(cycle=cycle, category=code)
        change_group(self.org, self.customers, name='Project leads')
        reorder_groups(self.org, ['manager', 'peer', 'direct_report', self.customers])

        response = self.client.get(reverse('manage_invitations', args=[cycle.uuid]))

        self.assertEqual([group['code'] for group in response.context['invite_groups']],
                         [self.customers, 'direct_report', 'manager'])
        self.assertEqual(list(response.context['tokens_by_category']),
                         ['Self Assessment', 'Customers', 'Direct Report Review', 'Manager Review'])

    def test_cycle_detail_status_blocks_follow_the_cycle_order(self):
        change_group(self.org, 'peer', is_on=True)
        reorder_groups(self.org, [self.customers, 'peer', 'manager', 'direct_report'])
        cycle = ReviewCycleFactory(reviewee=self.alex, questionnaire=self.questionnaire)
        tokens = {code: ReviewerTokenFactory(cycle=cycle, category=code)
                  for code in ('manager', 'direct_report', self.customers, 'peer', 'self')}
        change_group(self.org, self.customers, name='Project leads')
        reorder_groups(self.org, ['manager', 'peer', 'direct_report', self.customers])

        response = self.client.get(reverse('review_cycle_detail', args=[cycle.uuid]))

        self.assertEqual(list(response.context['tokens_by_category'].items()), [
            ('Self Assessment', [tokens['self']]),
            ('Customers', [tokens[self.customers]]),
            ('Peer Review', [tokens['peer']]),
            ('Manager Review', [tokens['manager']]),
            ('Direct Report Review', [tokens['direct_report']]),
        ])


class DefaultGroupOrderTests(TestCase):
    def test_setup_people_follow_default_group_order(self):
        reviewee = RevieweeFactory(name='Alex Morgan', email='alex@acme.example')

        self.assertEqual(list(review_setup(reviewee).people), ['peer', 'manager', 'direct_report'])
