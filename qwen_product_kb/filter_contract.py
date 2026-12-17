"""Catalog-backed technical field capabilities shared by planning and execution."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

from query_schema_v2 import canonical_field_key

CAPABILITIES = Path(__file__).resolve().parent / "data/filter_field_capabilities.json"
IDENTITY_FIELDS = ("product_name", "model_name", "order_code")
COMPARISONS = frozenset({"<", "<=", ">", ">=", "max>=", "max<=", "min>=", "min<="})
BOOLEAN_VALUES = frozenset({"true", "false", "yes", "no"})
BASE_OPERATORS = frozenset({"=", "!=", "in", "contains"})


class FilterCatalogUnavailable(ValueError):
    """No trusted catalog can be used for the execution request."""


def _read_capabilities() -> dict:
    try:
        config = json.loads(CAPABILITIES.read_text(encoding="utf-8"))
        reviewed = config["reviewed_existing_ids"]
        if not isinstance(reviewed, dict) or any(not isinstance(fields, list) for fields in reviewed.values()):
            raise ValueError("invalid capabilities")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise FilterCatalogUnavailable("FILTER_CATALOG_UNAVAILABLE") from exc
    return config


def known_capability(name: str) -> bool:
    key = canonical_field_key(name)
    config = _read_capabilities()
    return any(key in fields for fields in config["reviewed_existing_ids"].values()) or any(
        key == canonical_field_key(alias)
        for family in config.get("scoped_aliases", {}).values()
        for labels in family.values() for alias in labels
    )


def attach_fact_aliases(products: list[dict]) -> None:
    """Bind approved aliases to derived product views for this load."""
    config = _read_capabilities()
    aliases = config.get("scoped_fact_aliases", {})
    reviewed = config["reviewed_existing_ids"]
    for product in products:
        family = product["category"]
        rules = aliases.get(family, ())
        scoped = {}
        for rule in rules:
            source, target = rule["source_id"], rule["canonical_id"]
            if not {source, target} <= set(reviewed.get(family, ())):
                raise FilterCatalogUnavailable("UNREVIEWED_FACT_ALIAS")
            if product["subcategory"] != rule["subcategory"] or any(
                product.get(key) != value for key, value in rule.get("scope", {}).items()
            ):
                continue
            if rule.get("fact_scope") and not _has_alias_witness(product, rule):
                continue
            if source == target or source in scoped or target in scoped:
                raise FilterCatalogUnavailable("AMBIGUOUS_FACT_ALIAS")
            scoped[source] = rule
        if scoped:
            if scoped.keys() & {rule["canonical_id"] for rule in scoped.values()}:
                raise FilterCatalogUnavailable("CHAINED_FACT_ALIAS")
            product["fact_aliases"] = scoped


def _fact_matches_alias(fact: dict, rule: dict) -> bool:
    from product_filter_v2 import _normalized_unit

    return _normalized_unit(fact.get("unit")) == _normalized_unit(rule["unit"]) and all(
        fact.get(key) == value for key, value in rule.get("fact_scope", {}).items()
    )


def _has_alias_witness(product: dict, rule: dict) -> bool:
    from product_filter_v2 import _fact_name

    approved_fields = {rule["source_id"], rule["canonical_id"]}
    return any(canonical_field_key(_fact_name(fact)) in approved_fields and _fact_matches_alias(fact, rule)
               for fact in product["facts"])


def fact_field_key(product: dict, fact: dict) -> str:
    from product_filter_v2 import _fact_name

    source = canonical_field_key(_fact_name(fact))
    alias = product.get("fact_aliases", {}).get(source)
    if alias and _fact_matches_alias(fact, alias):
        return alias["canonical_id"]
    return source


def _fact_signature(fact: dict) -> tuple:
    from product_filter_v2 import _is_numeric_scalar, _normalized_unit, _unit_info

    value = str(fact.get("value")).strip()
    unit = _normalized_unit(fact.get("unit"))
    unit_info = _unit_info(unit)
    if _is_numeric_scalar(value) and unit_info:
        value = round(float(value) * unit_info[1], 12)
        unit = unit_info[0]
    return value, unit, fact.get("sub_parameter"), fact.get("condition"), fact.get("tolerance")


def catalog_for_products(products: list[dict], category: str | None) -> dict[str, dict]:
    from conditional_filter import measured_units, profile_for
    from product_filter_v2 import _fact_name, _is_numeric_scalar, _ranges

    config = _read_capabilities()
    reviewed = config["reviewed_existing_ids"]
    scoped_aliases = config.get("scoped_aliases", {})
    legacy_ids = defaultdict(set)
    entries = {}
    facts_by_key = defaultdict(list)
    conflicting = set()
    for product in products:
        candidate_facts = defaultdict(list)
        family = product.get("category")
        allowed = reviewed.get(family, ())
        for source, rule in product.get("fact_aliases", {}).items():
            legacy_ids[rule["canonical_id"]].add(source)
        for fact in product["facts"]:
            key = fact_field_key(product, fact)
            if key and key in allowed and key not in IDENTITY_FIELDS:
                facts_by_key[key].append(fact)
                candidate_facts[key].append(fact)
        for key, facts in candidate_facts.items():
            if len(facts) < 2 or key in conflicting:
                continue
            by_spelling = defaultdict(list)
            for fact in facts:
                by_spelling[_fact_name(fact)].append(fact)
            if len(by_spelling) > 1:
                signatures = [{_fact_signature(fact) for fact in records} for records in by_spelling.values()]
                if any(signature != signatures[0] for signature in signatures[1:]):
                    conflicting.add(key)
    for key, facts in facts_by_key.items():
        values = list(dict.fromkeys(str(fact["value"]).strip() for fact in facts
                                    if fact.get("value") is not None and str(fact["value"]).strip()))
        if not values:
            continue
        configured_aliases = scoped_aliases.get(category, {}).get(key, [])
        aliases = sorted({_fact_name(fact) for fact in facts}.union(configured_aliases, legacy_ids[key]))
        label = next(
            (_fact_name(fact) for fact in facts if canonical_field_key(_fact_name(fact)) == key),
            key.replace("_", " ").title(),
        )
        units = list(dict.fromkeys(str(fact["unit"]).strip() for fact in facts if fact.get("unit")))
        profile = profile_for(category, key)
        special_units = measured_units(profile, facts)
        source_units = units
        if special_units is not None:
            units = special_units
        range_values = [value for value in values if _ranges(value)]
        scalar = any(_is_numeric_scalar(value) for value in values)
        measurable_text = bool(units and any(re.match(r"^[<>≤≥±]?\s*[+-]?\d", value) for value in values))
        kind = ("range" if range_values else "number" if scalar or measurable_text
                else "boolean" if {value.casefold() for value in values} <= BOOLEAN_VALUES else "text")
        if key == "tolerance_class":
            kind = "text"
        operators = set(BASE_OPERATORS)
        if kind in {"range", "number"}:
            operators.update(COMPARISONS)
        if kind == "range":
            operators.add("covers")
        if kind == "boolean":
            operators = {"=", "!=", "in"}
        enum = (values if kind in {"text", "boolean"} and 1 < len(values) <= 30
                and all(len(value) <= 60 for value in values) else [])
        entries[key] = dict(
            label=label, aliases=aliases, units=units, examples=values[:3],
            enum_values=enum, kind=kind, operators=sorted(operators), source="product_facts",
            observed_values=frozenset(values), conflicting_alias_records=key in conflicting,
            measurement_profile=profile, literal_source_units=source_units if profile == "current" else [],
        )
    if products:
        for key in IDENTITY_FIELDS:
            entries[key] = dict(label=key, units=[], examples=[], aliases=[], kind="text",
                                operators=sorted(BASE_OPERATORS), source="product_identity")
    if category == "flow_sensor" and products:
        entries["measurement_medium"] = dict(
            label="Measurement medium", description="The gas or liquid that the Flow Sensor measures.",
            units=[], examples=["gas", "liquid"], enum_values=["gas", "liquid"],
            kind="text", operators=["="], source="structured_scope", aliases=["medium", "measured medium"],
        )
        entries.pop("typical_media", None)
    return entries


def resolve_field(raw_name: object, catalog: dict[str, dict]) -> tuple[str | None, str | None]:
    if not isinstance(raw_name, str) or not raw_name.strip():
        return None, "UNKNOWN_FIELD"
    raw_name = raw_name.strip()
    if raw_name in catalog:
        return raw_name, None
    key = canonical_field_key(raw_name)
    matching = {
        field for field, meta in catalog.items()
        if key == field or any(canonical_field_key(alias) == key
                              for alias in [meta.get("label"), *meta.get("aliases", [])])
    }
    if len(matching) == 1:
        return matching.pop(), None
    return None, "AMBIGUOUS_ALIAS" if matching else "UNKNOWN_FIELD"
