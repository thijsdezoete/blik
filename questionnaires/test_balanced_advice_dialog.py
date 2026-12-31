from html.parser import HTMLParser

from django.test import TestCase, RequestFactory
from django.template.loader import render_to_string

from core.models import Organization
from questionnaires.models import Questionnaire, QuestionSection, Question
from questionnaires.editor import advice_rows, advice_threshold


class AdviceGroupParser(HTMLParser):
    """Extract advice groups by tracking nested div elements."""

    def __init__(self):
        super().__init__()
        self.groups = []
        self.current = None
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)

        if self.current is None:
            if tag == "div" and attrs.get("data-save-action") == "save_advice":
                self.current = {
                    "type": attrs.get("data-advice-type"),
                    "save_key": attrs.get("data-save-key"),
                    "keys": [],
                    "threshold": None,
                }
                self.depth = 1
            return

        if tag == "div":
            self.depth += 1

        if tag == "input":
            if attrs.get("name") == "key" and attrs.get("value"):
                self.current["keys"].append(attrs["value"])

            if attrs.get("name") == "threshold":
                self.current["threshold"] = attrs.get("value")

    def handle_endtag(self, tag):
        if self.current is None or tag != "div":
            return

        self.depth -= 1

        if self.depth == 0:
            self.groups.append(self.current)
            self.current = None






class BalancedAdviceDialogTests(TestCase):

    def setUp(self):
        self.organization = Organization.objects.create(
            name="Advice Dialog Test",
            email="advice-dialog-test@example.com",
        )

        self.questionnaire = Questionnaire.objects.create(
            organization=self.organization,
            name="Advice Dialog Test",
            source_language="en",
            advice_mode="standard",
        )

        self.section = QuestionSection.objects.create(
            questionnaire=self.questionnaire,
            title="Leadership",
            order=1,
        )

        self.question = Question.objects.create(
            section=self.section,
            question_text="{name} communicates clearly.",
            question_type="rating",
            config={"min": 1, "max": 5},
            labels={"1": "Never", "5": "Consistently"},
            order=1,
            action_items=[
                {
                    "key": "development_01",
                    "text": "Ask colleagues to summarise decisions.",
                    "threshold": 3.0,
                    "stages": [],
                },
                {
                    "key": "strength_01",
                    "type": "strength",
                    "text": "Help another manager communicate change.",
                    "threshold": 4.0,
                    "stages": [],
                },
            ],
        )

    def render_dialog(self):
        question = Question.objects.get(pk=self.question.pk)

        context = {
            "question": question,
            "rows": advice_rows(question),
            "threshold": advice_threshold(question),
            "strength_rows": advice_rows(question, "strength"),
            "strength_threshold": advice_threshold(
                question, "strength"
            ),
            "balanced_mode": (
                self.questionnaire.advice_mode == "balanced"
            ),
            "try_stage": 3,
            "try_score": 3.0,
            "try_has_advice": False,
            "try_texts": [],
        }

        html = render_to_string(
            "admin_dashboard/editor/_advice_dialog.html",
            context,
            request=RequestFactory().get("/"),
        )

        parser = AdviceGroupParser()
        parser.feed(html)

        return html, parser.groups

    def test_standard_shows_development_only(self):
        html, groups = self.render_dialog()

        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["type"], "development")
        self.assertEqual(
            groups[0]["keys"],
            ["development_01"],
        )
        self.assertNotIn(
            'data-advice-type="strength"',
            html,
        )

    def test_balanced_shows_both_groups(self):
        self.questionnaire.advice_mode = "balanced"
        self.questionnaire.save(update_fields=["advice_mode"])

        html, groups = self.render_dialog()

        self.assertEqual(len(groups), 2)
        self.assertEqual(
            [group["type"] for group in groups],
            ["development", "strength"],
        )
        self.assertEqual(
            [group["save_key"] for group in groups],
            [
                f"advice-{self.question.id}",
                f"strength-{self.question.id}",
            ],
        )

    def test_saved_advice_loads_into_correct_group(self):
        self.questionnaire.advice_mode = "balanced"
        self.questionnaire.save(update_fields=["advice_mode"])

        html, groups = self.render_dialog()

        self.assertEqual(
            groups[0]["keys"],
            ["development_01"],
        )
        self.assertEqual(
            groups[1]["keys"],
            ["strength_01"],
        )

        self.assertIn(
            "Ask colleagues to summarise decisions.",
            html,
        )
        self.assertIn(
            "Help another manager communicate change.",
            html,
        )

    def test_thresholds_are_independent(self):
        self.questionnaire.advice_mode = "balanced"
        self.questionnaire.save(update_fields=["advice_mode"])

        _, groups = self.render_dialog()

        self.assertEqual(
            float(groups[0]["threshold"]),
            3.0,
        )
        self.assertEqual(
            float(groups[1]["threshold"]),
            4.0,
        )

    def test_empty_strength_advice_uses_default_threshold(self):
        self.question.action_items = [
            self.question.action_items[0]
        ]
        self.question.save(update_fields=["action_items"])

        self.questionnaire.advice_mode = "balanced"
        self.questionnaire.save(update_fields=["advice_mode"])

        _, groups = self.render_dialog()

        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[1]["keys"], [])
        self.assertEqual(
            float(groups[1]["threshold"]),
            4.0,
        )
