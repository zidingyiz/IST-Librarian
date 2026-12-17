"""Deterministic full-catalog filtering for Query Schema V2."""

from __future__ import annotations

import logging
import re
from math import isfinite
from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from collections import Counter

from conditional_filter import (VOLTAGE_FIELDS, condition_error, outcome_for_facts, profile_for,
                                source_verified_flow_facts, verified_rating_context, voltage_context_supported)
from filter_contract import attach_fact_aliases, fact_field_key
from product_catalog import load_family_documents, product_source_paths
from query_schema_v2 import (
    FilterGroup,
    FilterOperation,
    QueryState,
    canonical_field_key,
    field_display_label,
)


LOGGER = logging.getLogger(__name__)


def _fact_name(item: dict) -> str:
    return str(item.get("parameter") or item.get("canonical_parameter") or "").strip()


def _load_products(manifest: dict, category: str | None) -> list[dict]:
    from filter_contract import FilterCatalogUnavailable

    paths = product_source_paths(manifest)
    sources = [entry for entry in manifest.get("sources", []) if entry.get("source_type") == "product_json"]
    expected = {str(entry.get("source_file") or Path(str(entry.get("source_path") or entry.get("source_relative_path") or "")).name):
                entry.get("source_sha256") for entry in sources}
    if not paths or (expected and set(expected) != {path.name for path in paths}):
        raise FilterCatalogUnavailable("FILTER_CATALOG_UNAVAILABLE")
    products = []
    for path in paths:
        for document in load_family_documents(path, expected.get(path.name)):
            family = document.get("family") or {}
            if category and family.get("category") != category:
                continue
            for model in document.get("models") or []:
                common = list(model.get("model_specifications") or [])
                dimensions = list(model.get("model_dimensions") or [])
                for variant in model.get("variants") or []:
                    facts = common + dimensions
                    facts += list(variant.get("variant_specifications") or [])
                    facts += list(variant.get("variant_dimensions") or [])
                    products.append(
                    {
                        "category": family.get("category"),
                        "model_id": model.get("model_id"),
                        "model_name": model.get("model_name"),
                        "variant_id": variant.get("variant_id"),
                        "product_name": variant.get("product_name"),
                        "order_code": str(variant.get("order_code") or ""),
                        "subcategory": (
                            variant.get("effective_subcategory")
                            or variant.get("subcategory")
                            or model.get("subcategory")
                        ),
                        "measurement_medium": (
                            variant.get("effective_measurement_medium")
                            or variant.get("measurement_medium")
                            or model.get("measurement_medium")
                        ),
                        "source": path.name,
                        "facts": source_verified_flow_facts(facts) if family.get("category") == "flow_sensor" else facts,
                    }
                    )
            for product in document.get("unclassified_products") or []:
                products.append(
                {
                    "category": family.get("category"),
                    "model_id": "",
                    "model_name": "",
                    "variant_id": product.get("variant_id"),
                    "product_name": product.get("product_name"),
                    "order_code": str(product.get("order_code") or ""),
                    "subcategory": product.get("subcategory"),
                    "measurement_medium": product.get("measurement_medium"),
                    "source": path.name,
                    "facts": list(product.get("technical_specifications") or [])
                    + list(product.get("dimensions") or []),
                }
                )
    attach_fact_aliases(products)
    return products


def _numbers(value: object) -> list[float]:
    return [float(x) for x in re.findall(r"[-+]?\d+(?:\.\d+)?", str(value))]


def _normalized_text(value: object) -> str:
    return " ".join(str(value).strip().casefold().split())


def _is_numeric_scalar(value: object) -> bool:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return True
    return bool(re.fullmatch(r"\s*[-+]?\d+(?:\.\d+)?\s*", str(value)))


def _normalized_unit(value: object) -> str:
    return (
        str(value or "").strip().casefold().replace("℃", "°c")
        .replace("μ", "µ").replace("ω", "Ω").replace(" ", "")
    )


UNIT_SCALE = {
    "mm": ("length", 1.0), "cm": ("length", 10.0), "m": ("length", 1000.0),
    "ms": ("time", 0.001), "s": ("time", 1.0), "min": ("time", 60.0),
    "µa": ("current", 0.001), "ua": ("current", 0.001),
    "ma": ("current", 1.0), "a": ("current", 1000.0),
    "mv": ("voltage", 0.001), "v": ("voltage", 1.0),
    "pa": ("pressure", 0.00001), "kpa": ("pressure", 0.01), "bar": ("pressure", 1.0),
    "Ω": ("resistance", 1.0), "kΩ": ("resistance", 1000.0),
    "m/s": ("velocity", 1.0), "km/h": ("velocity", 1 / 3.6),
    "ml/min": ("volume_flow", 0.001), "l/min": ("volume_flow", 1.0),
    "°c": ("temperature", 1.0), "k": ("temperature_delta", 1.0),
    "%": ("percent", 1.0), "%f.s.": ("percent_fs", 1.0),
}


def _unit_info(value: object) -> tuple[str, float] | None:
    return UNIT_SCALE.get(_normalized_unit(value))


def _unit_compatible(fact: dict, operation: FilterOperation) -> bool:
    requested = _normalized_unit(operation.unit)
    if not requested:
        return True
    declared = _normalized_unit(fact.get("unit"))
    if declared:
        if declared == requested:
            return True
        left, right = _unit_info(declared), _unit_info(requested)
        return bool(left and right and left[0] == right[0])
    raw = _normalized_unit(fact.get("value"))
    known_units = ("m/s", "ml/min", "l/min", "kg/h", "°c", "mm", "%", "ma", "v")
    embedded = [unit for unit in known_units if unit in raw]
    return not embedded or requested in embedded


