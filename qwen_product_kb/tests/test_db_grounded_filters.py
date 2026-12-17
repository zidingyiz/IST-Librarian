"""Offline contract checks using the active catalog and synthetic request inputs."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import filter_contract
import product_filter_v2 as executor
import query_schema_v2 as schema
import v2_pipeline as pipeline
from catalog_scope import build_scope_state
from query_schema_v2 import FilterGroup, FilterOperation as Op, QueryState

ROOT = Path(__file__).resolve().parents[1]
TEMP = "temperature_sensor"


@pytest.fixture(scope="module")
def manifest():
    return json.loads((ROOT / "data/conductivity_index/manifest.json").read_bytes())


def ids(result):
    return {item["variant_id"] for item in result.products}


def execute(manifest, *filters, family=TEMP, **kwargs):
    return executor.execute_filter_query(manifest, QueryState(category=family, filters=list(filters), **kwargs))


def test_case_alias_hits_and_vertical_dimensions_remain_distinct(manifest):
    lower = execute(manifest, Op("height", "<=", 0.601, "mm"))
    upper = execute(manifest, Op("HEIGHT", "<=", 0.601, "mm"))
    substrate = execute(manifest, Op("substrate_height", "<=", 0.601, "mm"))
    assert lower.status == upper.status == substrate.status == "OK"
    assert upper.state.filters[0].field == "height"
    assert ids(lower) == ids(upper) and ids(lower) != ids(substrate)


def test_units_convert_and_do_not_guess(manifest):
    mm = execute(manifest, Op("height", "<=", 0.6, "mm"))
    cm = execute(manifest, Op("height", "<=", 0.06, "cm"))
    wrong = execute(manifest, Op("height", "<=", 0.6, "V"))
    assert mm.status == cm.status == "OK"
    assert ids(mm) == ids(cm) and ids(mm)
    assert wrong.rejected[0]["reason"] == "INVALID_UNIT"


def test_unknown_predicate_does_not_reach_matching(manifest, monkeypatch):
    def never_match(*args):
        pytest.fail("Rejected condition reached predicate generation")

    monkeypatch.setattr(executor, "_matches", never_match)
    bad = Op("ceramic_thickness_mock", "=", 0.4, "mm", source_text="瓷片0.4")
    outcome = execute(manifest, bad)
    assert outcome.status == "INVALID_FILTER_UPDATE"
    assert outcome.rejected == [{
        "reason": "UNKNOWN_FIELD", "operation": bad.to_dict(), "executed": False,
        "scope": {"category": TEMP},
    }]
    with pytest.raises(executor.InvalidFilterQuery):
        executor.filter_products(manifest, QueryState(category=TEMP, filters=[bad]))


def test_mixed_conditions_execute_only_independent_legal_conditions(manifest):
    valid = Op("height", "<=", 0.601, "mm")
    invalid = Op("fake_thickness", "=", 0.4, "mm")
    mixed = execute(manifest, valid, invalid)
    assert mixed.status == "PARTIAL_FILTER_UPDATE"
    assert ids(mixed) == ids(execute(manifest, valid))
    assert mixed.state.filters == [valid]
    group = FilterGroup("g", [valid, invalid])
    rejected = execute(manifest, filter_groups=[group])
    assert rejected.status == "INVALID_FILTER_UPDATE"
    assert rejected.rejected[0]["group"]["group_id"] == "g"


def test_legal_threshold_and_zero_intersections(manifest):
    new_threshold = execute(manifest, Op("height", "<=", 0.601, "mm"))
    actual_zero = execute(manifest, Op("height", "=", 987654321, "mm"))
    intersection = execute(manifest, Op("height", "<=", 0.601, "mm"), Op("height", ">=", 1, "mm"))
    assert new_threshold.status == actual_zero.status == intersection.status == "OK"
    assert ids(new_threshold) and not ids(actual_zero) and not ids(intersection)


@pytest.mark.parametrize(
    "operation,reason",
    [
        (Op("height", "<=", {"number": 1}, "mm"), "INVALID_TYPE"),
        (Op("height", "explode", 1, "mm"), "INVALID_OPERATOR"),
        (Op("height", "<=", 1, "parsec"), "INVALID_UNIT"),
        (Op("sensor_technology", "=", "invented_enum_value"), "UNKNOWN_ENUM"),
        (Op("operating_temperature_range", "covers", [20, -80], "°C"), "INVALID_TYPE"),
    ],
)
def test_invalid_operands(manifest, operation, reason):
    result = execute(manifest, operation)
    assert result.status == "INVALID_FILTER_UPDATE"
    assert result.rejected[0]["reason"] == reason


def test_scope_and_history_are_validated(manifest):
    scope = build_scope_state("液体流量传感器模块", "flow_sensor")
    result = execute(manifest, family="flow_sensor", scope_state=scope)
    assert result.status == "OK" and result.products
    assert {p["measurement_medium"] for p in result.products} == {"liquid"}
    assert {p["subcategory"] for p in result.products} == {"Flow Sensor Modules"}
    historical = execute(manifest, Op("substrate_height", "=", 0.6, "mm"), family="flow_sensor")
    assert historical.rejected[0]["reason"] == "OUT_OF_SCOPE"


def test_supported_catalog_excludes_new_unreviewed_data(manifest, monkeypatch):
    products = executor._load_products(manifest, TEMP)
    products[0]["facts"] = [*products[0]["facts"], {"parameter": "Unreviewed Field", "value": 12}]
    monkeypatch.setattr(executor, "_load_products", lambda *_: products)
    assert "unreviewed_field" not in schema.build_field_registry(manifest, TEMP)
    assert execute(manifest, Op("unreviewed_field", "=", 12)).status == "INVALID_FILTER_UPDATE"


def test_catalog_failure_blocks_all_predicates(manifest, monkeypatch, tmp_path):
    monkeypatch.setattr(filter_contract, "CAPABILITIES", tmp_path / "missing.json")
    assert execute(manifest, Op("height", "=", 0.6, "mm")).status == "FILTER_EXECUTION_UNAVAILABLE"
    assert execute({}, Op("height", "=", 0.6, "mm")).status == "FILTER_EXECUTION_UNAVAILABLE"


def test_ui_value_uses_same_catalog_and_resolution(manifest):
    state = QueryState(category=TEMP)
    products = executor.load_scope_products(manifest, TEMP, {})
    registry = schema.build_field_registry(manifest, TEMP)
    options = executor.additional_filter_options(products, state, catalog=registry)
    assert options
    assert len({option["field"] for option in options}) == len(options)
    for option in options:
        value = option["values"][0]
        item = Op(option["field"], "=", value["raw_value"], value["unit"])
        payload = {"operations": [item.to_dict()]}
        plan = schema.normalize_plan(payload, registry, planner_category=TEMP)
        assert plan.operations
        assert ids(execute(manifest, item)) == ids(execute(manifest, plan.operations[0]))


def test_answer_sees_only_executed_conditions(monkeypatch, manifest):
    bad = Op("fake_thickness", "=", 0.4, "mm", source_text="瓷片0.4")
    valid = Op("height", "<=", 0.601, "mm")
    observed = []

    def retrieval(question, category, *args, **kwargs):
        assert question == "瓷片0.4，高度不超过0.601 mm"
        return [], []

    def answer(question, state, products, hits, *args, **kwargs):
        observed.extend(products)
        assert state.filters == [valid]
        assert any("未执行" in warning for warning in state.compatibility_warnings)
        return "候选"

    monkeypatch.setattr(pipeline, "retrieve_balanced_context", retrieval)
    monkeypatch.setattr(pipeline, "answer_v2", answer)
    query = "瓷片0.4，高度不超过0.601 mm"
    settings = SimpleNamespace(top_k=3)
    text, _, metadata = pipeline.run_v2_state(query, QueryState(category=TEMP, filters=[valid, bad]),
                                               manifest, None, settings)
    assert "候选仅满足已执行条件" in text
    assert metadata["unresolved_filters"][0]["operation"]["source_text"] == "瓷片0.4"
    assert {p["variant_id"] for p in observed} == ids(execute(manifest, valid))
    _, hits, metadata = pipeline.run_v2_state(query, QueryState(category=TEMP, filters=[bad]),
                                               manifest, None, settings)
    assert metadata["status"] == "INVALID_FILTER_UPDATE" and hits == []


class FakePlanner:
    planner_model = "offline"

    def __init__(self, content):
        self.chat = self.completions = self
        self.content = content

    def client(self):
        return self

    def create(self, **kwargs):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.content))])


def test_planner_malformed_or_unresolved_preserves_prior_filters(manifest):
    previous = QueryState(category=TEMP, filters=[Op("height", "<=", 0.601, "mm")])
    for content in ('{"operations":', '{"operations": {"field": "height"}}',
                    '{"operations":[],"unresolved_requirements":["瓷片0.4"]}'):
        plan = schema.plan_query("瓷片0.4", previous, FakePlanner(content), manifest, resolved_category=TEMP)
        after = schema.apply_plan(previous, plan)
        assert after.filters == previous.filters
        assert plan.raw["operation_validation"]["status"] == "rejected"
        assert plan.raw["operation_validation"]["errors"][0]["source_text"] == "瓷片0.4"


def test_iec_special_matching_is_preserved(manifest):
    variants = [
        ids(execute(manifest, Op("tolerance_class", "=", code)))
        for code in ("IEC60751 F0.15", "iec\u00a060751 F0.15", "F0.15")
    ]
    assert variants[0] and variants[0] == variants[1] == variants[2]


def test_storage_temperature_input_alias_is_humidity_specific(manifest):
    humidity = "humidity_sensor"
    original = execute(manifest, Op("storagetemperature_range", "covers", [-10, 20], "°C"), family=humidity)
    alias = execute(manifest, Op("Storage Temperature Range", "covers", [-10, 20], "°C"), family=humidity)
    temperature = execute(manifest, Op("Storage Temperature Range", "covers", [-10, 20], "°C"))
    assert alias.status == temperature.status == "OK"
    assert ids(alias) == ids(original) and ids(alias)
    assert alias.state.filters[0].field == "storagetemperature_range"
    assert temperature.state.filters[0].field == "storage_temperature_range"
    assert "storage_conditions" in alias.catalog
    assert "storage_temperature_range" not in alias.catalog


def test_alias_value_conflict_is_not_resolved_by_record_order(manifest, monkeypatch):
    products = executor._load_products(manifest, TEMP)
    products[0]["facts"] = [*products[0]["facts"],
                            {"parameter": "Length", "value": 1, "unit": "mm"},
                            {"parameter": "length", "value": 2, "unit": "mm"}]
    monkeypatch.setattr(executor, "_load_products", lambda *_: products)
    rejected = execute(manifest, Op("length", "=", 1, "mm"))
    assert rejected.rejected[0]["reason"] == "ALIAS_DATA_CONFLICT"
    assert "length" not in schema.build_field_registry(manifest, TEMP)
    assert [fact["value"] for fact in products[0]["facts"][-2:]] == [1, 2]
