"""Planner-direct contract for the Flow-only measurement medium facet."""

from __future__ import annotations

import unittest

from query_schema_v2 import (
    FilterOperation,
    QueryPlan,
    QueryState,
    apply_plan,
    build_field_registry,
    enforce_explicit_flow_measurement_medium,
    normalize_plan,
    reject_protected_scope_writes,
)


MEDIUM_REGISTRY = {
    "measurement_medium": {
        "label": "Measurement medium",
        "units": [],
        "examples": ["gas", "liquid"],
        "enum_values": ["gas", "liquid"],
    }
}


def _medium_plan(value="liquid", *, action="replace", source_text="测量液体"):
    return normalize_plan(
        {
            "operations": [{
                "action": action,
                "field": "measurement_medium",
                "operator": "=",
                "value": value,
                "source_text": source_text,
            }]
        },
        MEDIUM_REGISTRY,
        planner_category="flow_sensor",
    )


class PlannerMeasurementMediumContractTests(unittest.TestCase):
    def test_flow_registry_exposes_canonical_medium_and_hides_typical_media(self):
        registry = build_field_registry({}, "flow_sensor")
        self.assertIn("measurement_medium", registry)
        self.assertEqual(registry["measurement_medium"]["enum_values"], ["gas", "liquid"])
        self.assertIn("what medium the Flow Sensor measures", registry["measurement_medium"]["description"])
        self.assertNotIn("typical_media", registry)
        self.assertNotIn("measurement_medium", build_field_registry({}, "conductivity_sensor"))

    def test_flow_liquid_and_gas_compile_to_structured_facet(self):
        for value, evidence in (("liquid", "测量液体"), ("gas", "测气体")):
            with self.subTest(value=value):
                plan = _medium_plan(value, source_text=evidence)
                state = apply_plan(QueryState(category="flow_sensor"), plan)
                self.assertEqual(state.structured_facets["measurement_medium"], value)
                self.assertFalse(state.filters)

    def test_air_keeps_existing_contract_and_normalizes_to_gas(self):
        plan = _medium_plan("air", source_text="测空气")
        self.assertEqual(plan.operations[0].value, "gas")

    def test_explicit_medium_survives_when_planner_omits_operation(self):
        plan = enforce_explicit_flow_measurement_medium(
            "我想要一个流量传感器模组，测量气体",
            QueryPlan(category="flow_sensor", operations=[]),
        )
        self.assertEqual(1, len(plan.operations))
        self.assertEqual("measurement_medium", plan.operations[0].field)
        self.assertEqual("gas", plan.operations[0].value)
        self.assertEqual("gas", plan.raw["measurement_medium_deterministic_evidence"])

    def test_medium_fallback_is_flow_only_and_rejects_ambiguous_media(self):
        non_flow = enforce_explicit_flow_measurement_medium(
            "测量气体",
            QueryPlan(category="temperature_sensor"),
        )
        ambiguous = enforce_explicit_flow_measurement_medium(
            "气体和液体都需要测量",
            QueryPlan(category="flow_sensor"),
        )
        self.assertFalse(non_flow.operations)
        self.assertFalse(ambiguous.operations)

    def test_non_flow_and_invalid_values_fail_closed(self):
        raw = {
            "operations": [{
                "field": "measurement_medium", "operator": "=",
                "value": "liquid", "source_text": "测液体",
            }]
        }
        non_flow = normalize_plan(raw, MEDIUM_REGISTRY, planner_category="conductivity_sensor")
        self.assertFalse(non_flow.operations)
        self.assertFalse(_medium_plan("abc").operations)
        self.assertFalse(_medium_plan("unknown").operations)

    def test_field_alias_normalizes_but_is_not_persisted_as_alias(self):
        plan = normalize_plan(
            {"operations": [{
                "field": "measured_medium", "operator": "=",
                "value": "Liquid", "source_text": "measurement medium liquid",
            }]},
            MEDIUM_REGISTRY,
            planner_category="flow_sensor",
        )
        self.assertEqual(plan.operations[0].field, "measurement_medium")

    def test_corrosion_phrase_alone_is_not_medium_evidence(self):
        self.assertFalse(_medium_plan(source_text="耐液体腐蚀").operations)
        plan = normalize_plan(
            {
                "operations": [
                    {"field": "measurement_medium", "operator": "=", "value": "liquid", "source_text": "测量液体"},
                    {"field": "chemical_resistance", "operator": "=", "value": "liquid corrosion", "source_text": "耐液体腐蚀"},
                ],
                "scenario": "耐液体腐蚀",
            },
            {**MEDIUM_REGISTRY, "chemical_resistance": {"label": "Chemical resistance"}},
            planner_category="flow_sensor",
        )
        self.assertEqual({item.field for item in plan.operations}, {"measurement_medium", "chemical_resistance"})
        self.assertEqual(plan.scenario, "耐液体腐蚀")

    def test_multiturn_inherit_replace_and_remove_only_medium(self):
        state = QueryState(
            category="flow_sensor",
            filters=[FilterOperation("length", "<=", 5, "mm")],
        )
        state = apply_plan(state, _medium_plan())
        inherited = apply_plan(state, QueryPlan(category="flow_sensor"))
        self.assertEqual(inherited.structured_facets["measurement_medium"], "liquid")
        replaced = apply_plan(inherited, _medium_plan("gas", source_text="改成测气体的"))
        self.assertEqual(replaced.structured_facets["measurement_medium"], "gas")
        removed = apply_plan(replaced, _medium_plan(None, action="remove", source_text="取消气体条件"))
        self.assertNotIn("measurement_medium", removed.structured_facets)
        self.assertEqual([item.field for item in removed.filters], ["length"])

    def test_duplicate_typical_media_is_removed_when_medium_exists(self):
        plan = QueryPlan(
            operations=[
                FilterOperation("measurement_medium", "=", "liquid", source_text="测量液体"),
                FilterOperation("typical_media", "contains", "Liquid", source_text="测量液体"),
            ],
            raw={},
        )
        reject_protected_scope_writes(plan, "flow_sensor")
        self.assertEqual([item.field for item in plan.operations], ["measurement_medium"])
        self.assertIn("rejected_duplicate_medium_constraints", plan.raw)


if __name__ == "__main__":
    unittest.main()
