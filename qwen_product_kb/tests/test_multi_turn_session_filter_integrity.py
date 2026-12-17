"""Regression coverage for session scope locks and family-scoped filters."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from catalog_scope import (
    USER_OVERRIDE_SOURCE,
    apply_scope_to_query_state,
    apply_user_scope_override,
    build_scope_state,
)
from facet_registry import family_supports_facet, sanitize_state_for_family
from product_filter_v2 import additional_filter_options, filter_products, tightening_options
from query_schema_v2 import (
    FilterGroup,
    FilterOperation,
    QueryPlan,
    QueryState,
    SortOperation,
    reject_protected_scope_writes,
)
from v2_pipeline import run_v2_turn


RTD = "RTD: Temperature sensor components"
TSIC = "Calibrated Digital Temperature Sensors Components"


def _no_identity() -> SimpleNamespace:
    return SimpleNamespace(status="unresolved", category=None)


class MultiTurnScopeLockTests(unittest.TestCase):
    def setUp(self):
        self.state = apply_scope_to_query_state(
            QueryState(), build_scope_state("需要 RTD 温度传感器", "temperature_sensor")
        )

    def _run_later_turn(self, question: str):
        with (
            patch("v2_pipeline.resolve_product_identity", return_value=_no_identity()),
            patch("v2_pipeline.classify_sensor_category") as classifier,
            patch("v2_pipeline.plan_query", return_value=QueryPlan()) as planner,
            patch("v2_pipeline.run_v2_state", return_value=("ok", [], {})),
        ):
            result = run_v2_turn(
                question,
                self.state,
                {},
                np.empty((0, 0)),
                SimpleNamespace(),
            )
        return result, classifier, planner

    def test_later_turn_skips_subcategory_resolution(self):
        (answer, state, plan, _hits), classifier, planner = self._run_later_turn("提高精度")
        self.assertEqual(answer, "ok")
        self.assertEqual(state.structured_facets["subcategory"], [RTD])
        classifier.assert_not_called()
        planner.assert_called_once()
        self.assertEqual(plan.raw["subcategory_decision_owner"], "query_planner")

    def test_ambiguous_product_form_language_does_not_reopen_scope(self):
        (_answer, state, plan, _hits), classifier, _planner = self._run_later_turn("提高精度")
        self.assertEqual(state.structured_facets["subcategory"], [RTD])
        self.assertFalse(plan.raw.get("pending_scope_request"))
        classifier.assert_not_called()

    def test_planner_can_change_subcategory_in_natural_language(self):
        with (
            patch("v2_pipeline.resolve_product_identity", return_value=_no_identity()),
            patch(
                "v2_pipeline.plan_query",
                return_value=QueryPlan(
                    category="temperature_sensor",
                    subcategory=TSIC,
                    subcategory_action="replace",
                ),
            ) as planner,
            patch("v2_pipeline.run_v2_state", return_value=("ok", [], {})),
        ):
            answer, state, plan, hits = run_v2_turn(
                "不要 RTD 了，我要 calibrated sensor",
                self.state,
                {},
                np.empty((0, 0)),
                SimpleNamespace(),
            )
        self.assertEqual(answer, "ok")
        self.assertEqual(state.structured_facets["subcategory"], TSIC)
        self.assertEqual(plan.subcategory, TSIC)
        self.assertEqual(hits, [])
        planner.assert_called_once()

    def test_ui_override_is_locked_and_audited(self):
        scope = apply_user_scope_override(self.state.scope_state, "subcategory", [TSIC])
        self.assertEqual(scope.subcategory.values, [TSIC])
        self.assertEqual(scope.subcategory.source, USER_OVERRIDE_SOURCE)
        self.assertTrue(scope.subcategory.locked)
        state = apply_scope_to_query_state(self.state, scope)
        self.assertEqual(state.structured_facets["subcategory"], [TSIC])


class FamilyScopedFilterIntegrityTests(unittest.TestCase):
    @staticmethod
    def _conductivity_state() -> QueryState:
        return apply_scope_to_query_state(
            QueryState(),
            build_scope_state("Conductivity Sensor", "conductivity_sensor"),
        )

    def test_conductivity_rejects_medium_in_backend_and_serialization(self):
        state = self._conductivity_state()
        state.structured_facets["measurement_medium"] = ["liquid"]
        state.filters = [FilterOperation("measurement_medium", "=", "liquid")]
        state.filter_groups = [
            FilterGroup("bad", [FilterOperation("medium", "=", "gas")])
        ]
        state.select_fields = ["measurement_medium"]
        state.sort = [SortOperation("measurement_medium")]
        sanitize_state_for_family(state)
        serialized = state.to_dict()
        self.assertNotIn("measurement_medium", serialized["structured_facets"])
        self.assertEqual(serialized["filters"], [])
        self.assertEqual(serialized["filter_groups"], [])
        self.assertEqual(serialized["select_fields"], [])
        self.assertEqual(serialized["sort"], [])
        self.assertFalse(family_supports_facet("conductivity_sensor", "measurement_medium"))

    def test_conductivity_option_providers_do_not_offer_medium(self):
        state = self._conductivity_state()
        products = [
            {"facts": [{"parameter": "Measurement Medium", "value": value}]}
            for value in ("Liquid", "Gas")
        ]
        self.assertNotIn(
            "measurement_medium",
            {item["field"] for item in additional_filter_options(products, state)},
        )
        self.assertNotIn(
            "measurement_medium",
            {item["field"] for item in tightening_options(products, state)},
        )

    def test_conductivity_later_turn_does_not_gain_medium(self):
        state = self._conductivity_state()
        with (
            patch("v2_pipeline.resolve_product_identity", return_value=_no_identity()),
            patch("v2_pipeline.classify_sensor_category") as classifier,
            patch("v2_pipeline.plan_query", return_value=QueryPlan()),
            patch("v2_pipeline.run_v2_state", return_value=("ok", [], {})),
        ):
            _answer, next_state, _plan, _hits = run_v2_turn(
                "再找精度高一点的", state, {}, np.empty((0, 0)), SimpleNamespace()
            )
        self.assertNotIn("measurement_medium", next_state.to_dict()["structured_facets"])
        classifier.assert_not_called()

    def test_flow_to_conductivity_removes_medium_and_old_filters(self):
        flow = apply_scope_to_query_state(
            QueryState(),
            build_scope_state("liquid Flow Sensor Components", "flow_sensor"),
        )
        flow.filters = [FilterOperation("flow_range", "contains", 5, "ml/min")]
        conductivity = build_scope_state("Conductivity Sensor", "conductivity_sensor")
        switched = apply_scope_to_query_state(flow, conductivity)
        self.assertEqual(switched.category, "conductivity_sensor")
        self.assertNotIn("measurement_medium", switched.structured_facets)
        self.assertEqual(switched.filters, [])
        self.assertNotIn("measurement_medium", switched.to_dict()["structured_facets"])

    def test_conductivity_to_flow_enables_medium_again(self):
        state = self._conductivity_state()
        flow = build_scope_state("liquid Flow Sensor Components", "flow_sensor")
        switched = apply_scope_to_query_state(state, flow)
        self.assertEqual(switched.category, "flow_sensor")
        self.assertEqual(switched.structured_facets["measurement_medium"], ["liquid"])
        self.assertTrue(family_supports_facet("flow_sensor", "measurement_medium"))

    def test_planner_medium_write_is_diagnosed_for_conductivity(self):
        plan = QueryPlan(raw={
            "operations": [
                {"field": "measurement_medium", "operator": "=", "value": "liquid"}
            ]
        })
        reject_protected_scope_writes(plan, "conductivity_sensor")
        rejected = plan.raw["rejected_family_scoped_filters"]
        self.assertEqual(rejected[0]["reason"], "invalid_family_scoped_filter")
        self.assertEqual(rejected[0]["family"], "conductivity_sensor")

    def test_filter_engine_removes_non_family_technical_filter(self):
        state = self._conductivity_state()
        state.filters = [FilterOperation("flow_range", "contains", 5, "ml/min")]
        filter_products({}, state)
        self.assertEqual(state.filters, [])
        self.assertIn(
            "removed_non_family_technical_filter:flow_range",
            state.compatibility_warnings,
        )


if __name__ == "__main__":
    unittest.main()