def _ranges(value: object, requested_unit: str | None = None) -> list[tuple[float, float]]:
    text = str(value)
    requested = _normalized_unit(requested_unit)
    ranges: list[tuple[float, float]] = []
    # Explicit bracket ranges, used by most normalized JSON facts.
    for left, right in re.findall(
        r"\[\s*([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)\s*\]",
        text,
    ):
        ranges.append((float(left), float(right)))
    # Composite source values may contain ranges with different units.
    for left, right, unit in re.findall(
        r"([-+]?\d+(?:\.\d+)?)\s*[–—-]\s*([-+]?\d+(?:\.\d+)?)\s*"
        r"(m/s|ml/min|L/min|kg/h|°C|℃|mm|%)",
        text,
        re.IGNORECASE,
    ):
        if not requested or _normalized_unit(unit) == requested:
            ranges.append((float(left), float(right)))
    return list(dict.fromkeys(ranges))


def _operating_range_values(facts: list[dict]) -> list[dict]:
    """Select one provable temperature range at the most specific source level.

    An explicit but invalid/conflicting variant spec must not fall back to a
    model's broader capabilities. Duplicate statements of one range are fine.
    """
    variant = [f for f in facts if f.get("entity_type") == "variant"]
    selected = variant or [f for f in facts if f.get("entity_type") == "model"]
    bounds = set()
    for fact in selected:
        if (_normalized_unit(fact.get("unit")) or "°c") != "°c":
            return []
        ranges = _ranges(fact.get("value"), "°C")
        if len(ranges) != 1:
            return []
        lo, hi = ranges[0]
        if not (isfinite(lo) and isfinite(hi) and lo <= hi):
            return []
        bounds.add((lo, hi))
    return selected if len(bounds) == 1 else []


def _values(product: dict, field: str) -> list[dict]:
    if field in {"order_code", "product_name", "model_name"}:
        return [{"value": product.get(field), "unit": None, "parameter": field}]
    values = [
        item
        for item in product["facts"]
        if fact_field_key(product, item) == field
    ]
    if product.get("category") == "temperature_sensor" and field == "operating_temperature_range":
        return _operating_range_values(values)
    return values


def _compare_scalar(
    actual: object,
    operator: str,
    expected: object,
    actual_unit: object = None,
    expected_unit: object = None,
) -> bool:
    if isinstance(expected, bool):
        key = _normalized_text(actual)
        if key not in {"true", "yes", "false", "no"}:
            return False
        equal = (key in {"true", "yes"}) == expected
        return equal if operator == "=" else not equal if operator == "!=" else False
    if operator == "in":
        expected_values = expected if isinstance(expected, (list, tuple, set)) else [expected]
        return any(
            _compare_scalar(actual, "=", item, actual_unit, expected_unit)
            for item in expected_values
        )

    if operator in {"=", "!="} and not (
        _is_numeric_scalar(actual) and _is_numeric_scalar(expected)
    ):
        equal = _normalized_text(actual) == _normalized_text(expected)
        return equal if operator == "=" else not equal

    actual_numbers, expected_numbers = _numbers(actual), _numbers(expected)
    if actual_numbers and expected_numbers:
        left, right = actual_numbers[0], expected_numbers[0]
        actual_info, expected_info = _unit_info(actual_unit), _unit_info(expected_unit)
        if actual_info and expected_info and actual_info[0] == expected_info[0]:
            left *= actual_info[1]
            right *= expected_info[1]
        return {
            "<": left < right,
            "<=": left <= right,
            ">": left > right,
            ">=": left >= right,
            "=": left == right,
            "!=": left != right,
        }.get(operator, False)
    left, right = _normalized_text(actual), _normalized_text(expected)
    if operator == "=":
        return left == right
    if operator == "!=":
        return left != right
    return False


def _numeric_aliased_facts(values: list[dict], operation: FilterOperation) -> list[dict]:
    """Use a comparable Variant coefficient before a generic model curve."""
    requested = operation.value if isinstance(operation.value, (list, tuple)) else [operation.value]
    if operation.operator not in {"=", "!=", "in", "<", "<=", ">", ">=", "max>=", "max<=", "min>=", "min<="}:
        return values
    if not all(_is_numeric_scalar(value) for value in requested):
        return values
    scalars = [fact for fact in values if _is_numeric_scalar(fact.get("value")) and _unit_compatible(fact, operation)]
    selected = [fact for fact in scalars if fact.get("entity_type") == "variant"] or scalars
    # Availability lists have no comparable scalar, and contradictory
    # coefficients at the same level cannot certify the requested value.
    if len({float(fact["value"]) for fact in selected}) != 1:
        return []
    return selected


def _matches(product: dict, operation: FilterOperation) -> bool:
    return _predicate_outcome(product, operation) is True


