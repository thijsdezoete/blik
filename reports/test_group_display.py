from copy import deepcopy
from dataclasses import replace

from django.template.loader import render_to_string
from django.test import TestCase
from django.utils import translation

from accounts.models import Reviewee
from core.models import Organization
from questionnaires.models import Question, Questionnaire, QuestionSection
from reviews.group_settings import add_group, change_group, delete_group, reorder_groups
from reviews.groups import MANAGER, OTHER, groups_for
from reviews.models import Response, ReviewCycle, ReviewerToken
from reviews.palette import NEUTRAL_INK, SELF_INK, light

from .context import build_report_context
from .models import Report
from .pdf import _pdf_context, _radar_groups
from .services import generate_report


class GroupDisplayTests(TestCase):
    def setUp(self):
        language = translation.override('en')
        language.__enter__()
        self.addCleanup(language.__exit__, None, None, None)
        self.organization = Organization.objects.create(
            name='Acme', email='org@acme.example', min_responses_for_anonymity=3,
        )
        self.customers = add_group(self.organization, 'Customers', OTHER, 'berry')
        self.leads = add_group(self.organization, 'Project leads', MANAGER, 'olive')
        questionnaire = Questionnaire.objects.create(name='Skills', organization=self.organization)
        self.questions = []
        for order, title in enumerate(('Craft', 'Teamwork')):
            section = QuestionSection.objects.create(questionnaire=questionnaire, title=title, order=order)
            self.questions.append(Question.objects.create(
                section=section, question_text='Solves problems', question_type='rating',
                config={'min': 1, 'max': 5},
            ))
        reviewee = Reviewee.objects.create(name='Dana', email='dana@acme.example', organization=self.organization)
        self.cycle = ReviewCycle.objects.create(
            reviewee=reviewee, questionnaire=questionnaire, status='completed',
        )
        for code, count in [('self', 1), ('peer', 3), ('manager', 1),
                            (self.customers.code, 2), (self.leads.code, 1)]:
            self.add_answers(code, count)
        self.report = generate_report(self.cycle, notify=False)

    def add_answers(self, code, count):
        for _ in range(count):
            token = ReviewerToken.objects.create(cycle=self.cycle, category=code)
            for question in self.questions:
                Response.objects.create(
                    cycle=self.cycle, question=question, token=token, category=code, answer_data={'value': 4},
                )

    def context(self):
        return build_report_context(self.report, is_admin_view=False)

    def test_threshold_hides_customers_but_keeps_both_manager_groups(self):
        data = self.context()['report_data']
        scores = data['section_summary']['Craft']
        self.assertTrue(scores[self.customers.code]['insufficient'])
        self.assertNotIn(self.customers.code, data['charts']['overall'])
        for code in ('self', 'peer', 'manager', self.leads.code):
            self.assertEqual(scores[code], 4.0)
        question = next(iter(next(iter(data['by_section'].values()))['questions'].values()))
        for code in ('manager', self.leads.code):
            self.assertEqual(question['by_category'][code]['count'], 1)

    def test_chart_groups_have_cycle_order_labels_and_palette_keys(self):
        context = self.context()
        self.assertIn('report_groups', context)
        self.assertEqual(context['report_groups'], [
            {'code': 'self', 'label': 'Self', 'colour': 'self'},
            {'code': 'peer', 'label': 'Peers', 'colour': 'green'},
            {'code': 'manager', 'label': 'Manager', 'colour': 'amber'},
            {'code': 'direct_report', 'label': 'Direct Reports', 'colour': 'blue'},
            {'code': self.customers.code, 'label': 'Customers', 'colour': 'berry'},
            {'code': self.leads.code, 'label': 'Project leads', 'colour': 'olive'},
        ])

    def test_regeneration_keeps_cycle_data_and_groups_after_settings_change(self):
        before = self.context()
        stored = deepcopy(self.report.report_data)
        change_group(self.organization, 'manager', name='Boss')
        change_group(self.organization, self.leads.code, kind=OTHER)
        change_group(self.organization, self.customers.code, colour='purple')
        reorder_groups(self.organization, [self.customers.code, 'peer', 'manager', 'direct_report', self.leads.code])
        change_group(self.organization, 'peer', is_on=False)
        delete_group(self.organization, self.leads.code)

        self.cycle = ReviewCycle.objects.get(pk=self.cycle.pk)
        self.report = generate_report(self.cycle, notify=False)
        after = self.context()

        self.assertEqual(self.report.report_data, stored)
        self.assertEqual(after['report_data'], before['report_data'])
        self.assertIn('report_groups', after)
        self.assertEqual(after['report_groups'], before['report_groups'])

    def test_report_others_contains_only_collected_non_self_groups(self):
        self.cycle.collect({'include_direct_report': False})
        self.cycle.save()
        context = self.context()
        self.assertIn('report_others', context)
        self.assertEqual([group.code for group in context['report_others']],
                         ['peer', 'manager', self.customers.code, self.leads.code])

    def test_pdf_radar_uses_web_palette_and_dashed_self(self):
        polygons = {group['category']: group for group in _pdf_context(self.report)['radar_groups']}
        self.assertEqual(polygons['peer']['colour'], light('green'))
        self.assertEqual(polygons['manager']['colour'], light('amber'))
        self.assertEqual(polygons[self.leads.code]['colour'], light('olive'))
        self.assertEqual(polygons['self']['colour'], SELF_INK)
        self.assertTrue(polygons['self']['dashed'])
        self.assertFalse(polygons['peer']['dashed'])
        self.assertNotIn(self.customers.code, polygons)

    def test_pdf_unknown_colour_or_code_is_neutral(self):
        groups = [replace(group, colour='unknown') if group.code == 'peer' else group
                  for group in groups_for(self.cycle)]
        polygons = _radar_groups({'groups': [{'category': 'peer'}, {'category': 'customer'}]}, groups)
        self.assertEqual([group['colour'] for group in polygons], [NEUTRAL_INK, NEUTRAL_INK])
        self.assertFalse(any(group['dashed'] for group in polygons))

    def test_report_code_missing_from_cycle_follows_known_groups_with_neutral_colour(self):
        self.add_answers('customer', 3)
        self.report = generate_report(self.cycle, notify=False)
        context = self.context()
        self.assertIn('report_groups', context)
        self.assertEqual([group['code'] for group in context['report_groups']],
                         ['self', 'peer', 'manager', 'direct_report', self.customers.code, self.leads.code, 'customer'])
        self.assertEqual(context['report_groups'][-1], {'code': 'customer', 'label': 'customer', 'colour': 'none'})


class ReportGroupSentenceTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(name='Acme', email='org@acme.example')
        self.questionnaire = Questionnaire.objects.create(name='Skills', organization=self.organization)
        self.reviewee = Reviewee.objects.create(
            name='Dana', email='dana@acme.example', organization=self.organization,
        )

    def report_context(self, cycle):
        report = Report(cycle=cycle, report_data={
            'schema': 2, 'by_section': {},
            'insights': {'overall_sentiment': {'score': 4.0, 'rating': 'strong'}},
        })
        return build_report_context(report, is_admin_view=False)

    def test_default_cycle_not_collecting_peers_keeps_the_existing_sentence(self):
        cycle = ReviewCycle.objects.create(
            reviewee=self.reviewee, questionnaire=self.questionnaire, include_peer=False,
        )
        # Later settings do not change the default groups copied into this review.
        change_group(self.organization, 'peer', is_on=False)
        cycle.refresh_from_db()
        self.assertFalse(cycle.groups.get(code='peer').collected)
        with translation.override('en'):
            context = self.report_context(cycle)
            self.assertEqual([group.code for group in context['report_others']], ['manager', 'direct_report'])
            html = render_to_string('reports/_report_content.html', context)
        self.assertIn('Based on feedback from peers, managers, and direct reports', html)
        self.assertNotIn('Based on feedback from Manager, Direct Reports', html)

    def test_cycle_created_with_peers_off_names_the_collected_groups(self):
        change_group(self.organization, 'peer', is_on=False)
        cycle = ReviewCycle.objects.create(reviewee=self.reviewee, questionnaire=self.questionnaire)
        self.assertFalse(cycle.groups.filter(code='peer').exists())
        # Switching peers back on does not add them to the copy in this review.
        change_group(self.organization, 'peer', is_on=True)
        cycle.refresh_from_db()
        with translation.override('en'):
            context = self.report_context(cycle)
            self.assertEqual([group.code for group in context['report_others']], ['manager', 'direct_report'])
            html = render_to_string('reports/_report_content.html', context)
        self.assertIn('Based on feedback from Manager, Direct Reports', html)
        self.assertNotIn('Based on feedback from peers, managers, and direct reports', html)
