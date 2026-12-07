"""The person page's level cards use only the reader's report data."""
import copy

from django.test import SimpleTestCase
from django.utils import translation

from reports.dreyfus_service import agency_profile_with_texts, skill_profile_with_texts
from reports.levels import level_cards


class LevelCardsTest(SimpleTestCase):

    def setUp(self):
        self.enterContext(translation.override('en'))
        self.skill = skill_profile_with_texts({
            'skill_level': 3.4, 'stage': 3, 'confidence': 1.0, 'contributing_questions': [],
        })
        self.agency = agency_profile_with_texts({
            'agency_level': 3.0, 'stage': 3, 'confidence': 1.0, 'contributing_questions': [],
        })

    def test_no_cards_without_a_level(self):
        for data in ({}, {'insights': None}, {'insights': {'skill_profile': None, 'agency_profile': None}}):
            with self.subTest(data=data):
                self.assertIsNone(level_cards(data))

    def test_the_skill_card_marks_the_stages_below_and_the_current_one(self):
        cards = level_cards({'insights': {'skill_profile': self.skill}})
        card = cards['skill']
        self.assertIsNone(cards['agency'])
        self.assertEqual([step['name'] for step in card['steps']],
                         ['Novice', 'Advanced Beginner', 'Competent', 'Proficient', 'Expert'])
        self.assertEqual([step['reached'] for step in card['steps']], [True, True, False, False, False])
        self.assertEqual([step['now'] for step in card['steps']], [False, False, True, False, False])
        self.assertEqual((card['name'], card['level'], card['next']), ('Competent', 3.4, 'Proficient'))
        self.assertEqual(card['description'], self.skill['stage_info']['description'])
        self.assertEqual(card['focus'], self.skill['stage_info']['development_focus'])

    def test_the_agency_card_lists_what_the_next_stage_takes(self):
        cards = level_cards({'insights': {'agency_profile': self.agency}})
        self.assertIsNone(cards['skill'])
        card = cards['agency']
        self.assertEqual((card['name'], card['level'], card['next']), ('Independent', 3.0, 'Proactive'))
        self.assertEqual(card['description'], self.agency['description'])
        self.assertEqual(card['focus'], self.agency['next_steps']['requirements'])
        self.assertEqual([step['name'] for step in card['steps']],
                         ['Directed', 'Assisted', 'Independent', 'Proactive', 'Self-Driven'])
        self.assertEqual([step['reached'] for step in card['steps']], [True, True, False, False, False])
        self.assertEqual([step['now'] for step in card['steps']], [False, False, True, False, False])

    def test_the_top_stage_has_no_next_stage(self):
        top = skill_profile_with_texts({
            'skill_level': 4.8, 'stage': 5, 'confidence': 1.0, 'contributing_questions': [],
        })
        card = level_cards({'insights': {'skill_profile': top}})['skill']
        self.assertEqual((card['next'], card['focus']), (None, []))

    def test_the_top_agency_stage_has_no_next_stage(self):
        top = agency_profile_with_texts({
            'agency_level': 4.8, 'stage': 5, 'confidence': 1.0, 'contributing_questions': [],
        })
        card = level_cards({'insights': {'agency_profile': top}})['agency']
        self.assertEqual((card['next'], card['focus']), (None, []))

    def test_a_profile_without_a_stage_number_gives_no_card(self):
        old = {'skill_stage': 'Competent', 'skill_level': 3.4, 'stage_key': 'competent'}
        old_agency = {'agency_stage': 'Independent', 'agency_level': 3.0}
        self.assertIsNone(level_cards({'insights': {'skill_profile': old, 'agency_profile': old_agency}}))

    def test_cards_require_a_whole_stage_between_one_and_five(self):
        for key, profile in (('skill_profile', self.skill), ('agency_profile', self.agency)):
            for stage in (None, '3', 'Competent', 0, 6, 2.5, True):
                with self.subTest(profile=key, stage=stage):
                    self.assertIsNone(level_cards({'insights': {key: {**profile, 'stage': stage}}}))

    def test_a_whole_numeric_stage_and_an_integer_level_give_a_card(self):
        profile = {**self.skill, 'stage': 3.0, 'skill_level': 3}
        card = level_cards({'insights': {'skill_profile': profile}})['skill']
        self.assertEqual(card['level'], 3.0)
        self.assertTrue(card['steps'][2]['now'])

    def test_cards_require_a_numeric_level(self):
        for key, profile, level_key in (('skill_profile', self.skill, 'skill_level'),
                                         ('agency_profile', self.agency, 'agency_level')):
            for level in (None, '3.0', True):
                with self.subTest(profile=key, level=level):
                    self.assertIsNone(level_cards({'insights': {key: {**profile, level_key: level}}}))

    def test_the_advice_lines_are_those_of_the_report_in_their_order(self):
        plan = {'action_items': [
            {'question_id': 7, 'key': 'a', 'text': 'Share a plan before the meeting.'},
            {'question_id': 9, 'key': 'b', 'text': 'Ask Maya for feedback each month.'},
        ]}
        cards = level_cards({'insights': {'skill_profile': self.skill, 'development_plan': plan}})
        self.assertEqual(cards['advice'], ['Share a plan before the meeting.', 'Ask Maya for feedback each month.'])

    def test_missing_or_empty_advice_gives_no_lines(self):
        for plan in (None, {}, {'action_items': []}):
            with self.subTest(plan=plan):
                cards = level_cards({'insights': {'skill_profile': self.skill, 'development_plan': plan}})
                self.assertEqual(cards['advice'], [])

    def test_the_matrix_shows_only_when_the_report_has_it(self):
        quadrant = {'quadrant_key': 'force_multiplier', 'name': 'Force Multiplier',
                    'description': 'High skill and high initiative'}
        insights = {'skill_profile': self.skill, 'agency_profile': self.agency}
        self.assertIsNone(level_cards({'insights': insights})['matrix'])
        self.assertEqual(level_cards({'insights': {**insights, 'dreyfus_quadrant': quadrant}})['matrix'],
                         {'name': 'Force Multiplier', 'description': 'High skill and high initiative'})

    def test_a_matrix_without_a_name_is_not_shown(self):
        for quadrant in (None, {}, {'quadrant_key': 'force_multiplier'}, {'name': ''}):
            with self.subTest(quadrant=quadrant):
                cards = level_cards({'insights': {'skill_profile': self.skill, 'dreyfus_quadrant': quadrant}})
                self.assertIsNone(cards['matrix'])

    def test_the_readers_data_stays_unchanged(self):
        display_data = {'insights': {'skill_profile': self.skill, 'agency_profile': self.agency}}
        original = copy.deepcopy(display_data)
        level_cards(display_data)
        self.assertEqual(display_data, original)
