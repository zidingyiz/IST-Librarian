from __future__ import annotations

import inspect
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from facet_filtering import (
    FACET_FILTER_SPECS,
    candidate_matches_structured_facets,
    get_facet_filter_spec,
)
from facet_registry import family_supports_facet
from kb import CONDUCTIVITY_INDEX_DIR, load_index
from product_filter_v2 import execute_filter_query, filter_products, load_scope_products
from query_schema_v2 import FilterOperation, QueryState
from temperature_subcategory import RTD_SUBCATEGORY


class GenericFacetFilteringPhase5Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest, _ = load_index(CONDUCTIVITY_INDEX_DIR)

    def _ids(self, state: QueryState) -> list[str]:
        return [item["variant_id"] for item in filter_products(self.manifest, state)]

    def test_subcategory_filter_spec_exists(self):
        spec = get_facet_filter_spec("subcategory")
        self.assertIsNotNone(spec)
        self.assertEqual((spec.product_field, spec.operator), ("subcategory", "equals"))

    def test_measurement_medium_filter_spec_exists(self):
        spec = get_facet_filter_spec("measurement_medium")
        self.assertIsNotNone(spec)
        self.assertEqual(
            (spec.product_field, spec.operator),
            ("measurement_medium", "equals"),
        )

    def test_only_current_facets_have_metadata(self):
        self.assertEqual(
            set(FACET_FILTER_SPECS), {"subcategory", "measurement_medium"}
        )

    def test_exact_matching(self):
        candidate = {"subcategory": "Flow Sensor Modules"}
        self.assertTrue(
            candidate_matches_structured_facets(
                candidate,
                {"subcategory": "Flow Sensor Modules"},
                "flow_sensor",
            )
        )
        self.assertFalse(
            candidate_matches_structured_facets(
                candidate,
                {"subcategory": "flow sensor modules"},
                "flow_sensor",
            )
        )

    def test_multiple_facets_use_and(self):
        facets = {
            "subcategory": "Flow Sensor Modules",
            "measurement_medium": "liquid",
        }
        self.assertTrue(
            candidate_matches_structured_facets(
                {"subcategory": "Flow Sensor Modules", "measurement_medium": "liquid"},
                facets,
                "flow_sensor",
            )
        )
        self.assertFalse(
            candidate_matches_structured_facets(
                {"subcategory": "Flow Sensor Modules", "measurement_medium": "gas"},
                facets,
                "flow_sensor",
            )
        )

    def test_flow_supports_medium(self):
        self.assertTrue(family_supports_facet("flow_sensor", "measurement_medium"))

    def test_temperature_ignores_flow_only_medium(self):
        clean = self._ids(
            QueryState(category="temperature_sensor", structured_facets={"subcategory": [RTD_SUBCATEGORY]})
        )
        accidental = self._ids(
            QueryState(
                category="temperature_sensor",
                structured_facets={
                    "subcategory": [RTD_SUBCATEGORY],
                    "measurement_medium": ["liquid"],
                },
            )
        )
        self.assertEqual(accidental, clean)
        self.assertTrue(clean)

    def test_unknown_facet_is_ignored_without_field_access(self):
        candidate = {"known": "value"}
        self.assertTrue(
            candidate_matches_structured_facets(
                candidate,
                {"unknown_future_facet": "abc"},
                "flow_sensor",
            )
        )
        self.assertNotIn("unknown_future_facet", candidate)

    def test_candidate_missing_mapped_field_does_not_match(self):
        self.assertFalse(
            candidate_matches_structured_facets(
                {}, {"measurement_medium": "liquid"}, "flow_sensor"
            )
        )

    def test_phase4_liquid_module_ids_are_preserved(self):
        state = QueryState(
            category="flow_sensor",
            structured_facets={
                "subcategory": ["Flow Sensor Modules"],
                "measurement_medium": ["liquid"],
            },
        )
        self.assertEqual(self._ids(state), ["VF009", "VF011", "VF010"])

    def test_phase4_gas_module_ids_are_preserved(self):
        state = QueryState(
            category="flow_sensor",
            structured_facets={
                "subcategory": ["Flow Sensor Modules"],
                "measurement_medium": ["gas"],
            },
        )
        self.assertEqual(
            self._ids(state),
            ["VF012", "VF013", "VF014", "VF027", "VF018", "VF025", "VF026"],
        )

    def test_temperature_subcategory_still_filters(self):
        all_ids = self._ids(QueryState(category="temperature_sensor"))
        rtd_ids = self._ids(
            QueryState(category="temperature_sensor", structured_facets={"subcategory": [RTD_SUBCATEGORY]})
        )
        self.assertTrue(rtd_ids)
        self.assertLess(len(rtd_ids), len(all_ids))

    def test_generic_facets_compose_with_planner_operation(self):
        state = QueryState(
            category="flow_sensor",
            structured_facets={
                "subcategory": ["Flow Sensor Modules"],
                "measurement_medium": ["liquid"],
            },
            filters=[
                FilterOperation(
                    field="flow_range",
                    operator="contains",
                    value=5,
                    unit="ml/min",
                    action="replace",
                    source_text="5 ml/min",
                )
            ],
        )
        result = execute_filter_query(self.manifest, state)
        self.assertEqual(result.status, "INVALID_FILTER_UPDATE")
        self.assertEqual(result.rejected[0]["reason"], "UNKNOWN_FIELD")
        self.assertFalse(result.products)
        self.assertEqual(state.filters[0].field, "flow_range")

    def test_filter_core_has_no_per_facet_condition(self):
        source = inspect.getsource(load_scope_products)
        self.assertIn("candidate_matches_structured_facets", source)
        self.assertNotIn("state.subcategory", source)
        self.assertNotIn('get("measurement_medium")', source)


if __name__ == "__main__":
    unittest.main()
