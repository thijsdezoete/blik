from django.test import TestCase

from core.models import Organization
from questionnaires.models import Questionnaire
from questionnaires.editor import save_info, EditorError


class AdviceModeSettingsTests(TestCase):

    def setUp(self):
        self.organization = Organization.objects.create(
            name="Advice Mode Test Organization",
            email="advice-mode-test@example.com",
        )

        self.questionnaire = Questionnaire.objects.create(
            organization=self.organization,
            name="Advice Mode Test",
            source_language="en",
            is_default=False,
        )

    def settings_data(self, **overrides):
        data = {
            "name": "Advice Mode Test",
            "description": "Test questionnaire",
            "source_language": "en",
        }
        data.update(overrides)
        return data

    def test_new_questionnaire_defaults_to_standard(self):
        self.assertEqual(
            self.questionnaire.advice_mode,
            "standard",
        )

    def test_balanced_mode_saves(self):
        save_info(
            self.questionnaire,
            self.settings_data(advice_mode="balanced"),
        )

        self.questionnaire.refresh_from_db()

        self.assertEqual(
            self.questionnaire.advice_mode,
            "balanced",
        )

    def test_switch_back_to_standard(self):
        self.questionnaire.advice_mode = "balanced"
        self.questionnaire.save()

        save_info(
            self.questionnaire,
            self.settings_data(advice_mode="standard"),
        )

        self.questionnaire.refresh_from_db()

        self.assertEqual(
            self.questionnaire.advice_mode,
            "standard",
        )

    def test_missing_field_preserves_existing_mode(self):
        self.questionnaire.advice_mode = "balanced"
        self.questionnaire.save()

        save_info(
            self.questionnaire,
            self.settings_data(
                name="Updated Questionnaire Name",
            ),
        )

        self.questionnaire.refresh_from_db()

        self.assertEqual(
            self.questionnaire.advice_mode,
            "balanced",
        )

        self.assertEqual(
            self.questionnaire.name,
            "Updated Questionnaire Name",
        )

    def test_invalid_mode_is_rejected(self):
        with self.assertRaises(EditorError):
            save_info(
                self.questionnaire,
                self.settings_data(advice_mode="invalid"),
            )

        self.questionnaire.refresh_from_db()

        self.assertEqual(
            self.questionnaire.advice_mode,
            "standard",
        )
