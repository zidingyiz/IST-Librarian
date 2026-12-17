from __future__ import annotations

import unittest

from catalog_scope import (
    SCOPE_CLARIFICATION_REQUIRED,
    SCOPE_RESOLVED,
    ScopeSelection,
    ScopeValidationError,
    apply_scope_to_query_state,
    apply_user_scope_selections,
    build_scope_state,
    validate_scope_state,
)
from facet_filtering import candidate_matches_structured_facets
from query_schema_v2 import (
    FilterGroup,
    FilterOperation,
    QueryPlan,
    QueryState,
    apply_plan,
    normalize_plan,
    reject_protected_scope_writes,
)


class CatalogScopeTests(unittest.TestCase):
    def test_flow_explicit_scope_resolves_and_preserves_original(self):
        query = "需要 liquid Flow Sensor Components，温度 125°C"
        scope = build_scope_state(query, "flow_sensor")
        self.assertEqual(scope.status, SCOPE_RESOLVED)
        self.assertEqual(scope.original_query, query)
        self.assertEqual(scope.facets["medium"].values, ["liquid"])
        self.assertTrue(all(query[s.start:s.end] == s.text for s in scope.consumed_spans))

    def test_flow_missing_medium_stops_before_planner(self):
        scope = build_scope_state("需要 Flow Sensor Components", "flow_sensor")
        self.assertEqual(scope.status, SCOPE_CLARIFICATION_REQUIRED)
        self.assertIn("medium", scope.unresolved_fields)

    def test_temperature_missing_subcategory_clarifies(self):
        scope = build_scope_state("需要精度高的温度传感器", "temperature_sensor")
        self.assertEqual(scope.status, SCOPE_CLARIFICATION_REQUIRED)
        self.assertEqual(scope.unresolved_fields, ["subcategory"])

    def test_user_all_is_audited_and_model_all_is_invalid(self):
        scope = build_scope_state("需要温度传感器", "temperature_sensor")
        apply_user_scope_selections(scope, {"subcategory": {"mode": "all", "values": []}})
        self.assertEqual(scope.status, SCOPE_RESOLVED)
        self.assertEqual(scope.subcategory.source, "user_selection")
        invalid = build_scope_state("需要温度传感器", "temperature_sensor")
        invalid.subcategory = ScopeSelection("all", [], "scope_model", True)
        invalid.status = SCOPE_RESOLVED
        invalid.unresolved_fields = []
        with self.assertRaises(ScopeValidationError):
            validate_scope_state(invalid)

    def test_non_flow_medium_is_invalid(self):
        scope = build_scope_state("RTD 温度传感器", "temperature_sensor")
        scope.facets["medium"] = ScopeSelection("selected", ["gas"], "scope_model", True)
        with self.assertRaises(ScopeValidationError):
            validate_scope_state(scope)

    def test_multiselect_compiles_as_or_and_all_compiles_no_constraint(self):
        scope = build_scope_state("需要 flow sensor", "flow_sensor")
        apply_user_scope_selections(scope, {
            "subcategory": {"mode": "selected", "values": ["Flow Sensor Components", "Flow Sensor Modules"]},
            "medium": {"mode": "all", "values": []},
        })
        state = apply_scope_to_query_state(QueryState(), scope)
        self.assertEqual(len(state.structured_facets["subcategory"]), 2)
        self.assertNotIn("measurement_medium", state.structured_facets)
        self.assertTrue(candidate_matches_structured_facets(
            {"subcategory": "Flow Sensor Modules"}, state.structured_facets, "flow_sensor"
        ))


class OwnershipTests(unittest.TestCase):
    def test_normalizer_does_not_accept_planner_category(self):
        plan = normalize_plan({"category": "flow_sensor", "target_entity": {"category": "flow_sensor"}}, {}, {"flow_sensor"})
        self.assertIsNone(plan.category)

    def test_flat_and_group_scope_writes_are_rejected(self):
        plan = QueryPlan(
            category="flow_sensor",
            operations=[FilterOperation("measurement_medium", "=", "gas"), FilterOperation("temperature", "<=", 100)],
            filter_groups=[FilterGroup("bad", [FilterOperation("subcategory", "=", "Flow Sensor Components")])],
            raw={"subcategory": "Flow Sensor Components"},
        )
        reject_protected_scope_writes(plan, "flow_sensor")
        self.assertEqual(
            [op.field for op in plan.operations],
            ["measurement_medium", "temperature"],
        )
        self.assertFalse(plan.filter_groups)
        self.assertIn("rejected_scope_writes", plan.raw)

    def test_planner_can_clear_subcategory_without_changing_family(self):
        scope = build_scope_state("liquid Flow Sensor Components", "flow_sensor")
        state = apply_scope_to_query_state(QueryState(), scope)
        state.filters = [FilterOperation("temperature", "<=", 100)]
        result = apply_plan(
            state,
            QueryPlan(
                category="temperature_sensor",
                subcategory_action="clear",
            ),
        )
        self.assertEqual(result.category, "flow_sensor")
        self.assertNotIn("subcategory", result.structured_facets)
        self.assertEqual(result.structured_facets["measurement_medium"], ["liquid"])


if __name__ == "__main__":
    unittest.main()