def _predicate_outcome(product: dict, operation: FilterOperation) -> bool | None:
    values = _values(product, operation.field)
    profile = profile_for(product.get("category"), operation.field)
    if profile:
        return outcome_for_facts(values, operation, profile, product.get("variant_id"))
    if product.get("category") == "flow_sensor" and operation.field in VOLTAGE_FIELDS:
        if operation.field != "maximum_heater_voltage":
            values = [fact for fact in values if fact.get("entity_type") == "variant"] or values
        values = [fact for fact in values if voltage_context_supported(fact, operation)]
        if not values:
            return None
    if any(rule["canonical_id"] == operation.field and rule.get("comparison") == "variant_scalar"
           for rule in product.get("fact_aliases", {}).values()):
        values = _numeric_aliased_facts(values, operation)
    if product.get('category') == 'temperature_sensor' and operation.field == 'tolerance_class' and operation.operator in {'=', 'in'}:
        from temperature_accuracy_canonical import normalize_accuracy, material_scope
        material = material_scope([], product.get('facts', []))
        expected_values = operation.value if isinstance(operation.value, list) else [operation.value]
        expected = [normalize_accuracy(str(v), 'PLATINUM') for v in expected_values]
        if any(e['iec_rule_code'] for e in expected):
            actual = [normalize_accuracy(str(v.get('value') or ''), material) for v in values]
            return any(a['iec_rule_code'] and a['iec_rule_code'] == e['iec_rule_code']
                       and (a['standard_edition'] == e['standard_edition'] or e['standard_edition'] == 'UNSPECIFIED')
                       for a in actual for e in expected)
    if not values:
        return False
    for fact in values:
        if not _unit_compatible(fact, operation):
            continue
        raw = fact.get("value")
        if operation.operator in {"max>=", "max<=", "min>=", "min<="}:
            target = _numbers(operation.value)
            ranges = _ranges(raw, operation.unit)
            # Endpoint operators also have a natural meaning for scalar facts:
            # a scalar x is the degenerate interval [x, x].  Without this
            # fallback, e.g. Width=9 mm incorrectly fails max<=10 mm merely
            # because the catalog stores Width as a scalar rather than [9,9].
            raw_numbers = _numbers(raw)
            if not ranges and len(raw_numbers) == 1:
                ranges = [(raw_numbers[0], raw_numbers[0])]
            fact_info = _unit_info(fact.get("unit"))
            target_info = _unit_info(operation.unit)
            factor = fact_info[1] if fact_info else 1.0
            target_factor = target_info[1] if target_info else 1.0
            if target and ranges:
                requested = target[0] * target_factor
                endpoints = [
                    (lower * factor, upper * factor)
                    for lower, upper in ranges
                ]
                if operation.operator == "max>=" and any(upper >= requested for _, upper in endpoints):
                    return True
                if operation.operator == "max<=" and any(upper <= requested for _, upper in endpoints):
                    return True
                if operation.operator == "min>=" and any(lower >= requested for lower, _ in endpoints):
                    return True
                if operation.operator == "min<=" and any(lower <= requested for lower, _ in endpoints):
                    return True
        elif operation.operator in {"contains", "covers"}:
            target = _numbers(operation.value)
            ranges = _ranges(raw, operation.unit)
            fact_info = _unit_info(fact.get("unit"))
            target_info = _unit_info(operation.unit)
            factor = fact_info[1] if fact_info else 1.0
            target_factor = target_info[1] if target_info else 1.0
            if (product.get('category') == 'temperature_sensor'
                    and operation.field == 'operating_temperature_range'
                    and operation.operator == 'covers' and len(target) == 1):
                if any(lower * factor <= target[0] * target_factor <= upper * factor
                       for lower, upper in ranges):
                    return True
                continue
            if operation.operator == "contains":
                if target and any(
                    lower * factor <= target[0] * target_factor <= upper * factor
                    for lower, upper in ranges
                ):
                    return True
                if (not (product.get("category") == "temperature_sensor"
                         and operation.field == "operating_temperature_range")
                        and _normalized_text(operation.value) in _normalized_text(raw)):
                    return True
            elif len(target) >= 2 and any(
                lower * factor <= min(target[0], target[1]) * target_factor
                and upper * factor >= max(target[0], target[1]) * target_factor
                for lower, upper in ranges
            ):
                return True
        elif _compare_scalar(
            raw,
            operation.operator,
            operation.value,
            fact.get("unit"),
            operation.unit,
        ):
            return True
    return False


def active_filter_groups(state: QueryState) -> list[tuple[str, int, list[FilterOperation]]]:
    """Return the effective AND groups while preserving legacy flat filters."""
    operations = state.filters.values() if isinstance(state.filters, dict) else state.filters
    groups = [("filter", index, [item]) for index, item in enumerate(operations)]
    groups.extend(
        ("group", index, list(group.conditions))
        for index, group in enumerate(state.filter_groups)
        if group.conditions
    )
    return groups


def _product_matches_groups(
    product: dict,
    groups: list[tuple[str, int, list[FilterOperation]]],
) -> bool | None:
    unverified = False
    for _, _, conditions in groups:
        outcomes = [_predicate_outcome(product, item) for item in conditions]
        if True in outcomes:
            continue
        if None not in outcomes:
            return False
        unverified = True
    return None if unverified else True


@dataclass
class FilterQueryResult:
    products: list[dict]
    state: QueryState
    rejected: list[dict]
    status: str
    catalog: dict[str, dict] = field(default_factory=dict)
    scope_products: list[dict] = field(default_factory=list)
    unverified_product_ids: list[str] = field(default_factory=list)


class InvalidFilterQuery(ValueError):
    def __init__(self, result: FilterQueryResult):
        self.result = result
        super().__init__(result.status)


def load_scope_products(manifest: dict, category: str | None, facets: dict) -> list[dict]:
    from facet_filtering import candidate_matches_structured_facets

    return [product for product in _load_products(manifest, category)
            if candidate_matches_structured_facets(product, facets, category)]


