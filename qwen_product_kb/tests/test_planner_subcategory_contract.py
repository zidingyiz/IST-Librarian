"""Contract tests proving subcategory belongs to the Query Planner output."""

from __future__ import annotations

import inspect
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from kb import CONDUCTIVITY_INDEX_DIR, load_index
from product_filter_v2 import filter_products
from product_filter_v2 import _matches
from query_schema_v2 import (
    FilterOperation,
    QueryState,
    QueryPlan,
    apply_plan,
    build_planning_prompt,
    normalize_plan,
    plan_query,
)


class _PlannerSettings:
    planner_model = "planner-contract-test"

    def __init__(self, payload: dict):
        self.payload = payload
        self.request = None

    def client(self):
        owner = self

        class Completions:
            def create(self, **kwargs):
                owner.request = kwargs
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(
                        content=json.dumps(owner.payload, ensure_ascii=False)
                    ))]
                )

        return SimpleNamespace(chat=SimpleNamespace(completions=Completions()))


class PlannerSubcategoryContractTests(unittest.TestCase):
    def test_keep_populates_subcategory_when_state_has_none(self):
        state = QueryState(category="temperature_sensor")
        plan = QueryPlan(
            category="temperature_sensor",
            subcategory="RTD: Temperature sensor components",
            subcategory_action="keep",
        )
        updated = apply_plan(state, plan)
        self.assertEqual(
            updated.structured_facets["subcategory"],
            "RTD: Temperature sensor components",
        )

    def test_generic_digital_signal_matches_legacy_protocol_suffix(self):
        product = {
            "facts": [
                {
                    "parameter": "Output signal",
                    "value": "Digital ZACWire",
                    "unit": None,
                }
            ]
        }
        operation = FilterOperation(
            field="output_signal_type", operator="=", value="Digital"
        )
        self.assertTrue(_matches(product, operation))

    @classmethod
    def setUpClass(cls):
        cls.manifest, _ = load_index(CONDUCTIVITY_INDEX_DIR)

    def _plan(self, category: str, subcategory, action: str = "replace"):
        settings = _PlannerSettings({
            "subcategory": subcategory,
            "subcategory_action": action,
            "operations": [],
            "filter_groups": [],
            "select_fields": [],
            "sort": [],
            "scenario": None,
        })
        plan = plan_query(
            "contract query", QueryState(category=category), settings,
            self.manifest, resolved_category=category,
        )
        return settings, plan

    def test_schema_and_prompt_explicitly_include_subcategory(self):
        self.assertIn("subcategory", QueryPlan.__dataclass_fields__)
        prompt = build_planning_prompt(["flow_sensor"])
        self.assertIn("subcategory_action", prompt)
        self.assertIn("同一 Query Plan", prompt)

    def test_raw_planner_subcategory_is_parsed_and_filtered(self):
        settings, plan = self._plan("flow_sensor", "flow module")
        self.assertEqual(plan.raw["subcategory"], "flow module")
        self.assertEqual(plan.subcategory, "Flow Sensor Modules")
        self.assertEqual(plan.subcategory_action, "replace")
        state = apply_plan(QueryState(category="flow_sensor"), plan)
        self.assertEqual(state.structured_facets["subcategory"], "Flow Sensor Modules")
        products = filter_products(self.manifest, state)
        self.assertTrue(products)
        self.assertTrue(all(p["subcategory"] == "Flow Sensor Modules" for p in products))
        user_message = settings.request["messages"][1]["content"]
        self.assertIn("合法 Subcategory 目录", user_message)

    def test_four_family_examples_use_planner_parser_contract(self):
        examples = [
            ("flow_sensor", "Flow Sensor Modules", "Flow Sensor Modules"),
            ("flow_sensor", "evaluation kit", "Flow Evaluation Kits"),
            ("temperature_sensor", "RTD", "RTD: Temperature sensor components"),
            ("temperature_sensor", "TSIC", "Calibrated Digital Temperature Sensors Components"),
            ("humidity_sensor", "humidity module", "Humidity Modules"),
            ("conductivity_sensor", "conductivity sensor", "Conductivity Sensors"),
        ]
        for family, raw, expected in examples:
            with self.subTest(family=family, raw=raw):
                _settings, plan = self._plan(family, raw)
                self.assertEqual(plan.raw["subcategory"], raw)
                self.assertEqual(plan.subcategory, expected)

    def test_illegal_cross_family_value_is_rejected_by_guard(self):
        _settings, plan = self._plan("conductivity_sensor", "Flow Sensor Modules")
        self.assertIsNone(plan.subcategory)
        self.assertEqual(plan.subcategory_action, "keep")

    def test_humidity_form_recovered_when_planner_omits_subcategory(self):
        examples = [
            ("我要找一个湿度传感器的模组", "Humidity Modules"),
            ("我要一个湿度检测模块", "Humidity Modules"),
            ("humidity sensor module", "Humidity Modules"),
            ("我要找湿度传感器的评估板", "Humidity Evaluation Kits"),
            ("湿度传感器的开发板", "Humidity Evaluation Kits"),
            ("湿度传感器的评估套件", "Humidity Evaluation Kits"),
            ("humidity sensor evaluation board", "Humidity Evaluation Kits"),
        ]
        for question, expected in examples:
            with self.subTest(question=question):
                settings = _PlannerSettings({"subcategory": None, "operations": []})
                plan = plan_query(
                    question, QueryState(category="humidity_sensor"), settings,
                    self.manifest, resolved_category="humidity_sensor",
                )
                self.assertEqual(plan.subcategory, expected)
                state = apply_plan(QueryState(category="humidity_sensor"), plan)
                products = filter_products(self.manifest, state)
                self.assertTrue(products)
                self.assertTrue(all(p["subcategory"] == expected for p in products))

    def test_pipeline_does_not_call_legacy_scope_resolver(self):
        import v2_pipeline

        source = inspect.getsource(v2_pipeline.run_v2_turn)
        self.assertNotIn("resolve_scope_with_model", source)
        self.assertIn("subcategory_decision_owner", source)

    def test_multiturn_keep_remove_and_replace_contract(self):
        module = normalize_plan(
            {"subcategory": "flow module", "subcategory_action": "replace"},
            {}, planner_category="flow_sensor",
        )
        state = apply_plan(QueryState(category="flow_sensor"), module)
        self.assertEqual(state.structured_facets["subcategory"], "Flow Sensor Modules")

        lower_range = normalize_plan(
            {
                "subcategory": None,
                "subcategory_action": "keep",
                "operations": [{
                    "action": "replace", "field": "flow_range",
                    "operator": "contains", "value": 5, "unit": "l/min",
                    "source_text": "5 l/min",
                }],
            },
            {"flow_range": {"label": "Flow Range"}},
            planner_category="flow_sensor",
        )
        state = apply_plan(state, lower_range)
        self.assertEqual(state.structured_facets["subcategory"], "Flow Sensor Modules")
        self.assertEqual(len(state.filters), 1)

        remove_range = normalize_plan(
            {
                "subcategory_action": "keep",
                "operations": [{"action": "remove", "field": "flow_range"}],
            },
            {"flow_range": {"label": "Flow Range"}},
            planner_category="flow_sensor",
        )
        state = apply_plan(state, remove_range)
        self.assertEqual(state.structured_facets["subcategory"], "Flow Sensor Modules")
        self.assertFalse(state.filters)

        kit = normalize_plan(
            {"subcategory": "kit", "subcategory_action": "replace"},
            {}, planner_category="flow_sensor",
        )
        state = apply_plan(state, kit)
        self.assertEqual(state.structured_facets["subcategory"], "Flow Evaluation Kits")


if __name__ == "__main__":
    unittest.main()
