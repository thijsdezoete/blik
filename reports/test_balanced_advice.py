from types import SimpleNamespace

from django.test import SimpleTestCase

from .dreyfus_service import (
    _balanced_advice_selection,
    _select_advice_by_score,
)


def question(qid, section, items):
    return SimpleNamespace(
        id=qid,
        section_id=section,
        action_items=items,
    )


def advice(key, kind="development", threshold=None, stages=None):
    item = {
        "key": key,
        "text": f"Advice {key}",
        "type": kind,
        "stages": stages or [],
    }

    if threshold is not None:
        item["threshold"] = threshold

    return item


class BalancedAdviceTests(SimpleTestCase):

    def test_standard_selects_five_lowest(self):
        questions = [
            question(i, i, [advice(str(i))])
            for i in range(1, 9)
        ]
        scores = {
            str(i): 2.9 - i * 0.2
            for i in range(1, 9)
        }

        result = _balanced_advice_selection(
            questions, scores, 3, "standard"
        )

        self.assertEqual(len(result["development"]), 5)
        self.assertEqual(result["strengths"], [])
        self.assertEqual(
            [a["question_id"] for a in result["development"]],
            [8, 7, 6, 5, 4],
        )

    def test_balanced_selects_three_development_two_strengths(self):
        questions = [
            question(1, 1, [advice("d1")]),
            question(2, 2, [advice("d2")]),
            question(3, 3, [advice("d3")]),
            question(4, 4, [advice("s4", "strength")]),
            question(5, 5, [advice("s5", "strength")]),
        ]

        scores = {
            "1": 1.5,
            "2": 2.0,
            "3": 2.5,
            "4": 4.2,
            "5": 4.8,
        }

        result = _balanced_advice_selection(
            questions, scores, 3, "balanced"
        )

        self.assertEqual(
            [a["question_id"] for a in result["development"]],
            [1, 2, 3],
        )
        self.assertEqual(
            [a["question_id"] for a in result["strengths"]],
            [5, 4],
        )

    def test_threshold_boundaries(self):
        questions = [
            question(1, 1, [advice("d")]),
            question(2, 2, [advice("s", "strength")]),
        ]

        result = _balanced_advice_selection(
            questions,
            {"1": 3.0, "2": 3.9},
            3,
            "balanced",
        )

        self.assertEqual(result["development"], [])
        self.assertEqual(result["strengths"], [])

    def test_stage_restrictions(self):
        questions = [
            question(1, 1, [advice("d", stages=[1])]),
            question(2, 2, [advice("s", "strength", stages=[5])]),
        ]

        result = _balanced_advice_selection(
            questions,
            {"1": 2.0, "2": 4.5},
            3,
            "balanced",
        )

        self.assertEqual(result["development"], [])
        self.assertEqual(result["strengths"], [])

    def test_diversifies_sections(self):
        candidates = [
            (1.0, 10, {"question_id": 1}),
            (1.1, 10, {"question_id": 2}),
            (1.2, 10, {"question_id": 3}),
            (1.3, 20, {"question_id": 4}),
            (1.4, 30, {"question_id": 5}),
        ]

        result = _select_advice_by_score(
            candidates, 3, diversify=True
        )

        self.assertEqual(
            [a["question_id"] for a in result],
            [1, 4, 5],
        )

    def test_no_qualifying_advice(self):
        questions = [
            question(1, 1, [advice("d")]),
            question(2, 2, [advice("s", "strength")]),
        ]

        result = _balanced_advice_selection(
            questions,
            {"1": 3.5, "2": 3.5},
            3,
            "balanced",
        )

        self.assertEqual(result["development"], [])
        self.assertEqual(result["strengths"], [])

    def test_standard_ignores_strength_items(self):
        questions = [
            question(1, 1, [advice("s", "strength")]),
        ]

        result = _balanced_advice_selection(
            questions,
            {"1": 4.8},
            3,
            "standard",
        )

        self.assertEqual(result["development"], [])
        self.assertEqual(result["strengths"], [])


