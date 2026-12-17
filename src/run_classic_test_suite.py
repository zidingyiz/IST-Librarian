"""Run the current 25 classic queries and persist answers plus evaluations."""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "qwen_product_kb"
FIXTURE = APP / "tests" / "fixtures" / "golden_regression" / "golden_cases.json"
sys.path.insert(0, str(APP))

from kb import CONDUCTIVITY_INDEX_DIR, Settings, load_index
from product_filter_v2 import filter_products, sort_products
from query_schema_v2 import QueryState
from run_golden_regression import evaluate_case, jsonable, load_fixture
from v2_pipeline import run_v2_turn


def save(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "records": records,
    }, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path,
        default=ROOT / "outputs" / "classic_25_results_current.json",
    )
    parser.add_argument("--sample-size", type=int, default=None)
    parser.add_argument("--seed", type=int, default=20260921)
    args = parser.parse_args()

    records: list[dict] = []
    if args.output.exists():
        records = json.loads(args.output.read_text(encoding="utf-8")).get("records", [])
    completed = {item["case_id"] for item in records}
    fixture = load_fixture(FIXTURE)
    indexed_cases = list(enumerate(fixture["cases"], start=1))
    if args.sample_size is not None:
        if not 1 <= args.sample_size <= len(indexed_cases):
            parser.error(f"--sample-size must be between 1 and {len(indexed_cases)}")
        indexed_cases = sorted(random.Random(args.seed).sample(indexed_cases, args.sample_size))
    settings = Settings.from_env()
    manifest, vectors = load_index(CONDUCTIVITY_INDEX_DIR)

    for number, case in indexed_cases:
        if case["case_id"] in completed:
            continue
        started = time.perf_counter()
        try:
            answer, state, plan, _hits = run_v2_turn(
                case["query"], QueryState(), manifest, vectors, settings
            )
            products = sort_products(filter_products(manifest, state), state)
            trace = {
                "case_id": case["case_id"],
                "query": case["query"],
                "state": jsonable(state),
                "plan": jsonable(plan),
                "products": [
                    {key: item.get(key) for key in (
                        "variant_id", "order_code", "product_name", "model_name", "category"
                    )}
                    for item in products
                ],
                "answer": answer,
                "answer_checked": True,
            }
            evaluation = evaluate_case(case, trace)
            record = {
                "number": number,
                "case_id": case["case_id"],
                "query": case["query"],
                "description": case.get("description"),
                "expected": case.get("expected") or {},
                "elapsed_seconds": round(time.perf_counter() - started, 3),
                **trace,
                "evaluation": evaluation,
            }
        except Exception as exc:
            record = {
                "number": number,
                "case_id": case["case_id"],
                "query": case["query"],
                "description": case.get("description"),
                "expected": case.get("expected") or {},
                "elapsed_seconds": round(time.perf_counter() - started, 3),
                "error": f"{type(exc).__name__}: {exc}",
                "evaluation": {
                    "case_id": case["case_id"], "status": "ERROR",
                    "failures": [{"type": "runner_error", "actual": str(exc)}],
                },
            }
        records.append(record)
        save(args.output, records)
        print(
            f"{case['case_id']} {record['evaluation']['status']} "
            f"{record['elapsed_seconds']:.1f}s",
            flush=True,
        )
    return 0 if all(item["evaluation"]["status"] == "PASS" for item in records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