def _validated_scope(state: QueryState) -> QueryState:
    from catalog_scope import SCOPE_RESOLVED, SCOPE_TAXONOMY_VERSION, apply_scope_to_query_state, scope_state_from_dict
    from facet_registry import get_family_facets

    state = deepcopy(state)
    if state.scope_state is not None:
        scope = (scope_state_from_dict(state.scope_state) if isinstance(state.scope_state, dict)
                 else state.scope_state)
        if scope.status != SCOPE_RESOLVED or scope.error or scope.taxonomy_version != SCOPE_TAXONOMY_VERSION:
            raise ValueError("INVALID_EXISTING_SCOPE")
        if state.category and state.category not in scope.family.values:
            raise ValueError("OUT_OF_SCOPE_FAMILY")
        saved_filters, saved_groups = deepcopy((state.filters, state.filter_groups))
        state = apply_scope_to_query_state(state, scope)
        state.filters, state.filter_groups = saved_filters, saved_groups
    allowed = get_family_facets(state.category)
    # Older records can contain mirrored facet keys unsupported in this family.
    # They never reach the scoped product comparison.
    state.structured_facets = {key: value for key, value in state.structured_facets.items() if key in allowed}
    from catalog_scope import CATALOG_SCOPE_REGISTRY
    scope_config = CATALOG_SCOPE_REGISTRY.get(state.category)
    for field, selected in state.structured_facets.items():
        domain = (scope_config.subcategories if field == "subcategory" else scope_config.facets["medium"])
        if selected is None or selected == "":
            continue
        values = selected if isinstance(selected, (tuple, list, set)) else [selected]
        if not values or any(not isinstance(value, str) or value not in domain.canonical_values
                             for value in values):
            raise ValueError("INVALID_SCOPE_FACET")
    return state


def operation_contract_error(operation: FilterOperation, meta: dict) -> str | None:
    from conditional_filter import literal
    from filter_contract import BOOLEAN_VALUES
    from query_schema_v2 import _filter_operation_error

    if operation.action in {"remove", "clear"}:
        return None
    diagnostic = condition_error(operation, meta.get("measurement_profile"))
    if diagnostic:
        return diagnostic
    if operation.operator not in meta.get("operators", ()):
        return "INVALID_OPERATOR"
    # Use authoritative metadata for dimensional checks and validate all
    # operands without the Planner's natural-language evidence heuristics.
    units = meta.get("units", [])
    if operation.operator in {"=", "in"} and literal(operation.value):
        units = units + meta.get("literal_source_units", [])
    reason = _filter_operation_error(replace(operation, source_text=""), {"units": units,
                                                                          "examples": [],
                                                                          "enum_values": []})
    values = operation.value if isinstance(operation.value, (tuple, list)) else [operation.value]
    domain = meta.get("enum_values", [])
    kind = meta.get("kind")
    if isinstance(operation.value, bool) and kind == "boolean":
        return None if not operation.unit else "INVALID_UNIT"
    if kind == "boolean" and any(str(value).casefold() not in BOOLEAN_VALUES for value in values):
        return "INVALID_TYPE"
    # Measurable fields permit numeric thresholds outside the observed values,
    # while equality on labeled or interval facts remains exact.
    if operation.field == "tolerance_class" and reason in {None, "UNSUPPORTED_CATALOG_LITERAL"}:
        from temperature_accuracy_canonical import normalize_accuracy

        if operation.operator in {"=", "!=", "in"} and all(
            normalize_accuracy(str(value), "PLATINUM").get("iec_rule_code") for value in values
        ):
            return None
    if reason == "UNSUPPORTED_CATALOG_LITERAL":
        observed = {_normalized_text(value) for value in meta.get("observed_values", ())}
        if all(_normalized_text(value) in observed for value in values):
            reason = None
    if reason:
        if "UNIT" in reason:
            return "INVALID_UNIT"
        return "INVALID_TYPE"
    if domain and operation.operator in {"=", "!=", "in"}:
        allowed = {_normalized_text(value) for value in domain}
        if any(_normalized_text(value) not in allowed for value in values):
            return "UNKNOWN_ENUM"
    if operation.operator == "covers" and len(values) == 1 and operation.field != "operating_temperature_range":
        return "INVALID_TYPE"
    return None


