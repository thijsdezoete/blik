from django.test import TestCase

from core.models import Organization
from questionnaires.editor import EditorError, save_advice
from questionnaires.models import Questionnaire, QuestionSection, Question


class IndependentAdviceTests(TestCase):

    def setUp(self):
        self.organization = Organization.objects.create(
            name="Independent Advice Test",
            email="independent-advice@example.com",
        )

        self.questionnaire = Questionnaire.objects.create(
            organization=self.organization,
            name="Independent Advice Questionnaire",
            source_language="en",
            advice_mode="balanced",
        )

        self.section = QuestionSection.objects.create(
            questionnaire=self.questionnaire,
            title="Leadership",
            order=1,
        )

        self.question = Question.objects.create(
            section=self.section,
            question_text="Demonstrates effective leadership",
            question_type="rating",
            config={"min": 1, "max": 5},
            labels={"1": "Never", "5": "Always"},
            order=1,
        )

        self.development = {
            "key": "dev001",
            "text": "Practise asking open questions.",
            "threshold": 3.0,
            "stages": [],
        }

        self.strength = {
            "key": "str001",
            "type": "strength",
            "text": "Share your questioning approach with another manager.",
            "threshold": 4.0,
            "stages": [],
        }

    def store(self, items):
        self.question.action_items = items
        self.question.save(update_fields=["action_items"])

    def saved(self):
        self.question.refresh_from_db()
        return self.question.action_items

    def save(self, advice_type, text, key="", threshold=None):
        if threshold is None:
            threshold = 4.0 if advice_type == "strength" else 3.0

        return save_advice(
            self.question,
            {
                "advice_type": advice_type,
                "threshold": str(threshold),
                "advice[0][text]": text,
                "advice[0][key]": key,
                "advice[0][stage]": "",
            },
        )

    def test_development_save_preserves_strength(self):
        self.store([self.development, self.strength])

        self.save(
            "development",
            "Ask more open questions.",
            "dev001",
        )

        items = self.saved()

        self.assertEqual(len(items), 2)
        self.assertEqual(items[0], self.strength)
        self.assertEqual(items[1]["key"], "dev001")
        self.assertEqual(
            items[1]["text"],
            "Ask more open questions.",
        )

    def test_strength_save_preserves_development(self):
        self.store([self.development, self.strength])

        self.save(
            "strength",
            "Mentor another manager.",
            "str001",
        )

        items = self.saved()

        self.assertEqual(len(items), 2)
        self.assertEqual(items[0], self.development)
        self.assertEqual(items[1]["key"], "str001")
        self.assertEqual(items[1]["type"], "strength")
        self.assertEqual(
            items[1]["text"],
            "Mentor another manager.",
        )

    def test_existing_translation_keys_remain_stable(self):
        self.store([self.development, self.strength])

        self.save(
            "development",
            "Try a different coaching question.",
            "dev001",
        )

        items = self.saved()

        keys = {item["key"] for item in items}

        self.assertEqual(
            keys,
            {"dev001", "str001"},
        )

    def test_standard_mode_rejects_strength_advice(self):
        self.questionnaire.advice_mode = "standard"
        self.questionnaire.save(update_fields=["advice_mode"])

        self.store([self.development])

        with self.assertRaises(EditorError):
            self.save(
                "strength",
                "Share your strengths.",
            )

        self.assertEqual(
            self.saved(),
            [self.development],
        )

    def test_deleting_one_type_preserves_the_other(self):
        self.store([self.development, self.strength])

        save_advice(
            self.question,
            {
                "advice_type": "development",
                "threshold": "3.0",
            },
        )

        self.assertEqual(
            self.saved(),
            [self.strength],
        )

    def test_invalid_advice_type_is_rejected(self):
        self.store([self.development, self.strength])

        with self.assertRaises(EditorError):
            self.save(
                "unsupported",
                "Some advice.",
            )

        self.assertEqual(
            self.saved(),
            [self.development, self.strength],
        )
