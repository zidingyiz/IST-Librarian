"""Regression coverage for exact lookup versus reference-based similarity search."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from product_filter_v2 import rank_similar_products
from product_catalog import IdentityResolution
from query_schema_v2 import FilterOperation, QueryPlan, QueryState, apply_plan
from v2_pipeline import _similarity_search_requested, run_v2_turn


REFERENCE = {
    "category": "flow_sensor",
    "model_name": "FS2",
    "product_name": "FS2T.0.1E.025",
    "order_code": "103663",
    "subcategory": "Flow Sensor Components",
    "measurement_medium": "gas",
    "facts": [
        {"parameter": "Output Signal", "value": "0.5-4.5 V"},
        {"parameter": "Temperature Compensation", "value": True},
    ],
}


def _identity() -> IdentityResolution:
    return IdentityResolution(
        status="exact",
        category="flow_sensor",
        entity_type="product_name",
        value="FS2T.0.1E.025",
        query="FS2T.0.1E.025",
        matches=[{"model_name": "FS2"}],
    )


class SimilarityReferenceSearchTests(unittest.TestCase):
    def test_similarity_wording_is_distinct_from_plain_lookup(self):
        self.assertTrue(_similarity_search_requested("帮我找和 FS2T.0.1E.025 相似的传感器"))
        self.assertTrue(_similarity_search_requested("replacement for FS2T.0.1E.025"))
        self.assertFalse(_similarity_search_requested("查询 FS2T.0.1E.025 的参数"))

    def test_similarity_ranking_excludes_reference_and_allows_other_models(self):
        same_model = {
            **REFERENCE,
            "product_name": "FS2 sibling",
            "order_code": "200001",
        }
        other_model = {
            **REFERENCE,
            "model_name": "FS3",
            "product_name": "FS3 alternative",
            "order_code": "300001",
        }
        ranked = rank_similar_products([REFERENCE, other_model, same_model], REFERENCE)
        self.assertEqual(["FS2 sibling", "FS3 alternative"], [p["product_name"] for p in ranked])

    def test_similarity_identity_becomes_reference_not_filter(self):
        old_state = QueryState(
            category="flow_sensor",
            filters=[FilterOperation("product_name", "=", "FS2T.0.1E.025")],
        )
        with (
            patch("v2_pipeline.resolve_product_identity", return_value=_identity()),
            patch("v2_pipeline.plan_query", return_value=QueryPlan(category="flow_sensor")),
            patch("v2_pipeline.filter_products", return_value=[REFERENCE]),
            patch("v2_pipeline.run_v2_state", return_value=("ok", [], {})),
        ):
            answer, state, plan, _ = run_v2_turn(
                "帮我找和 FS2T.0.1E.025 相似的传感器",
                old_state,
                {},
                np.empty((0, 0)),
                SimpleNamespace(),
            )
        self.assertEqual("ok", answer)
        self.assertEqual("similarity", state.search_mode)
        self.assertEqual("FS2T.0.1E.025", state.reference_product["product_name"])
        self.assertFalse({"product_name", "model_name", "order_code"} & {f.field for f in state.filters})
        self.assertEqual("similar_products", plan.raw["answer_intent"])

    def test_plain_exact_lookup_remains_a_hard_filter(self):
        with (
            patch("v2_pipeline.resolve_product_identity", return_value=_identity()),
            patch("v2_pipeline.plan_query", return_value=QueryPlan(category="flow_sensor")),
            patch("v2_pipeline.run_v2_state", return_value=("ok", [], {})),
        ):
            _, state, _, _ = run_v2_turn(
                "查询 FS2T.0.1E.025 的参数",
                QueryState(),
                {},
                np.empty((0, 0)),
                SimpleNamespace(),
            )
        self.assertIsNone(state.search_mode)
        self.assertIsNone(state.reference_product)
        self.assertEqual(["product_name"], [item.field for item in state.filters])

    def test_followup_preserves_reference_context(self):
        state = QueryState(
            category="flow_sensor",
            search_mode="similarity",
            reference_product=REFERENCE,
        )
        updated = apply_plan(
            state,
            QueryPlan(
                category="flow_sensor",
                operations=[FilterOperation("temperature_compensation", "=", True)],
            ),
        )
        self.assertEqual("similarity", updated.search_mode)
        self.assertEqual("103663", updated.reference_product["order_code"])
        self.assertEqual(["temperature_compensation"], [item.field for item in updated.filters])


if __name__ == "__main__":
    unittest.main()
