from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from django.test import SimpleTestCase, TestCase

from accounts.models import Reviewee
from core.models import Organization
from questionnaires.models import Questionnaire
from reviews.models import ReviewCycle

from .over_time import groups_over_time, results_over_time, scores_per_group


class ResultsOverTimeTests(SimpleTestCase):
    def setUp(self):
        self.questionnaire = SimpleNamespace(pk=1, name='Skills')

    def review(self, day=1, questionnaire=None, display_data=None, score=3.9):
        return {
            'cycle': SimpleNamespace(
                created_at=datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=day),
                questionnaire=questionnaire if questionnaire is not None else self.questionnaire,
            ),
            'report': object(),
            'score': score,
            'display_data': display_data if display_data is not None else {
                'insights': {'overall_sentiment': {'self_avg': 4.1}},
                'section_summary': {'Growth': {'self': 4.1, 'peer': 3.9}},
            },
        }

    def test_one_review_gives_one_point_and_one_column(self):
        review = self.review()

        result = results_over_time([review])

        self.assertEqual(result['points'], [
            {'date': review['cycle'].created_at, 'others': 3.9, 'self': 4.1},
        ])
        self.assertEqual(result['reviews'], [review])
        self.assertEqual(result['sections'], [{'title': 'Growth', 'scores': [3.9], 'change': None}])
        self.assertEqual(result['went_up'], [])
        self.assertEqual(result['went_down'], [])
        self.assertIsNone(result['since'])

    def test_reviews_are_oldest_first_and_the_last_six(self):
        reviews = [self.review(day=day) for day in range(7, 0, -1)]

        result = results_over_time(reviews)

        self.assertEqual(len(result['reviews']), 6)
        self.assertEqual(result['reviews'], list(reversed(reviews[:6])))
        self.assertNotIn(reviews[-1], result['reviews'])
        self.assertIs(result['reviews'][-1], reviews[0])
        self.assertEqual([point['date'] for point in result['points']],
                         [review['cycle'].created_at for review in reversed(reviews[:6])])

    def test_another_questionnaire_is_left_out(self):
        other = SimpleNamespace(pk=2, name='Leadership')
        latest = self.review(day=3)
        middle = self.review(day=2, questionnaire=other)
        oldest = self.review(day=1)

        result = results_over_time([latest, middle, oldest])

        self.assertIs(result['questionnaire'], self.questionnaire)
        self.assertEqual(result['reviews'], [oldest, latest])
        self.assertEqual([point['date'] for point in result['points']],
                         [oldest['cycle'].created_at, latest['cycle'].created_at])
        self.assertEqual(result['questionnaires'], [self.questionnaire, other])

    def test_the_chosen_questionnaire_wins_and_a_wrong_choice_falls_back(self):
        other = SimpleNamespace(pk=2, name='Leadership')
        active = self.review(day=3, questionnaire=SimpleNamespace(pk=3, name='Teamwork'))
        active.update(report=None, display_data=None, score=None)
        latest = self.review(day=2)
        oldest = self.review(day=1, questionnaire=other)
        reviews = [active, latest, oldest]

        chosen = results_over_time(reviews, questionnaire_id=str(other.pk))

        self.assertIs(chosen['questionnaire'], other)
        self.assertEqual(chosen['reviews'], [oldest])
        self.assertEqual(chosen['questionnaires'], [self.questionnaire, other])
        for choice in ('x', '999', '3', '', None):
            with self.subTest(choice=choice):
                result = results_over_time(reviews, questionnaire_id=choice)
                self.assertIs(result['questionnaire'], self.questionnaire)
                self.assertEqual(result['reviews'], [latest])

    def test_a_section_score_is_the_mean_of_the_other_groups(self):
        oldest = self.review(day=1, display_data={'section_summary': {
            'Growth': {'self': 5.0, 'peer': 4.0, 'manager': 3.0},
            'Retired section': {'manager': 4.0},
        }})
        latest = self.review(day=2, display_data={'section_summary': {
            'Teamwork': {'self': 5.0, 'peer': 3.33, 'manager': 4.0},
            'Growth': {'self': 5.0, 'peer': {'insufficient': True, 'message': 'm'}, 'manager': 3.0},
            'Self only': {'self': 5.0, 'peer': None, 'manager': 'missing'},
            'Boolean value': {'peer': True, 'manager': 4.0},
        }})

        result = results_over_time([latest, oldest])

        self.assertEqual(result['sections'], [
            {'title': 'Teamwork', 'scores': [None, 3.67], 'change': None},
            {'title': 'Growth', 'scores': [3.5, 3.0], 'change': None},
            {'title': 'Self only', 'scores': [None, None], 'change': None},
            {'title': 'Boolean value', 'scores': [None, 4.0], 'change': None},
            {'title': 'Retired section', 'scores': [4.0, None], 'change': None},
        ])

    def test_trends_fill_the_change_and_the_two_lists(self):
        changes = {'Growth': 0.74, 'Teamwork': 0.5, 'Planning': 0.5,
                   'Delivery': 0.2, 'Communication': -0.1, 'Leadership': 0.04, 'Initiative': -0.04}
        latest = self.review(day=2, display_data={
            'section_summary': {title: {'manager': 4.0} for title in changes},
            'comparison': {
                'section_trends': {title: {'change': change} for title, change in changes.items()},
                'previous_cycle_date': '2025-11-26',
            },
        })

        result = results_over_time([latest, self.review()])

        self.assertEqual({section['title']: section['change'] for section in result['sections']}, {
            'Growth': 0.7, 'Teamwork': 0.5, 'Planning': 0.5, 'Delivery': 0.2,
            'Communication': -0.1, 'Leadership': 0.0, 'Initiative': 0.0,
        })
        self.assertEqual(result['went_up'], [
            {'title': 'Growth', 'change': 0.7},
            {'title': 'Teamwork', 'change': 0.5},
            {'title': 'Planning', 'change': 0.5},
        ])
        self.assertEqual(result['went_down'], [{'title': 'Communication', 'change': -0.1}])
        self.assertEqual(result['since'], date(2025, 11, 26))

    def test_no_trends_in_the_readers_version(self):
        oldest = self.review(day=1)
        oldest['display_data']['comparison'] = {
            'section_trends': {'Growth': {'change': 0.7}},
            'previous_cycle_date': '2025-11-26',
        }
        latest = self.review(day=2)
        for comparison in ({'previous_cycle_date': '2026-01-02'},
                           {'section_trends': {}, 'previous_cycle_date': '2026-01-02'}):
            with self.subTest(comparison=comparison):
                latest['display_data']['comparison'] = comparison

                result = results_over_time([latest, oldest])

                self.assertEqual([section['change'] for section in result['sections']], [None])
                self.assertEqual(result['went_up'], [])
                self.assertEqual(result['went_down'], [])
                self.assertIsNone(result['since'])

    def test_old_report_data_gives_no_error(self):
        for display_data in ({}, {'insights': {}}, {'insights': {'overall_sentiment': {}}},
                             {'insights': None, 'section_summary': None, 'comparison': None}):
            with self.subTest(display_data=display_data):
                result = results_over_time([self.review(display_data=display_data, score=None)])

                self.assertIsNone(result['points'][0]['self'])
                self.assertIsNone(result['points'][0]['others'])
                self.assertEqual(result['sections'], [])
                self.assertEqual(result['went_up'], [])
                self.assertEqual(result['went_down'], [])
                self.assertIsNone(result['since'])

    def test_no_report_gives_none(self):
        review = self.review()
        review.update(report=None, display_data=None, score=None)

        self.assertIsNone(results_over_time([]))
        self.assertIsNone(results_over_time([review]))


class ScoresPerGroupTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        organization = Organization.objects.create(name='Acme', email='org@acme.example')
        questionnaire = Questionnaire.objects.create(name='Skills', organization=organization)
        reviewee = Reviewee.objects.create(
            name='Maya Jansen', email='maya@acme.example', organization=organization,
        )
        cls.cycle = ReviewCycle.objects.create(
            reviewee=reviewee, questionnaire=questionnaire, status='completed',
        )

    def test_an_empty_or_absent_section_summary_gives_no_card(self):
        for data in (None, {}, {'section_summary': None}, {'section_summary': {}}):
            with self.subTest(display_data=data):
                review = {'cycle': self.cycle, 'display_data': data}

                self.assertIsNone(scores_per_group(review))

    def test_a_group_gets_its_mean_per_review_and_none_where_it_is_hidden(self):
        older = {'cycle': self.cycle, 'display_data': {'section_summary': {
            'Growth': {'self': 5.0, 'peer': 4.0, 'manager': 3.0},
            'Teamwork': {'peer': 5.0, 'manager': 4.0},
        }}}
        newer = {'cycle': self.cycle, 'display_data': {'section_summary': {
            'Growth': {'peer': {'insufficient': True, 'message': 'm'}, 'manager': 4.0, 'customers': 2.0},
            'Teamwork': {'peer': 5.0, 'manager': True},
        }}}
        without_numbers = {'cycle': self.cycle, 'display_data': None}

        self.assertEqual(groups_over_time([without_numbers, older, newer]), [
            {'label': 'Peers', 'colour': 'green', 'on': False, 'values': [None, 4.5, None]},
            {'label': 'Manager', 'colour': 'amber', 'on': True, 'values': [None, 3.5, 4.0]},
            {'label': 'customers', 'colour': 'none', 'on': False, 'values': [None, None, 2.0]},
        ])

    def test_a_hidden_group_has_no_numbers(self):
        review = {'cycle': self.cycle, 'display_data': {'section_summary': {
            'Growth': {'manager': 3.0, 'peer': {'insufficient': True, 'message': 'm'}, 'self': 5.0},
            'Teamwork': {'peer': {'insufficient': True, 'message': 'later'}, 'manager': 4.0},
        }}}

        result = scores_per_group(review)

        self.assertIs(result['cycle'], self.cycle)
        self.assertEqual(result['sections'], ['Growth', 'Teamwork'])
        self.assertEqual(result['rows'], [
            {'label': 'Self', 'colour': 'self', 'hidden': None,
             'cells': [{'score': 5.0, 'heat': 65}, {'score': None, 'heat': 0}]},
            {'label': 'Peers', 'colour': 'green', 'hidden': 'm', 'cells': []},
            {'label': 'Manager', 'colour': 'amber', 'hidden': None,
             'cells': [{'score': 3.0, 'heat': 17}, {'score': 4.0, 'heat': 41}]},
        ])
        self.assertEqual(result['all_others'], [{'score': 3.0, 'heat': 17}, {'score': 4.0, 'heat': 41}])

    def test_unknown_groups_get_one_row_each_after_the_known_groups(self):
        review = {'cycle': self.cycle, 'display_data': {'section_summary': {
            'Growth': {'customers': 5.0, 'manager': 3.0},
            'Teamwork': {'customers': 3.0, 'partners': 5.0, 'manager': 4.0},
        }}}

        result = scores_per_group(review)

        self.assertEqual(result['rows'], [
            {'label': 'Manager', 'colour': 'amber', 'hidden': None,
             'cells': [{'score': 3.0, 'heat': 17}, {'score': 4.0, 'heat': 41}]},
            {'label': 'customers', 'colour': 'none', 'hidden': None,
             'cells': [{'score': 5.0, 'heat': 65}, {'score': 3.0, 'heat': 17}]},
            {'label': 'partners', 'colour': 'none', 'hidden': None,
             'cells': [{'score': None, 'heat': 0}, {'score': 5.0, 'heat': 65}]},
        ])
        self.assertEqual(result['all_others'], [{'score': 4.0, 'heat': 41}, {'score': 4.0, 'heat': 41}])

    def test_a_hidden_unknown_group_has_no_cells(self):
        review = {'cycle': self.cycle, 'display_data': {'section_summary': {
            'Growth': {'customers': {'insufficient': True, 'message': 'm'}, 'manager': 3.0},
            'Teamwork': {'customers': {'insufficient': True, 'message': 'm'}, 'manager': 4.0},
        }}}

        result = scores_per_group(review)

        self.assertEqual(result['rows'][-1], {
            'label': 'customers', 'colour': 'none', 'hidden': 'm', 'cells': [],
        })
        self.assertEqual(result['all_others'], [{'score': 3.0, 'heat': 17}, {'score': 4.0, 'heat': 41}])

    def test_heat_follows_the_score(self):
        review = {'cycle': self.cycle, 'display_data': {'section_summary': {
            'Growth': {'manager': 3.0},
            'Teamwork': {'manager': 4.0},
            'Planning': {'manager': 5.0},
            'Delivery': {'manager': 1.0},
            'Communication': {'self': 5.0},
            'Boolean value': {'manager': True},
            'Old score': {'manager': 7.9},
        }}}

        result = scores_per_group(review)

        expected = [{'score': 3.0, 'heat': 17}, {'score': 4.0, 'heat': 41},
                    {'score': 5.0, 'heat': 65}, {'score': 1.0, 'heat': 0}, {'score': None, 'heat': 0},
                    {'score': None, 'heat': 0}, {'score': 7.9, 'heat': 100}]
        self.assertEqual(result['rows'][-1]['cells'], expected)
        self.assertEqual(result['all_others'], expected)
