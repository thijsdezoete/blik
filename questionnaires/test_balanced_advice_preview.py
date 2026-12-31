from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from django.template.loader import render_to_string

from blik.admin_views import _advice_try_context


class BalancedAdvicePreviewTests(SimpleTestCase):

    def question(self, mode="balanced", strength_stages=None):
        questionnaire = SimpleNamespace(advice_mode=mode)
        section = SimpleNamespace(questionnaire=questionnaire)

        return SimpleNamespace(
            section=section,
            action_items=[
                {
                    "key": "development_01",
                    "text": "Practise asking open questions.",
                    "threshold": 3.0,
                    "stages": [],
                },
                {
                    "key": "strength_01",
                    "type": "strength",
                    "text": "Share your coaching approach.",
                    "threshold": 4.0,
                    "stages": (
                        strength_stages
                        if strength_stages is not None
                        else []
                    ),
                },
            ],
        )

    def preview(self, mode, score, stage=3, strength_stages=None):
        question = self.question(mode, strength_stages)

        development = (
            ["Practise asking open questions."]
            if score < 3.0 else []
        )

        base_context = {
            "try_score": score,
            "try_stage": stage,
            "try_stage_name": "Competent",
            "try_has_advice": True,
            "try_texts": development,
        }

        with patch(
            "blik.admin_views._original_advice_try_context",
            return_value=base_context,
        ):
            context = _advice_try_context(question)

        html = render_to_string(
            "admin_dashboard/editor/_advice_try.html",
            context,
        )

        return context, html

    def test_standard_mode_development_only(self):
        context, html = self.preview("standard", 2.5)

        self.assertEqual(
            context["try_texts"],
            ["Practise asking open questions."],
        )
        self.assertEqual(context["try_strength_texts"], [])
        self.assertFalse(context["try_has_strength_advice"])
        self.assertIn("Practise asking open questions.", html)
        self.assertNotIn("Share your coaching approach.", html)

    def test_balanced_low_score(self):
        context, html = self.preview("balanced", 2.5)

        self.assertEqual(
            context["try_texts"],
            ["Practise asking open questions."],
        )
        self.assertEqual(context["try_strength_texts"], [])
        self.assertIn("Practise asking open questions.", html)
        self.assertNotIn("Share your coaching approach.", html)

    def test_balanced_middle_score(self):
        context, html = self.preview("balanced", 3.5)

        self.assertEqual(context["try_texts"], [])
        self.assertEqual(context["try_strength_texts"], [])
        self.assertNotIn("Share your coaching approach.", html)
        self.assertNotIn("Practise asking open questions.", html)

    def test_balanced_high_score(self):
        context, html = self.preview("balanced", 4.5)

        self.assertEqual(context["try_texts"], [])
        self.assertEqual(
            context["try_strength_texts"],
            ["Share your coaching approach."],
        )
        self.assertIn("Share your coaching approach.", html)
        self.assertIn("Build on your strengths", html)

    def test_strength_threshold_boundary(self):
        below, _ = self.preview("balanced", 3.9)
        at_threshold, _ = self.preview("balanced", 4.0)

        self.assertEqual(below["try_strength_texts"], [])
        self.assertEqual(
            at_threshold["try_strength_texts"],
            ["Share your coaching approach."],
        )

    def test_dreyfus_stage_restriction(self):
        excluded, html = self.preview(
            "balanced",
            4.5,
            stage=3,
            strength_stages=[5],
        )

        included, _ = self.preview(
            "balanced",
            4.5,
            stage=5,
            strength_stages=[5],
        )

        self.assertEqual(excluded["try_strength_texts"], [])
        self.assertNotIn("Share your coaching approach.", html)

        self.assertEqual(
            included["try_strength_texts"],
            ["Share your coaching approach."],
        )