def execute_filter_query(manifest: dict, state: QueryState) -> FilterQueryResult:
    from filter_contract import catalog_for_products, known_capability, resolve_field

    rejected = []
    try:
        scoped = _validated_scope(state)
        products = load_scope_products(manifest, scoped.category, scoped.structured_facets)
        catalog = catalog_for_products(products, scoped.category)
        validated = deepcopy(scoped)
        validated.filters = []
        validated.filter_groups = []
        for group in scoped.filter_groups:
            if not group.conditions:
                rejected.append({"reason": "INVALID_GROUP", "operation": None, "group": asdict(group)})
        for kind, index, conditions in active_filter_groups(scoped):
            operations = []
            failures = []
            if kind == "group" and scoped.filter_groups[index].logic != "or":
                failures.append({"reason": "INVALID_GROUP_LOGIC", "operation": None})
            for condition in conditions:
                field, reason = resolve_field(condition.field, catalog)
                if not scoped.category:
                    field, reason = None, "SCOPE_REQUIRED"
                original = condition.to_dict()
                if field is not None:
                    condition = replace(condition, field=field)
                    meta = catalog[field]
                    if meta.get("conflicting_alias_records"):
                        reason = "ALIAS_DATA_CONFLICT"
                    elif meta.get("source") == "structured_scope":
                        reason = "OUT_OF_SCOPE"
                    elif condition.action not in {"add", "replace"}:
                        reason = "INVALID_ACTION"
                    else:
                        reason = operation_contract_error(condition, meta)
                if reason == "UNKNOWN_FIELD" and known_capability(condition.field):
                    reason = "OUT_OF_SCOPE"
                if reason:
                    failures.append({"reason": reason, "operation": original})
                elif meta.get("kind") == "boolean":
                    def boolean_value(value):
                        return str(value).strip().casefold() in {"true", "yes"}
                    values = condition.value
                    condition = replace(condition, value=(
                        [boolean_value(value) for value in values] if isinstance(values, (list, tuple))
                        else boolean_value(values)
                    ))
                operations.append(condition)
            if failures:
                # An OR group is one condition. Removing an invalid arm
                # silently tightens it and changes the user's request.
                if kind == "group":
                    for failure in failures:
                        failure["group"] = asdict(scoped.filter_groups[index])
                rejected.extend(failures)
            elif kind == "filter":
                validated.filters.extend(operations)
            else:
                validated.filter_groups.append(replace(scoped.filter_groups[index], conditions=operations))
        for failure in rejected:
            failure.update(scope={"category": scoped.category, **scoped.structured_facets}, executed=False)
        groups = active_filter_groups(validated)
        if rejected and not groups:
            return FilterQueryResult([], validated, rejected, "INVALID_FILTER_UPDATE")
        matched = []
        unverified_ids = []
        for product in products:
            outcome = _product_matches_groups(product, groups)
            if outcome is True:
                matched.append(product)
            elif outcome is None:
                unverified_ids.append(product["variant_id"])
        if validated.category == "temperature_sensor" and validated.temperature_accuracy_request:
            from temperature_accuracy_query import accuracy_results

            matched, accuracy = accuracy_results(matched, validated.temperature_accuracy_request)
            evidence = accuracy.get("accuracy_evidence", {})
            unverified_ids.extend(evidence.get("unknown", []))
            unverified_ids.extend(evidence.get("partial", []))
        status = "PARTIAL_FILTER_UPDATE" if rejected else "OK"
        return FilterQueryResult(matched, validated, rejected, status, catalog, products, unverified_ids)
    except Exception as exc:
        LOGGER.warning("Filter execution failed closed (%s)", type(exc).__name__)
        # Failure to build or apply the contract must never fall through to
        # the legacy predicates or be reported as a successful empty query.
        return FilterQueryResult([], state, rejected, "FILTER_EXECUTION_UNAVAILABLE")


def filter_products(manifest: dict, state: QueryState) -> list[dict]:
    """List-only callers must handle a diagnostic result explicitly."""
    result = execute_filter_query(manifest, state)
    if result.status != "OK":
        raise InvalidFilterQuery(result)
    return result.products


def rank_similar_products(products: list[dict], reference: dict) -> list[dict]:
    """Rank filtered candidates against a real catalog product, never its name."""
    reference_name = _normalized_text(reference.get("product_name"))
    reference_order = _normalized_text(reference.get("order_code"))
    reference_facts = {
        (canonical_field_key(_fact_name(item)), _normalized_text(item.get("value")))
        for item in reference.get("facts") or []
        if _fact_name(item) and item.get("value") not in (None, "")
    }

    def score(product: dict) -> tuple[float, str, str]:
        value = 0.0
        if product.get("subcategory") == reference.get("subcategory"):
            value += 40
        if product.get("measurement_medium") == reference.get("measurement_medium"):
            value += 25
        if product.get("model_name") == reference.get("model_name"):
            value += 15
        candidate_facts = {
            (canonical_field_key(_fact_name(item)), _normalized_text(item.get("value")))
            for item in product.get("facts") or []
            if _fact_name(item) and item.get("value") not in (None, "")
        }
        if reference_facts:
            value += 20 * len(reference_facts & candidate_facts) / len(reference_facts)
        return (
            value,
            _normalized_text(product.get("model_name")),
            _normalized_text(product.get("product_name")),
        )

    candidates = [
        product
        for product in products
        if not (
            (reference_name and _normalized_text(product.get("product_name")) == reference_name)
            or (reference_order and _normalized_text(product.get("order_code")) == reference_order)
        )
    ]
    return sorted(candidates, key=score, reverse=True)


def field_facts(product: dict, field: str) -> list[dict]:
    return _values(product, field)


def render_field_value(product: dict, field: str) -> str:
    facts = _values(product, field)
    if not facts:
        return "资料未提供"
    rendered = []
    for fact in facts:
        unit = f" {fact.get('unit')}" if fact.get("unit") else ""
        context = verified_rating_context(fact) or fact.get("condition")
        condition = f"（{context}）" if context else ""
        rendered.append(f"{fact.get('value')}{unit}{condition}")
    return "；".join(dict.fromkeys(rendered))


def sort_products(products: list[dict], state: QueryState) -> list[dict]:
    result = list(products)
    for operation in reversed(state.sort):
        def key(product: dict):
            facts = _values(product, operation.field)
            if not facts:
                return (1, 0.0, "")
            numeric_values = []
            for fact in facts:
                numbers = _numbers(fact.get("value"))
                ranges = _ranges(fact.get("value"), fact.get("unit"))
                info = _unit_info(fact.get("unit"))
                scale = info[1] if info else 1.0
                if operation.metric == "max" and ranges:
                    numeric_values.append(max(upper for _, upper in ranges) * scale)
                elif operation.metric == "min" and ranges:
                    numeric_values.append(min(lower for lower, _ in ranges) * scale)
                elif operation.metric == "span" and ranges:
                    numeric_values.append(max(upper - lower for lower, upper in ranges) * scale)
                elif numbers:
                    numeric_values.append(numbers[0] * scale)
            if not numeric_values:
                return (1, 0.0, str(facts[0].get("value")))
            if operation.metric == "min":
                numeric = min(numeric_values)
            else:
                numeric = max(numeric_values)
            ordered = -numeric if operation.direction == "desc" else numeric
            return (0, ordered, str(facts[0].get("value")))
        result.sort(key=key)
    return result


