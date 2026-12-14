from copy import deepcopy

from django.test import TestCase

from core.models import Organization
from questionnaires.models import Questionnaire
from reports.levels import level_cards


class HistoricalBalancedAdviceTests(TestCase):

    def setUp(self):
        self.organization = Organization.objects.create(
            name="Historical Advice Test",
            email="historical-advice@example.com",
        )

        self.questionnaire = Questionnaire.objects.create(
            organization=self.organization,
            name="Historical Advice Questionnaire",
            source_language="en",
            advice_mode="standard",
        )

    def historical_report(self):
        return {
            "insights": {
                "skill_profile": {
                    "skill_level": 3.0,
                    "stage": 3,
                },
                "development_plan": {
                    "action_items": [
                        {
                            "question_id": i,
                            "key": f"dev{i}",
                            "text": f"Original development advice {i}",
                        }
                        for i in range(1, 6)
                    ],
                    "quick_wins": [
                        "Existing Dreyfus recommendation"
                    ],
                },
            },
        }

    def test_mode_change_preserves_historical_advice(self):
        report = self.historical_report()
        original = deepcopy(report)

        before = level_cards(report)

        self.questionnaire.advice_mode = "balanced"
        self.questionnaire.save(
            update_fields=["advice_mode"]
        )
        self.questionnaire.refresh_from_db()

        self.assertEqual(
            self.questionnaire.advice_mode,
            "balanced",
        )

        after = level_cards(report)

        self.assertEqual(report, original)
        self.assertEqual(before["advice"], after["advice"])
        self.assertEqual(len(after["advice"]), 5)
        self.assertEqual(after["strength_advice"], [])

    def test_balanced_snapshot_remains_unchanged(self):
        self.questionnaire.advice_mode = "balanced"
        self.questionnaire.save(
            update_fields=["advice_mode"]
        )

        report = self.historical_report()

        report["insights"]["development_plan"] = {
            "action_items": [
                {
                    "question_id": 1,
                    "key": "dev1",
                    "text": "Improve delegation",
                },
                {
                    "question_id": 2,
                    "key": "dev2",
                    "text": "Practise listening",
                },
                {
                    "question_id": 3,
                    "key": "dev3",
                    "text": "Clarify priorities",
                },
            ],
            "strength_items": [
                {
                    "question_id": 4,
                    "key": "strength1",
                    "text": "Mentor another manager",
                },
                {
                    "question_id": 5,
                    "key": "strength2",
                    "text": "Share coaching expertise",
                },
            ],
        }

        original = deepcopy(report)

        before = level_cards(report)

        self.questionnaire.advice_mode = "standard"
        self.questionnaire.save(
            update_fields=["advice_mode"]
        )

        after = level_cards(report)

        self.assertEqual(report, original)
        self.assertEqual(before, after)
        self.assertEqual(len(after["advice"]), 3)
        self.assertEqual(len(after["strength_advice"]), 2)

    def test_quick_wins_remain_unchanged(self):
        report = self.historical_report()

        original_quick_wins = deepcopy(
            report["insights"]["development_plan"]["quick_wins"]
        )

        self.questionnaire.advice_mode = "balanced"
        self.questionnaire.save(
            update_fields=["advice_mode"]
        )

        level_cards(report)

        self.assertEqual(
            report["insights"]["development_plan"]["quick_wins"],
            original_quick_wins,
        )
