from __future__ import annotations

import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from run_golden_regression import (  # noqa: E402
    DEFAULT_FIXTURE,
    evaluate_case,
    load_fixture,
    operation_matches,
    select_cases,
)


class GoldenRegressionGateTests(unittest.TestCase):
    def test_fixture_has_all_25_unique_cases_and_blocking_p0(self) -> None:
        document = load_fixture(DEFAULT_FIXTURE)
        cases = document["cases"]
        self.assertEqual(25, len(cases))
        self.assertEqual(25, len({case["case_id"] for case in cases}))
        blocking = {case["case_id"] for case in cases if case.get("blocking")}
        self.assertEqual({"q14", "q18"}, blocking)

    def test_case_filter_accepts_comma_separated_ids(self) -> None:
        document = load_fixture(DEFAULT_FIXTURE)
        self.assertEqual(["q14", "q18"], [case["case_id"] for case in select_cases(document, "q14,q18")])

    def test_operation_matcher_supports_operator_sets_and_units(self) -> None:
        actual = {"field":"Length","operator":"<=","value":2.5,"unit":"mm"}
        expected = {"field":"length","operators":["<","<="],"value":2.5,"unit":"mm"}
        self.assertTrue(operation_matches(actual, expected))

    def test_operation_matcher_accepts_serialized_numeric_range(self) -> None:
        actual = {"field":"operating_temperature_range","operator":"covers","value":"[-40, 150]","unit":"°C"}
        expected = {"field":"operating_temperature_range","operator":"covers","value":[-40,150],"unit":"℃"}
        self.assertTrue(operation_matches(actual, expected))

    def test_failure_is_diagnostic(self) -> None:
        case = {"case_id":"q18","blocking":True,"expected":{"required_operations":[{"field":"length","operator":"<=","value":2.5,"unit":"mm"}],"forbidden_operations":[{"field":"size"}]}}
        trace = {"state":{"filters":[{"field":"size","operator":"contains","value":"2.5×1.6×1.1","unit":"code"}],"filter_groups":[],"structured_facets":{}},"plan":{},"products":[],"answer_checked":False}
        result = evaluate_case(case, trace)
        self.assertEqual("FAIL", result["status"])
        failure_types = {item["type"] for item in result["failures"]}
        self.assertIn("planner_constraint_regression", failure_types)


if __name__ == "__main__":
    unittest.main()
