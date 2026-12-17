"""Phase 1B RTD TCR mapping and capability behavior on local data."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

import product_filter_v2 as executor
from filter_contract import catalog_for_products
from query_schema_v2 import (
    FilterGroup, FilterOperation, QueryState, build_field_registry, normalize_plan,
)

MANIFEST = Path(__file__).resolve().parents[1] / "data/conductivity_index/manifest.json"
TEMP = "temperature_sensor"
RTD = "RTD: Temperature sensor components"
ALIAS_NAMES = {"Temperature Coefficient", "Temperature Coefficient (TCR)"}
TARGET = "temperature_coefficient"
OLD = "temperature_coefficient_tcr"


@pytest.fixture(scope="module")
def manifest():
    return json.loads(MANIFEST.read_bytes())


def operation(field, op="=", value=3850):
    return FilterOperation(field, op, value, "ppm/K")


def ids(result):
    return {p["variant_id"] for p in result.products}


def test_alias_replays_against_independent_fact_oracle(manifest):
    products = executor._load_products(manifest, TEMP)
    raw_expected = set()
    for product in products:
        actual = [f for f in product["facts"] if f.get("parameter") in ALIAS_NAMES and
                  f.get("unit") == "ppm/K" and str(f.get("value")).isdigit()]
        at_variant = [f for f in actual if f.get("entity_type") == "variant"]
        if product["subcategory"] == RTD and {int(f["value"]) for f in (at_variant or actual)} == {3850}:
            raw_expected.add(product["variant_id"])
    assert len(raw_expected) == 768
    assert not {"T_V880", "T_V881"} & raw_expected
    facets = {"subcategory": [RTD]}
    registry = build_field_registry(manifest, TEMP, facets)
    assert TARGET in registry and OLD not in registry and "tcr_variant" in registry
    for spelling in (TARGET, OLD, *sorted(ALIAS_NAMES)):
        requested = operation(spelling)
        state = QueryState(category=TEMP, filters=[requested], structured_facets=facets)
        result = executor.execute_filter_query(manifest, state)
        assert result.status == "OK" and result.state.filters[0].field == TARGET
        assert ids(result) == raw_expected and len(result.products) == len(raw_expected)
        plan = normalize_plan({"operations": [requested.to_dict()]}, registry, planner_category=TEMP)
        assert plan.operations[0].field == TARGET
        for product in result.products:
            facts = executor.field_facts(product, TARGET)
            assert facts and all(fact in product["facts"] for fact in facts)
            assert all(fact["source_document_id"] for fact in facts)
    options = executor.additional_filter_options(products, QueryState(category=TEMP), catalog=registry)
    assert OLD not in {option["field"] for option in options}


def test_or_and_and_scope_do_not_mix_independent_properties(manifest):
    high = operation(TARGET, "=", 6370)
    common = operation(OLD)
    one = executor.execute_filter_query(manifest, QueryState(category=TEMP, filters=[high]))
    two = executor.execute_filter_query(manifest, QueryState(category=TEMP, filters=[common]))
    alternatives = executor.execute_filter_query(
        manifest, QueryState(category=TEMP, filter_groups=[FilterGroup("tcr", [high, common])])
    )
    intersection = executor.execute_filter_query(
        manifest, QueryState(category=TEMP, filters=[high, common])
    )
    assert alternatives.status == intersection.status == "OK"
    assert ids(alternatives) == ids(one) | ids(two)
    assert ids(intersection) == ids(one) & ids(two)
    for scope in (
        QueryState(category=TEMP, structured_facets={
            "subcategory": ["Calibrated Digital Temperature Sensors Components"]}, filters=[common]),
        QueryState(category="flow_sensor", filters=[common]),
    ):
        result = executor.execute_filter_query(manifest, scope)
        assert result.status == "INVALID_FILTER_UPDATE"
    flow = executor.execute_filter_query(manifest, QueryState(category="flow_sensor", filters=[operation(TARGET)]))
    assert flow.status == "OK" and ids(flow)
    assert all(p["category"] == "flow_sensor" for p in flow.products)


def test_material_curve_conflict_is_rejected_without_overwriting(manifest, monkeypatch):
    products = executor._load_products(manifest, TEMP)
    sample = next(p for p in products if any(f.get("parameter") == "Temperature Coefficient (TCR)" for f in p["facts"]))
    sample["facts"].append({"parameter": "Temperature Coefficient", "value": "4800",
                            "unit": "ppm/K", "sub_parameter": "Different measured curve"})
    original_facts = deepcopy(sample["facts"])
    monkeypatch.setattr(executor, "_load_products", lambda *_: products)
    result = executor.execute_filter_query(manifest, QueryState(category=TEMP, filters=[operation(TARGET)]))
    assert result.status == "INVALID_FILTER_UPDATE"
    assert result.rejected[0]["reason"] == "ALIAS_DATA_CONFLICT"
    assert sample["facts"] == original_facts


def test_registry_capability_policy_with_isolated_observations(manifest):
    p = deepcopy(executor._load_products(manifest, TEMP)[0])
    p["facts"] = [
        {"parameter": "Unreviewed Numeric", "value": 2, "unit": "mm"},
        {"parameter": "Height", "value": None, "unit": "mm"},
        {"parameter": "Width", "value": "unrecognized format", "unit": "mm"},
        {"parameter": "Measurement Accuracy", "value": 5, "unit": "mm"},
    ]
    registry = catalog_for_products([p], TEMP)
    assert "unreviewed_numeric" not in registry and "height" not in registry
    assert "measurement_accuracy" not in registry
    assert registry["width"]["kind"] == "text"
    assert "<=" not in registry["width"]["operators"]


@pytest.mark.parametrize("operator", ["<=", "!=", "max<="])
def test_numeric_condition_respects_variant_inheritance_and_missing_data(manifest, operator):
    products = executor._load_products(manifest, TEMP)
    expected = set()
    for product in products:
        if product["subcategory"] != RTD:
            continue
        scalar_facts = [f for f in product["facts"] if f.get("parameter") in ALIAS_NAMES and
                        f.get("unit") == "ppm/K" and str(f.get("value")).isdigit()]
        variant_values = {int(f["value"]) for f in scalar_facts if f.get("entity_type") == "variant"}
        values = variant_values or {int(f["value"]) for f in scalar_facts}
        if len(values) == 1:
            value = values.pop()
            matches = value != 5000 if operator == "!=" else value <= 5000
            if matches:
                expected.add(product["variant_id"])
    result = executor.execute_filter_query(manifest, QueryState(category=TEMP, filters=[operation(OLD, operator, 5000)]))
    assert result.status == "OK" and ids(result) == expected
    # A generic Nickel curve must not override the Variant's decoded coefficient.
    assert ("T_V364" in expected) == (operator != "!=")
