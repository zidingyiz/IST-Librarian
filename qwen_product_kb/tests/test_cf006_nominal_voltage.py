"""Check the restored FS5 and Real Probe nominal-voltage specifications."""

import json
from copy import deepcopy
from pathlib import Path

from filter_contract import attach_fact_aliases, catalog_for_products
from product_filter_v2 import _load_products, additional_filter_options, execute_filter_query, field_facts
from query_schema_v2 import FilterOperation, QueryState, build_field_registry, normalize_plan

MANIFEST = Path(__file__).resolve().parents[1] / "data/conductivity_index/manifest.json"
FAMILY = "flow_sensor"
CANONICAL = "nominal_voltage_range"
LEGACY = "voltage_range_nominal"


def run(manifest, field, operator, value, subcategory=None, medium="gas"):
    facets = {"measurement_medium": medium}
    if subcategory:
        facets["subcategory"] = subcategory
    operation = FilterOperation(field, operator, value, "V")
    return execute_filter_query(manifest, QueryState(category=FAMILY, filters=[operation], structured_facets=facets))


def variant_ids(result):
    return {item["variant_id"] for item in result.products}


def test_nominal_voltage_union_and_legacy_alias():
    manifest = json.loads(MANIFEST.read_bytes())
    products = _load_products(manifest, FAMILY)
    # Independent oracle uses the two documented source rows and preserves Model inheritance.
    expected = {p["variant_id"] for p in products for f in p["facts"]
                if p["measurement_medium"] == "gas" and f.get("spec_id") in {"FSYNC_S0289", "FSYNC_S0324"}
                and json.loads(f["value"]) == [2, 5]}
    assert expected == {"VF030", "VF031", "VF034"}
    for field in (CANONICAL, LEGACY, "Nominal Voltage Range", "Voltage range (nominal)"):
        outcome = run(manifest, field, "covers", [2, 5])
        assert outcome.status == "OK" and variant_ids(outcome) == expected
        assert len(outcome.products) == len(expected) and outcome.state.filters[0].field == CANONICAL
        assert {f["source_document_id"] for p in outcome.products for f in field_facts(p, CANONICAL)} == {"CF_D004", "CF_D006"}
    assert variant_ids(run(manifest, LEGACY, "max>=", 5)) == expected
    assert not variant_ids(run(manifest, LEGACY, "max>=", 6))
    assert variant_ids(run(manifest, LEGACY, "covers", [2, 5], "Flow Sensor Components")) == {"VF030", "VF031"}
    assert variant_ids(run(manifest, LEGACY, "covers", [2, 5], "Flow Evaluation Kits")) == {"VF034"}
    assert not variant_ids(run(manifest, LEGACY, "covers", [2, 5], medium="liquid"))
    assert variant_ids(run(manifest, "maximum_heater_voltage", "=", 3)) == expected
    assert not variant_ids(run(manifest, "maximum_heater_voltage", "=", 5))

    for subcategory in ("Flow Sensor Components", "Flow Evaluation Kits"):
        facets = {"subcategory": subcategory, "measurement_medium": "gas"}
        catalog = build_field_registry(manifest, FAMILY, facets)
        plan = normalize_plan({"operations": [FilterOperation(LEGACY, "covers", [2, 5], "V").to_dict()]},
                              catalog, planner_category=FAMILY)
        assert plan.operations[0].field == CANONICAL and LEGACY not in catalog
    unfiltered = execute_filter_query(manifest, QueryState(category=FAMILY))
    ui = additional_filter_options(unfiltered.scope_products, unfiltered.state, catalog=unfiltered.catalog)
    assert LEGACY not in {item["field"] for item in ui}


def test_future_unverified_fact_is_not_promoted():
    manifest = json.loads(MANIFEST.read_bytes())
    product = deepcopy(next(p for p in _load_products(manifest, FAMILY) if p["variant_id"] == "VF030"))
    product.pop("fact_aliases")
    fact = next(f for f in product["facts"] if f.get("spec_id") == "FSYNC_S0289")
    fact["sub_parameter"] = "Different gas flow conditions"
    attach_fact_aliases([product])
    assert CANONICAL not in catalog_for_products([product], FAMILY)
    assert LEGACY in catalog_for_products([product], FAMILY)
