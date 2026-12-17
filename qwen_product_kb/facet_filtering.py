"""Metadata-driven matching for active structured facets only."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from facet_registry import family_supports_facet, get_family_facets
from query_schema_v2 import QueryState, get_state_facet


@dataclass(frozen=True)
class FacetFilterSpec:
    product_field: str
    operator: str = "equals"


FACET_FILTER_SPECS: dict[str, FacetFilterSpec] = {
    "subcategory": FacetFilterSpec(product_field="subcategory"),
    "measurement_medium": FacetFilterSpec(product_field="measurement_medium"),
}


def get_facet_filter_spec(facet_name: object) -> FacetFilterSpec | None:
    """Return only explicitly registered mappings; never infer product keys."""
    return FACET_FILTER_SPECS.get(str(facet_name or "").strip())


def active_state_facets(state: QueryState) -> dict[str, object]:
    """Read enabled facet values, including existing legacy mirrors."""
    result = {}
    for facet_name in get_family_facets(state.category):
        value = get_state_facet(state, facet_name)
        if value:
            result[facet_name] = value
    return result


def _matches_spec(
    candidate: Mapping[str, object],
    expected: object,
    spec: FacetFilterSpec,
) -> bool:
    if spec.operator != "equals":
        return False
    if spec.product_field not in candidate:
        return False
    if isinstance(expected, (list, tuple, set)):
        return candidate.get(spec.product_field) in expected
    return candidate.get(spec.product_field) == expected


def candidate_matches_structured_facets(
    candidate: Mapping[str, object],
    structured_facets: Mapping[str, object],
    category: object,
) -> bool:
    """Apply supported, registered structured facets with AND semantics.

    Unsupported facets and supported facets without filter metadata are ignored
    safely. Candidate fields are accessed only through trusted filter specs.
    """
    for facet_name, facet_value in structured_facets.items():
        if facet_value in (None, ""):
            continue
        if not family_supports_facet(category, facet_name):
            continue
        spec = get_facet_filter_spec(facet_name)
        if spec is None:
            continue
        if not _matches_spec(candidate, facet_value, spec):
            return False
    return True
