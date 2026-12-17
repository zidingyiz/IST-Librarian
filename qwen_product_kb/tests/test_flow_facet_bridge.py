"""Only product form and Flow measured medium extend the Flow query plan."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from product_filter_v2 import filter_products
from query_schema_v2 import (
    FilterGroup, FilterOperation, QueryState, apply_plan, plan_query,
    remove_active_conditions,
)


class _Settings:
    classifier_model = "test"

    def __init__(self, payload: dict):
        self.payload = payload

    def client(self):
        payload = self.payload

        def create(**_kwargs):
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
                content=json.dumps(payload, ensure_ascii=False)
            ))])

        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


class FlowFacetBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[2] / "MVP_sensor_product_knowledge.json"
        cls.manifest = {
            "sources": [{"source_type": "product_json", "source_path": str(path)}],
            "families": [
                {"category": category}
                for category in ("flow_sensor", "humidity_sensor", "temperature_sensor")
            ],
        }

    def _plan(self, question: str, payload: dict | None = None):
        return self._plan_for("flow_sensor", question, payload)

    def _plan_for(self, category: str, question: str, payload: dict | None = None):
        return plan_query(
            question, QueryState(category=category),
            _Settings(payload or {"operations": []}), self.manifest,
            resolved_category=category,
        )

    def test_module_query_filters_catalog_even_when_planner_omits_form(self):
        state = apply_plan(QueryState(category="flow_sensor"), self._plan("我想要流量传感器模块"))
        products = filter_products(self.manifest, state)
        self.assertEqual(state.structured_facets["subcategory"], "Flow Sensor Modules")
        self.assertEqual(len(products), 10)
        self.assertTrue(all(item["subcategory"] == "Flow Sensor Modules" for item in products))

    def test_humidity_sensor_module_sets_visible_form_and_filters(self):
        category = "humidity_sensor"
        plan = self._plan_for(category, "我需要湿度传感器模组")
        state = apply_plan(QueryState(category=category), plan)
        products = filter_products(self.manifest, state)
        self.assertEqual(state.structured_facets["subcategory"], "Humidity Modules")
        self.assertEqual(len(products), 14)
        self.assertTrue(all(item["subcategory"] == "Humidity Modules" for item in products))

    def test_calibrated_temperature_sets_visible_form_and_filters(self):
        category = "temperature_sensor"
        plan = self._plan_for(category, "我要一个标定好了的温度传感器")
        state = apply_plan(QueryState(category=category), plan)
        products = filter_products(self.manifest, state)
        self.assertEqual(
            state.structured_facets["subcategory"],
            "Calibrated Digital Temperature Sensors Components",
        )
        self.assertEqual(len(products), 16)
        self.assertTrue(all(item["subcategory"] == state.structured_facets["subcategory"] for item in products))

    def test_planner_form_operation_is_moved_to_visible_facet(self):
        category = "humidity_sensor"
        plan = self._plan_for(category, "我需要湿度传感器模组", {
            "operations": [{
                "field": "subcategory", "operator": "=",
                "value": "Humidity Modules", "source_text": "湿度传感器模组",
            }],
        })
        state = apply_plan(QueryState(category=category), plan)
        self.assertEqual(state.structured_facets["subcategory"], "Humidity Modules")
        self.assertFalse(state.filters)

    def test_planner_form_group_is_moved_to_visible_facet(self):
        category = "temperature_sensor"
        plan = self._plan_for(category, "我要标定好了的温度传感器", {
            "filter_groups": [{
                "conditions": [{
                    "field": "subcategory", "operator": "=",
                    "value": "Calibrated Digital Temperature Sensors Components",
                }],
            }],
        })
        state = apply_plan(QueryState(category=category), plan)
        self.assertEqual(
            state.structured_facets["subcategory"],
            "Calibrated Digital Temperature Sensors Components",
        )
        self.assertFalse(state.filter_groups)

    def test_explicit_humidity_form_overrides_wrong_planner_form(self):
        category = "humidity_sensor"
        plan = self._plan_for(category, "我需要湿度传感器模组", {
            "subcategory": "Humidity Evaluation Kits",
            "subcategory_action": "replace",
        })
        state = apply_plan(QueryState(category=category), plan)
        self.assertEqual(state.structured_facets["subcategory"], "Humidity Modules")
        self.assertEqual(len(filter_products(self.manifest, state)), 14)

    def test_medium_query_filters_and_keeps_ordinary_flow_filter(self):
        state = apply_plan(QueryState(category="flow_sensor"), self._plan("测量液体的流量传感器"))
        self.assertEqual(state.structured_facets["measurement_medium"], "liquid")
        self.assertEqual(len(filter_products(self.manifest, state)), 6)
        state = apply_plan(state, self._plan("加上 FS7 型号", {
            "operations": [{"field": "model_name", "operator": "=", "value": "FS7"}]
        }))
        self.assertEqual(state.structured_facets["measurement_medium"], "liquid")
        self.assertEqual(state.filters[0].field, "model_name")

    def test_corrosion_is_not_measured_medium(self):
        state = apply_plan(QueryState(category="flow_sensor"), self._plan("需要耐液体腐蚀的流量传感器"))
        self.assertNotIn("measurement_medium", state.structured_facets)

    def test_medium_can_be_replaced_and_removed(self):
        state = apply_plan(QueryState(category="flow_sensor"), self._plan("测量液体的流量传感器"))
        replacement = self._plan("改成测量气体", {"operations": [{
            "field": "measurement_medium", "operator": "=", "value": "gas",
            "source_text": "改成测量气体", "action": "replace",
        }]})
        state = apply_plan(state, replacement)
        self.assertEqual(state.structured_facets["measurement_medium"], "gas")
        removal = self._plan("取消介质条件", {"operations": [{
            "field": "measurement_medium", "action": "remove", "source_text": "取消介质条件",
        }]})
        self.assertNotIn("measurement_medium", apply_plan(state, removal).structured_facets)

    def test_form_and_medium_can_be_removed_without_planner_operations(self):
        state = apply_plan(QueryState(category="flow_sensor"), self._plan("测量液体的流量传感器模块"))
        self.assertEqual(state.structured_facets, {
            "subcategory": "Flow Sensor Modules", "measurement_medium": "liquid",
        })
        state = apply_plan(state, self._plan("取消模块条件，取消介质条件"))
        self.assertEqual(state.structured_facets, {})

    def test_relax_selected_conditions_preserves_unselected_state(self):
        state = QueryState(
            category="flow_sensor",
            structured_facets={"subcategory": "Flow Sensor Modules", "measurement_medium": "gas"},
            filters=[FilterOperation("model_name", "=", "MK33"), FilterOperation("flow_range", ">=", 2)],
            filter_groups=[FilterGroup("alternatives", [FilterOperation("order_code", "=", "123")])],
        )
        relaxed = remove_active_conditions(
            state, filter_indices={0}, facet_names={"measurement_medium"},
        )
        self.assertEqual(relaxed.structured_facets, {"subcategory": "Flow Sensor Modules"})
        self.assertEqual([item.field for item in relaxed.filters], ["flow_range"])
        self.assertEqual(len(relaxed.filter_groups), 1)
        self.assertEqual(len(state.filters), 2)
        self.assertIn("measurement_medium", state.structured_facets)


if __name__ == "__main__":
    unittest.main()