def matching_manifest_hits(manifest: dict, products: list[dict], limit: int = 10) -> list[dict]:
    by_variant = {str(item.get("variant_id")): item for item in products[:limit]}
    hits = []
    for item in manifest.get("chunks", []):
        product = by_variant.get(str(item.get("variant_id")))
        if not product or item.get("record_type") not in {"variant", "unclassified_product"}:
            continue
        hit = {**item, "score": None, "selection_source": "query_schema_v2"}
        verified_units = {
            f"{_fact_name(fact)}: {fact['value']} {fact['recorded_unit']}":
            f"{_fact_name(fact)}: {fact['value']} {fact['unit']}"
            for fact in product.get("facts", []) if fact.get("recorded_unit")
        }
        if verified_units:
            hit["text"] = "\n".join(verified_units.get(line, line) for line in item.get("text", "").split("\n"))
        hits.append(hit)
    return hits


def render_filter_evidence(product: dict, state: QueryState) -> str:
    """Render compact Chinese-first evidence inside a Markdown table cell."""
    operator_labels = {
        "=": "等于",
        "!=": "不等于",
        "<": "小于",
        "<=": "不超过",
        ">": "大于",
        ">=": "不低于",
        "max>=": "区间上限不低于",
        "max<=": "区间上限不高于",
        "min>=": "区间下限不低于",
        "min<=": "区间下限不高于",
        "contains": "范围包含",
        "covers": "完整覆盖",
        "in": "可为",
    }

    def cell_text(value: object) -> str:
        return str(value if value is not None else "-").replace("|", "\\|").replace("\n", " ")

    def requested_value(operation: FilterOperation) -> str:
        value = operation.value
        if isinstance(value, (list, tuple, set)):
            rendered = "、".join(cell_text(item) for item in value)
        else:
            rendered = cell_text(value)
        return f"{rendered} {cell_text(operation.unit)}".strip() if operation.unit else rendered

    parts: list[str] = []
    for scope, _, conditions in active_filter_groups(state):
        matched: list[str] = []
        for operation in conditions:
            if not _matches(product, operation):
                continue
            facts = _values(product, operation.field)
            profile = profile_for(product.get("category"), operation.field)
            if profile:
                facts = [fact for fact in facts if outcome_for_facts([fact], operation, profile, product.get("variant_id")) is True]
                variants = [fact for fact in facts if fact.get("entity_type") == "variant"]
                facts = variants or facts
            if product.get("category") == "flow_sensor" and operation.field in VOLTAGE_FIELDS:
                if operation.field != "maximum_heater_voltage":
                    facts = [fact for fact in facts if fact.get("entity_type") == "variant"] or facts
                facts = [fact for fact in facts if voltage_context_supported(fact, operation)]
            if facts:
                fact = facts[0]
                unit = f" {fact.get('unit')}" if fact.get("unit") else ""
                label = field_display_label(operation.field, _fact_name(fact))
                operator = operator_labels.get(operation.operator, operation.operator)
                source = f"（{fact['source_document_id']}）" if profile and fact.get("source_document_id") else ""
                context = verified_rating_context(fact)
                if context:
                    source = f"（{context}）"
                basis = "规格依据" if profile or context else "产品值"
                matched.append(
                    f"{cell_text(label)}：要求{operator} {requested_value(operation)}，"
                    f"{basis} {cell_text(fact.get('value'))}{cell_text(unit)}{source}"
                )
        if matched:
            if scope == "group":
                parts.append("满足任一条件：" + " 或 ".join(matched))
            else:
                parts.extend(matched)
    return "；".join(parts) or "符合当前类别及产品形式范围，未设置额外参数条件"


def _without_target(state: QueryState, scope: str, index: int) -> QueryState:
    result = deepcopy(state)
    if scope == "filter":
        result.filters = [item for position, item in enumerate(result.filters) if position != index]
    else:
        result.filter_groups = [
            item for position, item in enumerate(result.filter_groups) if position != index
        ]
    return result


def _replace_target(
    state: QueryState,
    scope: str,
    index: int,
    conditions: list[FilterOperation],
) -> QueryState:
    result = deepcopy(state)
    if scope == "filter":
        result.filters[index] = conditions[0]
    else:
        group = result.filter_groups[index]
        group.conditions = conditions
    return result


def _operation_label(operation: FilterOperation) -> str:
    source = operation.source_text.strip()
    if source:
        return source
    unit = operation.unit or ""
    return f"{operation.field} {operation.operator} {operation.value}{unit}"


def _operation_label_en(operation: FilterOperation) -> str:
    unit = operation.unit or ""
    return f"{operation.field} {operation.operator} {operation.value}{unit}"


def _candidate_values(products: list[dict], operation: FilterOperation) -> list[tuple[object, str | None]]:
    values = []
    for product in products:
        for fact in _values(product, operation.field):
            values.append((fact.get("value"), fact.get("unit")))
    return list(dict.fromkeys((str(value), unit) for value, unit in values if value is not None))


