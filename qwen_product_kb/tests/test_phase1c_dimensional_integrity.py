"""Regression witnesses for fact-local dimensions, operating conditions and scope."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import v2_pipeline
from conditional_filter import outcome_for_facts
from product_filter_v2 import execute_filter_query, matching_manifest_hits, render_filter_evidence
from query_schema_v2 import FilterGroup, FilterOperation, QueryState

P = Path(__file__).resolve().parents[1] / "data/conductivity_index/manifest.json"
FLOW = "flow_sensor"
HUMIDITY = "humidity_sensor"


@pytest.fixture(scope="module")
def manifest():
    return json.loads(P.read_bytes())


def op(field, operator, value, unit=None, text=""):
    return FilterOperation(field, operator, value, unit, source_text=text)


def run(manifest, family, operation, **facets):
    return execute_filter_query(manifest, QueryState(category=family, filters=[operation], structured_facets=facets))


def ids(result):
    return {product["variant_id"] for product in result.products}


def test_original_dfdp_flow_and_differential_pressure_are_not_interchangeable(manifest):
    field = "operating_measuring_range"
    valid = run(manifest, FLOW, op(field, "covers", [0, 10], "ml/min"))
    assert valid.status == "OK" and "VF029" in ids(valid)
    pressure = run(manifest, FLOW, op(field, "max>=", 5, "Pa"))
    assert pressure.status == "INVALID_FILTER_UPDATE" and pressure.rejected[0]["reason"] == "INVALID_UNIT"
    assert "VF029" not in ids(run(manifest, FLOW, op(field, "max>=", 11, "ml/min")))


def test_verified_flow_modes_and_tube_condition(manifest):
    field = "operating_measurement_range"
    bridge = run(manifest, FLOW, op(field, "max>=", 120, "ml/min", "full bridge 120 ml/min"),
                 measurement_medium="gas")
    assert bridge.status == "OK" and not ids(bridge)
    cta = run(manifest, FLOW, op(field, "covers", [0, 0.6], "L/min", "CTA 0.6 L/min"), measurement_medium="gas")
    cta_ml = run(manifest, FLOW, op(field, "covers", [0, 600], "ml/min", "CTA 600 ml/min"), measurement_medium="gas")
    assert ids(cta) == ids(cta_ml) == {"VF006", "VF007", "VF008"}
    with_tube = run(manifest, FLOW, op(field, "covers", [0, 600], "ml/min", "CTA 600 ml/min tube ID 1 mm"),
                    measurement_medium="gas")
    assert ids(with_tube) == {"VF001", "VF002"}
    velocity = run(manifest, FLOW, op(field, "covers", [0, 0.6], "L/min", "half bridge"), measurement_medium="gas")
    assert not ids(velocity)


def test_flow_variant_range_overrides_inherited_model_range(manifest):
    operation = op("operating_measurement_range", "covers", [-100, 100], "sccm")
    result = run(manifest, FLOW, operation)
    assert "VF015" in ids(result)
    assert "VF017" not in ids(result) and "VF017" not in result.unverified_product_ids
    wrong = run(manifest, FLOW, op("operating_measurement_range", "covers", [-100, 100], "ml/min"))
    assert not {"VF015", "VF016", "VF017"} & ids(wrong)
    facts = next(p for p in result.products if p["variant_id"] == "VF015")["facts"]
    fact = next(f for f in facts if f.get("spec_id") == "FSYNC_S0143")
    assert fact["unit"] == "sccm" and fact["recorded_unit"] == "ml/min"
    product = next(p for p in result.products if p["variant_id"] == "VF015")
    assert "[-1000,1000] sccm" in render_filter_evidence(product, result.state)
    hit = matching_manifest_hits(manifest, [product])[0]
    assert "Operating Measurement Range: [-200,200] sccm" in hit["text"]
    assert "Operating Measurement Range: [-200,200] ml/min" not in hit["text"]


def test_gas_velocity_and_water_mass_flow_remain_separate(manifest):
    gas = run(manifest, FLOW, op("operating_measuring_range", "covers", [0, 100], "m/s"),
              measurement_medium="gas", subcategory="Flow Sensor Components")
    assert ids(gas) == {"VF030", "VF031"}
    water = run(manifest, FLOW, op("operating_measurement_range", "covers", [1, 20], "kg/h", "去离子水"),
                measurement_medium="liquid")
    assert {"VF009", "VF010"} <= ids(water)
    unspecified = run(manifest, FLOW, op("operating_measurement_range", "covers", [1, 20], "kg/h"),
                      measurement_medium="liquid")
    assert ids(water).isdisjoint(ids(unspecified))
    unknown = run(manifest, FLOW, op("operating_measuring_range", "covers", [0, 10], "ml/min"),
                  measurement_medium="unknown")
    assert unknown.status == "FILTER_EXECUTION_UNAVAILABLE"


@pytest.mark.parametrize("unit", ["Pa", "kg/h", "m/s"])
def test_synthetic_sibling_endpoint_cannot_be_reused(unit):
    fact = dict(value="[0,600] mL/min")
    assert outcome_for_facts([fact], op("operating_measurement_range", "covers", [0, 0.6], "L/min"), "flow") is True
    assert outcome_for_facts([fact], op("operating_measurement_range", "max>=", 1, unit), "flow") is None


def test_humidity_current_uses_frequency_mode_and_upper_bound(manifest):
    active = run(manifest, HUMIDITY, op("current_consumption_nominal", "<", 5, "µA", "工作电流 <5 µA at 1 Hz"))
    assert not ids(active) and "VH021" in active.unverified_product_ids
    sleep = run(manifest, HUMIDITY, op("current_consumption_sleep", "<", 0.005, "mA"))
    assert ids(sleep) == {"VH032", "VH021", "VH022", "VH029", "VH023"}
    assert not ids(run(manifest, HUMIDITY, op("current_consumption_sleep", ">=", 0.5, "µA")))
    demand = run(manifest, HUMIDITY, op("current_consumption", "<=", 80, "µA", "工作电流 <=80 µA at 10 Hz"))
    assert ids(demand) == {"VH019"} and "VH020" in demand.unverified_product_ids
    no_mode = run(manifest, HUMIDITY, op("current_consumption", "<=", 5, "mA"))
    assert no_mode.rejected[0]["reason"] == "CURRENT_MODE_REQUIRED"
    voltage = run(manifest, HUMIDITY, op("current_consumption_nominal", "<", 30, "µA", "工作电流 at 5V and 1 Hz"))
    assert voltage.rejected[0]["reason"] == "UNSUPPORTED_OPERATING_CONDITION"
    maximum = run(manifest, HUMIDITY, op("current_consumption_nominal", "<", 30, "µA", "最大工作电流 <30 µA at 1 Hz"))
    assert maximum.rejected[0]["reason"] == "UNSUPPORTED_OPERATING_CONDITION"


def test_humidity_resolution_and_annual_drift_require_correct_quantity(manifest):
    for field in ("resolution", "long_term_drift"):
        missing = run(manifest, HUMIDITY, op(field, "<=", 0.02))
        assert missing.rejected[0]["reason"] == "MEASUREMENT_UNIT_REQUIRED"
    temp = run(manifest, HUMIDITY, op("resolution", "<=", 0.02, "°C"))
    rh = run(manifest, HUMIDITY, op("resolution", "<=", 0.02, "% RH"))
    assert "VH018" in ids(temp) and not ids(rh)
    contradictory = run(manifest, HUMIDITY, op("resolution", "<=", 0.02, "°C", "湿度分辨率 <=0.02 °C"))
    assert contradictory.rejected[0]["reason"] == "MEASUREMENT_OBJECT_CONFLICT"
    operating = run(manifest, HUMIDITY, op("resolution", "<=", 0.02, "°C", "temperature resolution at 25 °C"))
    assert operating.rejected[0]["reason"] == "UNSUPPORTED_OPERATING_CONDITION"
    drift = run(manifest, HUMIDITY, op("long_term_drift", "<", 0.5, "% RH/a"))
    assert "VH018" in ids(drift) and drift.status == "OK"
    bad_period = run(manifest, HUMIDITY, op("long_term_drift", "<", 0.5, "% RH/month"))
    assert bad_period.rejected[0]["reason"] == "INVALID_UNIT"
    inherited = [
        {"entity_type": "model", "unit": "% RH", "value": "0.03"},
        {"entity_type": "variant", "unit": "% RH", "value": "0.05"},
        {"entity_type": "variant", "unit": "°C", "value": "0.015"},
    ]
    assert outcome_for_facts(inherited, op("resolution", "<=", 0.04, "% RH"), "humidity_measurement") is False


def test_historical_groups_and_answer_distinguish_unverified(manifest, monkeypatch):
    unsupported = op("resolution", "<=", 0.02)
    valid = op("resolution", "<=", 0.02, "°C")
    previous = QueryState(category=HUMIDITY, filter_groups=[FilterGroup("options", [valid, unsupported])])
    result = execute_filter_query(manifest, previous)
    assert result.status == "INVALID_FILTER_UPDATE" and not result.products
    assert previous.filter_groups[0].conditions == [valid, unsupported]
    calls = []
    monkeypatch.setattr(v2_pipeline, "retrieve_balanced_context",
                        lambda *a, **kw: (calls.append(kw["candidates"]) or [], []))
    monkeypatch.setattr(v2_pipeline, "answer_v2", lambda *a, **kw: "目前没有已证实候选")
    state = QueryState(category=HUMIDITY, filters=[op("current_consumption_sleep", ">=", 0.5, "µA")])
    answer, _, meta = v2_pipeline.run_v2_state("休眠", state, manifest, None, SimpleNamespace(top_k=3))
    assert calls == [[]] and "规格证据不足" in answer and meta["unverified_product_ids"]
