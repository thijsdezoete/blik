from django.test import SimpleTestCase
from django.template import Context, Template
from django.template.loader import render_to_string

from reports.levels import level_cards


class BalancedAdviceDisplayTests(SimpleTestCase):

    def plan(self, development=None, strengths=None):
        return {
            "action_items": [
                {
                    "question_id": i,
                    "key": f"dev{i}",
                    "text": text,
                }
                for i, text in enumerate(development or [], 1)
            ],
            "strength_items": [
                {
                    "question_id": i + 100,
                    "key": f"strength{i}",
                    "text": text,
                }
                for i, text in enumerate(strengths or [], 1)
            ],
        }

    def display(self, development=None, strengths=None):
        return {
            "insights": {
                "skill_profile": {
                    "skill_level": 3.0,
                    "stage": 3,
                },
                "development_plan": self.plan(
                    development, strengths
                ),
            }
        }

    def render_advice(self, development=None, strengths=None):
        data = self.display(development, strengths)
        levels = level_cards(data)

        html = render_to_string(
            "admin_dashboard/partials/reviewee_levels.html",
            {"levels": levels},
        )

        return levels, html

    def test_standard_development_only(self):
        development = [
            f"Development action {i}" for i in range(1, 6)
        ]

        levels, html = self.render_advice(development)

        self.assertEqual(levels["advice"], development)
        self.assertEqual(levels["strength_advice"], [])

        for text in development:
            self.assertIn(text, html)

        self.assertNotIn(
            "Build on your strengths", html
        )

    def test_balanced_displays_both_sections(self):
        development = [
            "Improve delegation",
            "Practise listening",
            "Clarify priorities",
        ]

        strengths = [
            "Share coaching expertise",
            "Mentor another manager",
        ]

        levels, html = self.render_advice(
            development, strengths
        )

        self.assertEqual(levels["advice"], development)
        self.assertEqual(
            levels["strength_advice"], strengths
        )

        self.assertIn(
            "Development opportunities", html
        )
        self.assertIn(
            "Build on your strengths", html
        )

        for text in development + strengths:
            self.assertIn(text, html)

    def test_strengths_without_development(self):
        levels, html = self.render_advice(
            [],
            ["Help another manager develop"]
        )

        self.assertEqual(levels["advice"], [])
        self.assertEqual(len(levels["strength_advice"]), 1)

        self.assertIn(
            "Help another manager develop", html
        )

    def test_no_advice_does_not_show_section(self):
        levels, html = self.render_advice([], [])

        self.assertEqual(levels["advice"], [])
        self.assertEqual(levels["strength_advice"], [])

        self.assertNotIn(
            'id="questionnaire-advice-title"',
            html,
        )

    def test_quick_wins_data_unchanged(self):
        data = self.display(
            ["Development action"],
            ["Strength action"],
        )

        data["insights"]["development_plan"]["quick_wins"] = [
            "Existing Dreyfus quick win"
        ]

        before = list(
            data["insights"]["development_plan"]["quick_wins"]
        )

        level_cards(data)

        self.assertEqual(
            data["insights"]["development_plan"]["quick_wins"],
            before,
        )
