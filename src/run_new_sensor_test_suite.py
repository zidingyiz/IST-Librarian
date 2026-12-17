"""Run the 2026-09 new sensor query suite and write resumable raw results."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.getenv("IST_TEST_APP_DIR", ROOT / "qwen_product_kb")).resolve()
sys.path.insert(0, str(APP))

from kb import CONDUCTIVITY_INDEX_DIR, Settings, load_index
from product_filter_v2 import adjustment_options, filter_products, sort_products
from query_schema_v2 import (
    FilterGroup,
    FilterOperation,
    QueryState,
    SortOperation,
    apply_adjustment_option,
)
from v2_pipeline import run_v2_state, run_v2_turn


SINGLE_CASES = [
    ("S01", "请列出 FS2 系列目前资料中能确认的产品，并说明它们各自的流动方向。", "flow_sensor", ["model_name"], []),
    ("S02", "我要测空气流量，设备环境可能从 -10°C 到 120°C，请找工作温度能完整覆盖这个区间的流量传感器。", "flow_sensor", ["operating_temperature_range"], []),
    ("S03", "给计量泵找一个测液体的流量模块，我要模块，不要裸传感元件。", "flow_sensor", [], ["subcategory", "measurement_medium"]),
    ("S04", "哪些流量产品的工作温度范围包含 140°C？请按最高工作温度从高到低排列。", "flow_sensor", ["operating_temperature_range"], []),
    ("S05", "我在做呼吸气流监测，希望响应时间尽可能短，请比较有响应时间资料的气体流量产品。", "flow_sensor", [], ["measurement_medium"]),
    ("S06", "纯水质量监测需要覆盖 0.01 到 1 mS/cm，请找电导率范围能够完整覆盖的产品。", "conductivity_sensor", ["conductivity_range"], []),
    ("S07", "在电导率传感器中，只保留电极常数大于 0.7 cm⁻¹ 的型号，并显示测量频率范围。", "conductivity_sensor", ["cell_constant"], []),
    ("S08", "找引线至少 50 mm、工作温度上限不低于 100°C 的电导率传感器，优先长引线。", "conductivity_sensor", ["wire_length", "operating_temperature_range"], []),
    ("S09", "电导率传感器测冷却液时，安装和校准有哪些注意事项？", "conductivity_sensor", [], []),
    ("S10", "找能覆盖 -100°C 到 250°C 的铂电阻，Pt100 或 Pt1000 都可以，精度要 Class B 或更好。", "temperature_sensor", ["operating_temperature_range"], []),
    ("S11", "我要符合 IEC 60751、可以测到 500°C 的 Pt100，请把所有符合资料的精度等级都列出来。", "temperature_sensor", ["nominal_resistance", "operating_temperature_range"], []),
    ("S12", "实验标定设备需要 Pt1000，温度覆盖 0 到 100°C，并明确要求 IEC 60751 F0.15。", "temperature_sensor", ["nominal_resistance", "operating_temperature_range", "tolerance_class"], []),
    ("S13", "探头内部空间有限，温度元件实体尺寸不能超过 2.0×1.3×0.8 mm，工作温度要包含 120°C。", "temperature_sensor", ["length", "width", "height", "operating_temperature_range"], []),
    ("S14", "我要在控制板附近测温，范围 -20 到 80°C，精度 ±0.3°C。请给参数候选。", "temperature_sensor", ["operating_temperature_range"], []),
    ("S15", "需要已经校准、数字输出、测量范围包含 -20°C 和 100°C 的温度传感器元件。", "temperature_sensor", [], ["subcategory"]),
    ("S16", "燃料电池冷却回路测温时，影响响应时间的因素有哪些？如果资料允许，再列出响应时间最短的参数候选。", "temperature_sensor", [], []),
    ("S17", "找测量范围覆盖 10%RH 到 90%RH、带数字接口的湿度模块。", "humidity_sensor", [], ["subcategory"]),
    ("S18", "造纸设备润滑油需要监测水活度，MK33 系列资料能确认哪些适用场景和使用限制？", "humidity_sensor", ["model_name"], []),
    ("S19", "压缩空气系统需要带过程连接的湿度产品，请显示最大压力、数字接口和工作温度。", "humidity_sensor", [], []),
    ("S20", "气象探空需要响应尽可能快的湿度传感器，请按 t63 响应时间从短到长排序。", "humidity_sensor", [], []),
    ("S21", "输液泵堵塞监测需要量程包含 0 到 50 N 的力传感器，并显示受力方向和安装方式。", "force_sensor", ["force_range"], []),
    ("S22", "找宽度不超过 10 mm、工作温度包含 60°C 的力传感器，按宽度从小到大排。", "force_sensor", ["width", "operating_temperature_range"], []),
    ("S23", "细胞培养过程要连续监测葡萄糖或乳酸，找适合的生物传感器，并显示推荐流速和响应时间。", "bio_sensor", [], []),
    ("S24", "我要一个推荐流速不高于 5 µL/min、pH 范围覆盖 6.8 到 7.4 的生物传感器。", "bio_sensor", ["recommended_flow_rate", "ph_range"], []),
    ("S25", "哪款生物电子设备支持当前生物传感器，并且每秒读数最多？请显示接口和工作电压。", "bio_electronics", [], []),
]

SESSIONS = {
    "A": [
        "我需要测空气的流量传感器。",
        "工作温度要完整覆盖 20 到 100°C。",
        "再按响应时间从短到长排。",
        "取消工作温度条件，其他条件保持。",
    ],
    "B": [
        "找能覆盖 1 到 80 mS/cm 的电导率传感器。",
        "只保留电极常数大于 0.6 cm⁻¹ 的。",
        "我要引线最长的排在前面。",
        "选择排在第一位且有订货号的产品。",
        "这个产品安装时要注意什么？",
    ],
    "C": [
        "我需要湿度传感器元件。",
        "测量范围要覆盖 20%RH 到 95%RH。",
        "改成已经校准的湿度模块。",
        "只要带数字接口的。",
    ],
    "D": [
        "找量程覆盖 0 到 20 N 的力传感器。",
        "工作温度还要包含 50°C。",
        "不要力传感器了，改查温度传感器。",
        "我要 Pt1000，能测到 300°C。",
    ],
    "E": [
        "找工作温度覆盖 -200 到 900°C、尺寸不超过 1×1×0.2 mm 的 Pt1000。",
        "@remove:height",
        "@remove:width",
    ],
    "F": [
        "找工作温度覆盖 -10 到 80°C 的气体流量传感器。",
        "选择其中订货号 103705。",
        "我想订 5 个样品，怎么下单？",
        "请给我中国地区联系人。",
    ],
    "G": [
        "I need a conductivity sensor covering 5 to 50 mS/cm.",
        "Keep only products with a cell constant above 0.65 cm-1.",
        "Sort them by wire length, longest first.",
        "Select order code 103858.",
        "What are the documented limitations of this product?",
    ],
}

SESSION_CATEGORIES = {
    "A": ["flow_sensor"] * 4,
    "B": ["conductivity_sensor"] * 5,
    "C": ["humidity_sensor"] * 4,
    "D": ["force_sensor", "force_sensor", "temperature_sensor", "temperature_sensor"],
    "E": ["temperature_sensor"] * 3,
    "F": ["flow_sensor"] * 4,
    "G": ["conductivity_sensor"] * 5,
}


def state_fields(state: QueryState) -> set[str]:
    fields = {item.field for item in state.filters}
    fields.update(item.field for group in state.filter_groups for item in group.conditions)
    fields.update(item.field for item in state.sort)
    fields.update(state.select_fields)
    return fields


def restore_state(payload: dict) -> QueryState:
    """Restore enough persisted state to resume a partially completed session."""
    return QueryState(
        category=payload.get("category"),
        structured_facets=dict(payload.get("structured_facets") or {}),
        filters=[FilterOperation(**item) for item in payload.get("filters") or []],
        filter_groups=[
            FilterGroup(
                group_id=item["group_id"],
                conditions=[FilterOperation(**condition) for condition in item.get("conditions") or []],
                logic=item.get("logic", "or"),
                action=item.get("action", "add"),
                source_text=item.get("source_text", ""),
            )
            for item in payload.get("filter_groups") or []
        ],
        select_fields=list(payload.get("select_fields") or []),
        sort=[SortOperation(**item) for item in payload.get("sort") or []],
        scenario=payload.get("scenario"),
        limit=int(payload.get("limit") or 10),
    )


def evaluate(
    answer: str,
    state: QueryState,
    expected_category: str,
    required_fields: list[str],
    required_facets: list[str],
    products: list[dict],
) -> dict:
    checks = []
    observations = []
    checks.append((state.category == expected_category, f"类别应为 {expected_category}，实际为 {state.category}"))
    fields = state_fields(state)
    for field in required_fields:
        checks.append((field in fields, f"应识别字段 {field}"))
    for facet in required_facets:
        facet_set = bool(state.structured_facets.get(facet))
        if expected_category == "flow_sensor" and facet in {"subcategory", "measurement_medium"}:
            if not facet_set:
                observations.append(
                    f"Flow 查询未设置 {facet}；按本轮验收规则不单独判错，需由回答如实提示当前状态。"
                )
            continue
        checks.append((facet_set, f"应设置 {facet}"))
    checks.append((bool(answer.strip()), "回答不能为空"))
    checks.append(("Traceback" not in answer and "TypeError:" not in answer, "回答不能包含运行错误"))
    failures = [message for passed, message in checks if not passed]
    if not products:
        observations.append("当前条件无候选；需检查回答是否正确列出条件和放宽方案。")
    if "snake_case" in answer or re.search(r"\b[a-z]+_[a-z_]+\b", answer):
        observations.append("回答可能暴露内部字段名，建议人工复核。")
    if "暂时没有产品" in answer or "no product" in answer.casefold():
        observations.append("回答进入无结果分支。")
    return {
        "status": "PASS" if not failures else "FAIL",
        "checks": [{"passed": passed, "message": message} for passed, message in checks],
        "failures": failures,
        "observations": observations,
    }


def record_turn(
    case_id: str,
    group: str,
    turn: int,
    question: str,
    answer: str,
    state: QueryState,
    plan: object,
    products: list[dict],
    elapsed: float,
    expected_category: str,
    required_fields: list[str] | None = None,
    required_facets: list[str] | None = None,
) -> dict:
    return {
        "case_id": case_id,
        "group": group,
        "turn": turn,
        "question": question,
        "answer": answer,
        "elapsed_seconds": round(elapsed, 3),
        "state": state.to_dict(),
        "plan": plan.to_dict() if hasattr(plan, "to_dict") else plan,
        "product_count": len(products),
        "top_products": [
            {"product_name": item.get("product_name"), "order_code": item.get("order_code")}
            for item in products[:10]
        ],
        "evaluation": evaluate(
            answer,
            state,
            expected_category,
            required_fields or [],
            required_facets or [],
            products,
        ),
    }


def save(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "records": records,
    }, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "outputs" / "new_sensor_suite_results.json")
    args = parser.parse_args()
    records = []
    if args.output.exists():
        records = json.loads(args.output.read_text(encoding="utf-8")).get("records", [])
    completed = {item["case_id"] for item in records}
    settings = Settings.from_env()
    manifest, vectors = load_index(CONDUCTIVITY_INDEX_DIR)

    for case_id, question, category, fields, facets in SINGLE_CASES:
        if case_id in completed:
            continue
        started = time.perf_counter()
        try:
            answer, state, plan, _ = run_v2_turn(
                question, QueryState(), manifest, vectors, settings
            )
            products = sort_products(filter_products(manifest, state), state)
            record = record_turn(case_id, "single", 1, question, answer, state, plan,
                                 products, time.perf_counter() - started, category, fields, facets)
        except Exception as exc:
            record = {"case_id": case_id, "group": "single", "turn": 1,
                      "question": question, "error": f"{type(exc).__name__}: {exc}",
                      "evaluation": {"status": "ERROR", "failures": [str(exc)], "observations": []}}
        records.append(record)
        save(args.output, records)
        print(case_id, record["evaluation"]["status"], flush=True)

    for session, questions in SESSIONS.items():
        state = QueryState()
        for turn, question in enumerate(questions, start=1):
            case_id = f"{session}-{turn}"
            if case_id in completed:
                prior = next(item for item in records if item["case_id"] == case_id)
                state = restore_state(prior["state"])
                continue
            started = time.perf_counter()
            try:
                if question.startswith("@remove:"):
                    field = question.split(":", 1)[1]
                    options = adjustment_options(manifest, state, limit=20)
                    option = next((item for item in options if item.get("field") == field), None)
                    if option is None:
                        # Use the same state mutation semantics as the UI removal control.
                        state.filters = [item for item in state.filters if item.field != field]
                    else:
                        state = apply_adjustment_option(state, option)
                    answer, _hits, metadata = run_v2_state(
                        f"取消 {field} 条件", state, manifest, vectors, settings
                    )
                    plan = {"ui_action": "remove_condition", "field": field, **metadata}
                    display_question = f"[界面操作] 取消 {field} 条件"
                else:
                    answer, state, plan, _ = run_v2_turn(question, state, manifest, vectors, settings)
                    display_question = question
                products = sort_products(filter_products(manifest, state), state)
                record = record_turn(
                    case_id, f"session_{session}", turn, display_question, answer, state, plan,
                    products, time.perf_counter() - started, SESSION_CATEGORIES[session][turn - 1]
                )
            except Exception as exc:
                record = {"case_id": case_id, "group": f"session_{session}", "turn": turn,
                          "question": question, "error": f"{type(exc).__name__}: {exc}",
                          "evaluation": {"status": "ERROR", "failures": [str(exc)], "observations": []}}
            records.append(record)
            save(args.output, records)
            print(case_id, record["evaluation"]["status"], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
