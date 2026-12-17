"""Run versioned golden cases through the current Scope -> Planner -> Filter path."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "qwen_product_kb"
DEFAULT_FIXTURE = APP / "tests" / "fixtures" / "golden_regression" / "golden_cases.json"
DEFAULT_FAILURE_DIR = ROOT / "outputs" / "golden_regression_failures"
EXECUTABLE_STATUSES = {"confirmed", "partial"}


def jsonable(value: Any) -> Any:
    if hasattr(value, "to_dict"):
        return jsonable(value.to_dict())
    if is_dataclass(value):
        return jsonable(asdict(value))
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    return value


def load_fixture(path: Path = DEFAULT_FIXTURE) -> dict:
    document = json.loads(path.read_text(encoding="utf-8-sig"))
    ids = [case.get("case_id") for case in document.get("cases", [])]
    if not ids or any(not item for item in ids) or len(ids) != len(set(ids)):
        raise ValueError("golden fixture must contain unique, non-empty case_id values")
    return document


def _field(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").casefold()).strip("_")


def _unit(value: Any) -> str:
    return str(value or "").replace("℃", "°C").strip().casefold()


def _value_equal(actual: Any, expected: Any) -> bool:
    if isinstance(expected, list):
        if not isinstance(actual, (list, tuple)):
            numbers = re.findall(r"[-+]?\d+(?:\.\d+)?", str(actual or ""))
            if len(numbers) == len(expected):
                actual = [float(item) for item in numbers]
        return (
            isinstance(actual, (list, tuple))
            and len(actual) == len(expected)
            and all(_value_equal(left, right) for left, right in zip(actual, expected))
        )
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        try:
            return abs(float(actual) - float(expected)) <= 1e-9
        except (TypeError, ValueError):
            return False
    return str(actual or "").strip().casefold() == str(expected or "").strip().casefold()


def operation_matches(actual: dict, expected: dict) -> bool:
    if _field(actual.get("field")) != _field(expected.get("field")):
        return False
    operators = expected.get("operators")
    if operators is not None and actual.get("operator") not in operators:
        return False
    if "operator" in expected and actual.get("operator") != expected.get("operator"):
        return False
    if "value" in expected and not _value_equal(actual.get("value"), expected.get("value")):
        return False
    if "unit" in expected and _unit(actual.get("unit")) != _unit(expected.get("unit")):
        return False
    return True


def _identity_matches(product: dict, expected: dict) -> bool:
    return all(_value_equal(product.get(key), value) for key, value in expected.items())


def evaluate_case(case: dict, trace: dict) -> dict:
    expected = case.get("expected") or {}
    state = trace.get("state") or {}
    plan = trace.get("plan") or {}
    operations = list(state.get("filters") or [])
    groups = list(state.get("filter_groups") or [])
    products = list(trace.get("products") or [])
    failures: list[dict] = []

    scope = expected.get("scope") or {}
    if scope.get("family") and state.get("category") != scope["family"]:
        failures.append({"type":"scope_regression","expected":{"family":scope["family"]},"actual":{"family":state.get("category")}})
    facets = state.get("structured_facets") or {}
    actual_subcategory = facets.get("subcategory")
    if isinstance(actual_subcategory, (list, tuple)) and len(actual_subcategory) == 1:
        actual_subcategory = actual_subcategory[0]
    if scope.get("subcategory") and actual_subcategory != scope["subcategory"]:
        failures.append({"type":"scope_regression","expected":{"subcategory":scope["subcategory"]},"actual":{"subcategory":facets.get("subcategory")}})

    all_operations = operations + [condition for group in groups for condition in group.get("conditions", [])]
    for required in expected.get("required_operations") or []:
        if not any(operation_matches(actual, required) for actual in all_operations):
            failures.append({"type":"planner_constraint_regression","expected_required_operation":required,"actual":"missing","actual_operations":all_operations})
    for forbidden in expected.get("forbidden_operations") or []:
        matches = [actual for actual in all_operations if operation_matches(actual, forbidden)]
        if matches:
            failures.append({"type":"planner_constraint_regression","expected_forbidden_operation":forbidden,"actual":matches})
    for required_group in expected.get("required_groups") or []:
        matching_group = next(
            (
                group for group in groups
                if str(group.get("logic", "or")).casefold() == "or"
                and all(any(operation_matches(actual, item) for actual in group.get("conditions", [])) for item in required_group)
            ),
            None,
        )
        if matching_group is None:
            failures.append({"type":"planner_group_regression","expected_required_or_group":required_group,"actual_groups":groups})

    for required_product in expected.get("must_include") or []:
        if not any(_identity_matches(product, required_product) for product in products):
            failures.append({"type":"product_result_regression","must_include":required_product,"actual_product_count":len(products)})
    for excluded_product in expected.get("must_exclude") or []:
        matches = [product for product in products if _identity_matches(product, excluded_product)]
        if matches:
            failures.append({"type":"product_result_regression","must_exclude":excluded_product,"actual":matches})
    count = len(products)
    for key, predicate in (
        ("exact_result_count", lambda value: count == value),
        ("min_result_count", lambda value: count >= value),
        ("max_result_count", lambda value: count <= value),
    ):
        if key in expected and not predicate(int(expected[key])):
            failures.append({"type":"product_count_regression","contract":key,"expected":expected[key],"actual":count})

    answer = str(trace.get("answer") or "")
    if trace.get("answer_checked"):
        for term in expected.get("required_terms") or []:
            if str(term).casefold() not in answer.casefold():
                failures.append({"type":"answer_semantics_regression","required_term":term,"actual":"missing"})
        for term in expected.get("forbidden_terms") or []:
            if str(term).casefold() in answer.casefold():
                failures.append({"type":"answer_semantics_regression","forbidden_term":term,"actual":"present"})

    status = "PASS" if not failures else "FAIL"
    return {"case_id":case["case_id"],"status":status,"blocking":bool(case.get("blocking")),"failures":failures,"product_count":count,"planner_operations":all_operations,"planner_groups":groups}


def execute_case(case: dict, no_answer: bool) -> dict:
    if str(APP) not in sys.path:
        sys.path.insert(0, str(APP))
    from catalog_scope import apply_user_scope_selections, scope_state_from_dict
    from kb import CONDUCTIVITY_INDEX_DIR, Settings, load_index
    from product_filter_v2 import filter_products, matching_manifest_hits, sort_products
    from query_schema_v2 import QueryState
    import v2_pipeline

    settings = Settings.from_env()
    manifest, vectors = load_index(CONDUCTIVITY_INDEX_DIR)
    state = QueryState()
    original_run_state = v2_pipeline.run_v2_state
    if no_answer:
        def run_without_answer(question, candidate_state, candidate_manifest, candidate_vectors, candidate_settings):
            products = sort_products(filter_products(candidate_manifest, candidate_state), candidate_state)
            return "", matching_manifest_hits(candidate_manifest, products, candidate_state.limit), {"adjustment_options":[],"tightening_options":[]}
        v2_pipeline.run_v2_state = run_without_answer
    try:
        answer, state, plan, _ = v2_pipeline.run_v2_turn(case["query"], state, manifest, vectors, settings)
        pending = (getattr(plan, "raw", {}) or {}).get("pending_scope_request")
        scope_resume = None
        if pending:
            pending_state = scope_state_from_dict(pending)
            selections = {name:{"mode":"all","values":[]} for name in pending_state.unresolved_fields}
            resolved = apply_user_scope_selections(pending_state, selections)
            answer, state, plan, _ = v2_pipeline.run_v2_turn(case["query"], QueryState(), manifest, vectors, settings, validated_scope=resolved)
            scope_resume = {"selections":selections,"resolved":resolved.to_dict()}
    finally:
        v2_pipeline.run_v2_state = original_run_state

    products = sort_products(filter_products(manifest, state), state) if state.category else []
    return {
        "case_id":case["case_id"],
        "query":case["query"],
        "runtime_models":settings.model_runtime_trace(),
        "scope_resume":scope_resume,
        "state":jsonable(state),
        "plan":jsonable(plan),
        "products":[{key:item.get(key) for key in ("variant_id","order_code","product_name","model_name","category")} for item in products],
        "answer":answer if not no_answer else "",
        "answer_checked":not no_answer,
    }


def select_cases(document: dict, case_filter: str | None) -> list[dict]:
    cases = list(document["cases"])
    if case_filter:
        requested = {item.strip() for item in case_filter.split(",") if item.strip()}
        known = {case["case_id"] for case in cases}
        unknown = requested - known
        if unknown:
            raise ValueError(f"unknown case IDs: {sorted(unknown)}")
        cases = [case for case in cases if case["case_id"] in requested]
    return cases


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    parser.add_argument("--case", help="comma-separated case IDs, e.g. q14,q18")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--no-answer", action="store_true")
    parser.add_argument("--failure-dir", type=Path, default=DEFAULT_FAILURE_DIR)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be >= 1")

    document = load_fixture(args.fixture)
    cases = select_cases(document, args.case)
    summaries = []
    print("Golden Regression")
    for case in cases:
        if case.get("status") not in EXECUTABLE_STATUSES:
            print(f"{case['case_id']} SKIP ({case.get('status')})")
            summaries.append({"case_id":case["case_id"],"status":"SKIP","blocking":False,"runs":[]})
            continue
        runs = []
        for run_number in range(1, args.runs + 1):
            try:
                trace = execute_case(case, args.no_answer)
                evaluation = evaluate_case(case, trace)
            except Exception as exc:
                trace = {"case_id":case["case_id"],"exception":f"{type(exc).__name__}: {exc}"}
                evaluation = {"case_id":case["case_id"],"status":"ERROR","blocking":bool(case.get("blocking")),"failures":[{"type":"runner_error","actual":trace["exception"]}]}
            runs.append(evaluation)
            print(f"{case['case_id']} run {run_number} {evaluation['status']}")
            if evaluation["status"] != "PASS":
                args.failure_dir.mkdir(parents=True, exist_ok=True)
                path = args.failure_dir / f"{case['case_id']}_run{run_number}.json"
                path.write_text(json.dumps({"case":case,"evaluation":evaluation,"trace":trace}, ensure_ascii=False, indent=2), encoding="utf-8")
                print(json.dumps(evaluation["failures"], ensure_ascii=False, indent=2))
        pass_count = sum(item["status"] == "PASS" for item in runs)
        summaries.append({"case_id":case["case_id"],"status":"PASS" if pass_count == args.runs else "FAIL","blocking":bool(case.get("blocking")),"stability":pass_count / args.runs,"runs":runs})

    blocking = [item for item in summaries if item["blocking"]]
    blocking_pass = sum(item["status"] == "PASS" for item in blocking)
    final = "PASS" if blocking_pass == len(blocking) else "FAIL"
    print(f"Blocking cases: {blocking_pass} / {len(blocking)} PASS")
    print(f"FINAL: {final}")
    return 0 if final == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