def _value_in_unit(
    value: object,
    actual_unit: str | None,
    requested_unit: str | None,
) -> object | None:
    """Return a scalar catalog value expressed in the operation's unit."""
    if not _is_numeric_scalar(value):
        if requested_unit and actual_unit and _normalized_unit(requested_unit) != _normalized_unit(actual_unit):
            return None
        return str(value)
    number = float(str(value).strip())
    actual_info, requested_info = _unit_info(actual_unit), _unit_info(requested_unit)
    if actual_info and requested_info:
        if actual_info[0] != requested_info[0]:
            return None
        number = number * actual_info[1] / requested_info[1]
    elif requested_unit and actual_unit and _normalized_unit(requested_unit) != _normalized_unit(actual_unit):
        return None
    return int(number) if number.is_integer() else number


def _expanded_values(operation: FilterOperation, candidate: object) -> list[object]:
    current = (
        list(operation.value)
        if isinstance(operation.value, (list, tuple, set))
        else [operation.value]
    )
    result = list(current)
    if not any(_compare_scalar(candidate, "=", item, operation.unit, operation.unit) for item in current):
        result.append(candidate)
    return result


def adjustment_options(manifest: dict, state: QueryState, limit: int = 3) -> list[dict]:
    """Relax active conditions first; offer cancellation only when relaxation fails."""
    relax_options: list[dict] = []
    cancel_options: list[dict] = []
    all_groups = active_filter_groups(state)
    for scope, index, conditions in all_groups:
        without = _without_target(state, scope, index)
        without_result = execute_filter_query(manifest, without)
        if without_result.status != "OK":
            continue
        remaining_products = without_result.products
        label = " 或 ".join(_operation_label(item) for item in conditions)
        cancel_options.append(
            {
                "kind": "cancel",
                "scope": scope,
                "index": index,
                "label": f"取消“{label}”",
                "label_en": "Cancel \""
                + " OR ".join(_operation_label_en(item) for item in conditions)
                + "\"",
                "candidate_count": len(remaining_products),
            }
        )
        # Values are derived from products that already satisfy every other
        # active condition, so every suggestion is relevant to the conflict at hand.
        for condition_index, operation in enumerate(conditions):
            actual_values = _candidate_values(remaining_products, operation)
            proposed: list[FilterOperation] = []
            expected_numbers = _numbers(operation.value)
            if operation.operator in {"<", "<=", ">", ">="} and expected_numbers:
                candidates = []
                for raw, unit in actual_values:
                    value = _value_in_unit(raw, unit, operation.unit)
                    if not isinstance(value, (int, float)):
                        continue
                    if operation.operator in {"<", "<="} and value > expected_numbers[0]:
                        candidates.append(value)
                    elif operation.operator in {">", ">="} and value < expected_numbers[0]:
                        candidates.append(value)
                candidates = sorted(
                    set(candidates), key=lambda value: abs(value - expected_numbers[0])
                )[:limit]
                proposed.extend(
                    FilterOperation(
                        operation.field,
                        operation.operator,
                        value,
                        operation.unit,
                        "replace",
                        operation.source_text,
                    )
                    for value in candidates
                )
            elif operation.operator == "covers" and len(expected_numbers) >= 2:
                requested_low, requested_high = sorted(expected_numbers[:2])
                intervals = []
                for raw, unit in actual_values:
                    for lower, upper in _ranges(raw, unit or operation.unit):
                        low, high = max(requested_low, lower), min(requested_high, upper)
                        if low <= high and (low, high) != (requested_low, requested_high):
                            intervals.append((low, high))
                intervals = sorted(
                    set(intervals),
                    key=lambda item: (requested_high - requested_low) - (item[1] - item[0]),
                )[:limit]
                proposed.extend(
                    FilterOperation(
                        operation.field,
                        "covers",
                        [low, high],
                        operation.unit,
                        "replace",
                        operation.source_text,
                    )
                    for low, high in intervals
                )
            elif operation.operator in {"=", "in"}:
                candidates = []
                for raw, unit in actual_values:
                    value = _value_in_unit(raw, unit, operation.unit)
                    if value is None:
                        continue
                    expanded = _expanded_values(operation, value)
                    if len(expanded) == len(
                        operation.value
                        if isinstance(operation.value, (list, tuple, set))
                        else [operation.value]
                    ):
                        continue
                    distance = (
                        abs(float(value) - expected_numbers[0])
                        if isinstance(value, (int, float)) and expected_numbers
                        else 0.0
                    )
                    candidates.append((distance, _normalized_text(value), expanded))
                candidates = sorted(candidates, key=lambda item: (item[0], item[1]))[:limit]
                proposed.extend(
                    FilterOperation(
                        operation.field,
                        "in",
                        expanded,
                        operation.unit,
                        "replace",
                        operation.source_text,
                    )
                    for _, _, expanded in candidates
                )
            for replacement in proposed:
                replacement_conditions = list(conditions)
                replacement_conditions[condition_index] = replacement
                adjusted = _replace_target(state, scope, index, replacement_conditions)
                trial = execute_filter_query(manifest, adjusted)
                if trial.status != "OK":
                    continue
                count = len(trial.products)
                if count <= 0:
                    continue
                unit = replacement.unit or ""
                if replacement.operator == "in":
                    choices = [f"{value}{unit}" for value in replacement.value]
                    target = "任选 " + " 或 ".join(choices)
                    english_target = "any of " + " or ".join(choices)
                else:
                    target = english_target = f"{replacement.operator} {replacement.value}{unit}"
                relax_options.append(
                    {
                        "kind": "relax",
                        "scope": scope,
                        "index": index,
                        "label": (
                            f"将“{_operation_label(operation)}”放宽为 {target}"
                        ),
                        "label_en": (
                            f"Relax \"{_operation_label_en(operation)}\" to {english_target}"
                        ),
                        "candidate_count": count,
                        "conditions": [item.to_dict() for item in replacement_conditions],
                    }
                )
    options = relax_options or cancel_options
    unique_options = []
    seen_options = set()
    for option in options:
        signature = (
            option.get("kind"),
            option.get("label"),
            option.get("candidate_count"),
            str(option.get("conditions")),
        )
        if signature in seen_options:
            continue
        seen_options.add(signature)
        unique_options.append(option)
    return sorted(
        unique_options,
        key=lambda item: (
            -item["candidate_count"],
            item["label"],
        ),
    )


