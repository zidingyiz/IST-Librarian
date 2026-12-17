"""Smoke checks for the copied Flow query engine against main's product catalog."""

from __future__ import annotations

import sys
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kb import CONDUCTIVITY_INDEX_DIR, load_index
from product_catalog import available_categories
from product_filter_v2 import filter_products
from query_schema_v2 import FilterOperation, QueryState
from v2_pipeline import run_v2_turn


class _FlowSettings:
    classifier_model = "test"
    chat_model = "test"
    top_k = 3

    def __init__(self, category: str, operations: list[dict]):
        self.category = category
        self.operations = operations

    def client(self):
        def create(**kwargs):
            system = kwargs["messages"][0]["content"]
            if "sensor_type" in system:
                payload = {"sensor_type": None, "confidence": 0}
            elif "只判断本轮产品需求所属类别" in system:
                payload = {"category": self.category}
            else:
                payload = {"operations": self.operations}
            content = json.dumps(payload, ensure_ascii=False)
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])
        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


class FlowCopySmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest, _ = load_index(CONDUCTIVITY_INDEX_DIR)

    def test_fs7_model_filter_returns_candidates(self):
        state = QueryState(
            category="flow_sensor",
            filters=[FilterOperation(field="model_name", operator="=", value="FS7")],
        )
        products = filter_products(self.manifest, state)
        self.assertTrue(products)
        self.assertTrue(all(item["model_name"] == "FS7" for item in products))

    def test_force_family_returns_candidates(self):
        self.assertIn("force_sensor", available_categories(self.manifest))
        self.assertTrue(filter_products(self.manifest, QueryState(category="force_sensor")))

    def test_fs7_question_reaches_flow_candidates(self):
        settings = _FlowSettings("flow_sensor", [{"field": "model_name", "operator": "=", "value": "FS7"}])
        with (
            patch("v2_pipeline.retrieve_balanced_context", return_value=([], [])),
            patch("v2_pipeline.answer_v2", side_effect=lambda _q, _s, products, *_a, **_kw: str(len(products))),
        ):
            answer, state, _, _ = run_v2_turn("我想要找fs7", QueryState(), self.manifest, None, settings)
        self.assertEqual("flow_sensor", state.category)
        self.assertGreater(int(answer), 0)

    def test_pressure_question_reaches_force_candidates(self):
        settings = _FlowSettings("force_sensor", [])
        with (
            patch("v2_pipeline.retrieve_balanced_context", return_value=([], [])),
            patch("v2_pipeline.answer_v2", side_effect=lambda _q, _s, products, *_a, **_kw: str(len(products))),
        ):
            answer, state, _, _ = run_v2_turn("查询压力传感器", QueryState(), self.manifest, None, settings)
        self.assertEqual("force_sensor", state.category)
        self.assertGreater(int(answer), 0)


if __name__ == "__main__":
    unittest.main()
