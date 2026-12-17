from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kb import CONDUCTIVITY_INDEX_DIR, load_index
from product_filter_v2 import _load_products, filter_products
from query_schema_v2 import QueryPlan, QueryState, apply_plan
from temperature_subcategory import (
    CALIBRATED_DIGITAL_SUBCATEGORY,
    RTD_SUBCATEGORY,
    resolve_temperature_subcategory,
)


def test_strong_aliases() -> None:
    cases = [
        ("我想要一个标定好的温度传感器", CALIBRATED_DIGITAL_SUBCATEGORY),
        ("我要已经校准好的温度传感器", CALIBRATED_DIGITAL_SUBCATEGORY),
        ("找一个半导体温度传感器", CALIBRATED_DIGITAL_SUBCATEGORY),
        ("给我 TSIC", CALIBRATED_DIGITAL_SUBCATEGORY),
        ("我要 RTD 温度传感器", RTD_SUBCATEGORY),
        ("找 Pt100", RTD_SUBCATEGORY),
        ("找 PT1000", RTD_SUBCATEGORY),
        ("我要铂电阻温度传感器", RTD_SUBCATEGORY),
        ("我要热电阻温度传感器", RTD_SUBCATEGORY),
        ("找 Ni100", RTD_SUBCATEGORY),
        ("找 Ni1000", RTD_SUBCATEGORY),
        ("platinum resistance sensor", RTD_SUBCATEGORY),
        ("I need a calibrated temperature sensor.", CALIBRATED_DIGITAL_SUBCATEGORY),
        (
            "需要已经校准、数字输出、测量范围包含 -20°C 和 100°C 的温度传感器元件。",
            CALIBRATED_DIGITAL_SUBCATEGORY,
        ),
        (RTD_SUBCATEGORY, RTD_SUBCATEGORY),
        (CALIBRATED_DIGITAL_SUBCATEGORY, CALIBRATED_DIGITAL_SUBCATEGORY),
    ]
    for query, expected in cases:
        result = resolve_temperature_subcategory(query)
        assert result.status == "resolved", query
        assert result.subcategory == expected, query
        assert result.matched_phrases, query


def test_weak_or_absent_evidence_does_not_lock() -> None:
    cases = [
        "我要数字输出的温度传感器",
        "我要高精度温度传感器",
        "我要工作温度范围比较小的温度传感器",
        "我要一个温度传感器",
    ]
    for query in cases:
        result = resolve_temperature_subcategory(query)
        assert result.status == "none", query
        assert result.subcategory is None, query


def test_mixed_technical_requirement_is_not_consumed() -> None:
    query = "我想要一个标定好的温度传感器，最好是 TO92"
    result = resolve_temperature_subcategory(query)
    assert result.subcategory == CALIBRATED_DIGITAL_SUBCATEGORY
    assert "TO92" in query


def test_rtd_with_technical_requirement() -> None:
    query = "我要一个 Pt100，工作温度至少 200°C"
    result = resolve_temperature_subcategory(query)
    assert result.subcategory == RTD_SUBCATEGORY
    assert "200°C" in query


def test_conflict_requires_clarification() -> None:
    result = resolve_temperature_subcategory("我要一个 RTD TSIC 温度传感器")
    assert result.status == "conflict"
    assert result.subcategory is None


def test_explicit_clear() -> None:
    for query in ["不限 subcategory", "TSIC 和 RTD 都可以"]:
        result = resolve_temperature_subcategory(query)
        assert result.status == "clear", query
        assert result.subcategory is None, query


def test_multiturn_state_keeps_and_clears_subcategory() -> None:
    selected = apply_plan(
        QueryState(category="temperature_sensor"),
        QueryPlan(
            category="temperature_sensor",
            subcategory=CALIBRATED_DIGITAL_SUBCATEGORY,
            subcategory_action="replace",
        ),
    )
    kept = apply_plan(selected, QueryPlan(category="temperature_sensor"))
    assert kept.structured_facets["subcategory"] == CALIBRATED_DIGITAL_SUBCATEGORY
    cleared = apply_plan(
        kept,
        QueryPlan(category="temperature_sensor", subcategory_action="clear"),
    )
    assert "subcategory" not in cleared.structured_facets


def test_subcategory_is_a_structured_hard_boundary() -> None:
    manifest, _ = load_index(CONDUCTIVITY_INDEX_DIR)
    all_temperature = _load_products(manifest, "temperature_sensor")
    assert all_temperature
    tsic = filter_products(
        manifest,
        QueryState(
            category="temperature_sensor",
            structured_facets={"subcategory": [CALIBRATED_DIGITAL_SUBCATEGORY]},
        ),
    )
    rtd = filter_products(
        manifest,
        QueryState(category="temperature_sensor", structured_facets={"subcategory": [RTD_SUBCATEGORY]}),
    )
    assert tsic and rtd
    assert all(item["subcategory"] == CALIBRATED_DIGITAL_SUBCATEGORY for item in tsic)
    assert all(item["subcategory"] == RTD_SUBCATEGORY for item in rtd)
    assert not ({item["variant_id"] for item in tsic} & {item["variant_id"] for item in rtd})


def test_known_tsic_query_resolves_subcategory_before_output_filter() -> None:
    result = resolve_temperature_subcategory(
        "帮我找一款 TSic 输出信号为数字信号的温度传感器"
    )
    assert result.subcategory == CALIBRATED_DIGITAL_SUBCATEGORY