def tightening_options(products: list[dict], state: QueryState, max_fields: int = 3) -> list[dict]:
    """Prefer refinements of active fields before introducing new parameters."""
    constrained = {
        item.field
        for _, _, conditions in active_filter_groups(state)
        for item in conditions
    }
    field_values: dict[str, Counter] = {}
    field_labels: dict[str, str] = {}
    field_presence: Counter = Counter()
    for product in products:
        seen = set()
        present_fields = set()
        for fact in product.get("facts", []):
            field = fact_field_key(product, fact)
            value = str(fact.get("value") or "").strip()
            unit = str(fact.get("unit") or "").strip()
            if not field or not value:
                continue
            if field in constrained and any(
                op.field == field and not _matches(product, op)
                for op in state.filters
            ):
                continue
            if field in constrained:
                exact = [op for op in state.filters if op.field == field and op.operator == "="]
                if exact and (str(value) != str(exact[0].value) or not _unit_compatible(fact, exact[0])):
                    continue
            field_labels.setdefault(field, _fact_name(fact) or field)
            rendered = f"{value} {unit}".strip()
            signature = (field, value, unit)
            if signature in seen:
                continue
            seen.add(signature)
            present_fields.add(field)
            field_values.setdefault(field, Counter())[(value, unit, rendered)] += 1
        field_presence.update(present_fields)
    ranked = []
    for field, counts in field_values.items():
        coverage = field_presence[field] / max(1, len(products))
        average_label_length = sum(len(key[2]) for key in counts) / len(counts)
        if (
            len(counts) < 2
            or (field not in constrained and len(counts) > 8)
            or coverage < 0.5
            or average_label_length > 60
        ):
            continue
        top = counts.most_common(4)
        ranked.append(
            {
                "field": field,
                "label": field_labels.get(field, field),
                "active": field in constrained,
                "coverage": coverage,
                "values": [
                    {
                        "value": rendered,
                        "raw_value": raw_value,
                        "unit": unit or None,
                        "candidate_count": count,
                    }
                    for (raw_value, unit, rendered), count in top
                ],
            }
        )
    ranked.sort(
        key=lambda item: (
            -item["coverage"],
            abs(sum(value["candidate_count"] for value in item["values"]) / len(item["values"]) - len(products) / 2),
        )
    )
    active_ranked = [item for item in ranked if item["active"]]
    return (active_ranked or ranked)[:max_fields]


def additional_filter_options(
    products: list[dict],
    state: QueryState,
    max_fields: int = 30,
    max_values: int = 20,
    *,
    catalog: dict[str, dict] | None = None,
) -> list[dict]:
    """Present reviewed fields with stable values from the full scope."""
    from filter_contract import catalog_for_products

    if catalog is None:
        catalog = catalog_for_products(products, state.category)
    constrained = {
        item.field
        for _, _, conditions in active_filter_groups(state)
        for item in conditions
    }
    excluded = constrained | {"product_name", "model_name", "order_code"}
    field_values: dict[str, Counter] = {}
    field_labels: dict[str, str] = {}
    field_presence: Counter = Counter()
    for product in products:
        seen: set[tuple[str, str, str]] = set()
        present_fields: set[str] = set()
        for fact in product.get("facts", []):
            field = fact_field_key(product, fact)
            value = str(fact.get("value") or "").strip()
            unit = str(fact.get("unit") or "").strip()
            if field not in catalog or field in excluded or not value or catalog[field].get("source") != "product_facts" or catalog[field].get("conflicting_alias_records"):
                continue
            signature = (field, value, unit)
            if signature in seen:
                continue
            seen.add(signature)
            present_fields.add(field)
            field_labels.setdefault(field, catalog[field]["label"])
            rendered = f"{value} {unit}".strip()
            field_values.setdefault(field, Counter())[(value, unit, rendered)] += 1
        field_presence.update(present_fields)
    result = []
    for field, counts in field_values.items():
        coverage = field_presence[field] / max(1, len(products))
        average_label_length = sum(len(key[2]) for key in counts) / len(counts)
        if len(counts) < 2 or coverage < 0.5 or average_label_length > 60:
            continue
        result.append(
            {
                "field": field,
                "label": field_labels.get(field, field),
                "coverage": coverage,
                "values": [
                    {
                        "value": rendered,
                        "raw_value": raw_value,
                        "unit": unit or None,
                        "candidate_count": count,
                    }
                    for (raw_value, unit, rendered), count in counts.most_common(max_values)
                ],
            }
        )
    result.sort(key=lambda item: (-item["coverage"], item["label"].casefold()))
    return result[:max_fields]
