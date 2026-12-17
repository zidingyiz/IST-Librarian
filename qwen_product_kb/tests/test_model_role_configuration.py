from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from kb import Settings


class ModelRoleConfigurationTests(unittest.TestCase):
    def test_planner_does_not_fallback_to_classifier(self):
        with patch("kb.load_dotenv"), patch.dict(
            os.environ,
            {
                "QWEN_CLASSIFIER_MODEL": "cheap-classifier",
                "QWEN_SCOPE_MODEL": "scope-model",
                "QWEN_ANSWER_MODEL": "answer-model",
            },
            clear=False,
        ):
            os.environ.pop("QWEN_PLANNER_MODEL", None)
            settings = Settings.from_env()

        self.assertEqual("cheap-classifier", settings.classifier_model)
        self.assertEqual("scope-model", settings.scope_model)
        self.assertEqual("qwen3.7-flash", settings.planner_model)
        self.assertEqual("answer-model", settings.answer_model)

    def test_all_role_specific_overrides_are_independent(self):
        with patch("kb.load_dotenv"), patch.dict(
            os.environ,
            {
                "QWEN_CLASSIFIER_MODEL": "classifier-only",
                "QWEN_SCOPE_MODEL": "scope-only",
                "QWEN_PLANNER_MODEL": "planner-only",
                "QWEN_ANSWER_MODEL": "answer-only",
            },
            clear=False,
        ):
            settings = Settings.from_env()

        self.assertEqual(
            {
                "scope_model": "scope-only",
                "classifier_model": "classifier-only",
                "planner_model": "planner-only",
                "answer_model": "answer-only",
            },
            settings.model_runtime_trace(),
        )


if __name__ == "__main__":
    unittest.main()
