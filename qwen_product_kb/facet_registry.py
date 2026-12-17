"""Family-specific product facet capabilities for Query Schema V2."""

from __future__ import annotations

from dataclasses import dataclass

from catalog_scope import CATALOG_SCOPE_REGISTRY
from query_schema_v2 import QueryState, clear_state_facet


@dataclass(frozen=True)
class FacetSpec:
    name: str


FACET_SPECS: dict[str, FacetSpec] = {
    "subcategory": FacetSpec(name="subcategory"),
    "measurement_medium": FacetSpec(name="measurement_medium"),
}

def get_family_facets(category: object) -> tuple[str, ...]:
    """Return executable facets from the versioned global scope registry."""
    config = CATALOG_SCOPE_REGISTRY.get(str(category or "").strip())
    if config is None or not config.ready:
        return ()
    return tuple(
        "measurement_medium" if name == "medium" else name
        for name in config.required_facets
    )


def family_supports_facet(category: object, facet_name: object) -> bool:
    return str(facet_name or "").strip() in get_family_facets(category)


def prune_state_facets_for_family(
    state: QueryState,
    category: object,
    *,
    previous_category: object | None = None,
) -> QueryState:
    """Remove unsupported or cross-family facet values in place.

    A shared facet name does not make values portable between families, so a
    family change clears every old value before the new resolver is applied.
    """
    family = str(category or "").strip()
    previous = str(previous_category or state.category or "").strip()
    allowed = set(get_family_facets(family))
    current = set(state.structured_facets)
    to_remove = current if previous and previous != family else current - allowed
    for facet_name in to_remove:
        clear_state_facet(state, facet_name)
    return state


def sanitize_state_for_family(state: QueryState) -> QueryState:
    """Remove scope fields that cannot legally exist in this family/state layer."""
    from catalog_scope import protected_scope_fields

    prune_state_facets_for_family(state, state.category)
    protected = protected_scope_fields(state.category)
    removed: list[str] = []

    kept_filters = []
    for operation in state.filters:
        if operation.field in protected:
            removed.append(operation.field)
        else:
            kept_filters.append(operation)
    state.filters = kept_filters

    for group in state.filter_groups:
        kept_conditions = []
        for condition in group.conditions:
            if condition.field in protected:
                removed.append(condition.field)
            else:
                kept_conditions.append(condition)
        group.conditions = kept_conditions
    state.filter_groups = [group for group in state.filter_groups if group.conditions]
    state.select_fields = [field for field in state.select_fields if field not in protected]
    state.sort = [item for item in state.sort if item.field not in protected]

    for field in dict.fromkeys(removed):
        warning = f"removed_invalid_family_scoped_filter:{field}"
        if warning not in state.compatibility_warnings:
            state.compatibility_warnings.append(warning)
    return state


def sanitize_technical_filters(
    state: QueryState,
    allowed_fields: set[str],
) -> QueryState:
    """Enforce the current family's data-backed technical-field allowlist."""
    removed: list[str] = []
    kept_filters = []
    for operation in state.filters:
        if operation.field not in allowed_fields:
            removed.append(operation.field)
        else:
            kept_filters.append(operation)
    state.filters = kept_filters
    for group in state.filter_groups:
        allowed_conditions = []
        for condition in group.conditions:
            if condition.field not in allowed_fields:
                removed.append(condition.field)
            else:
                allowed_conditions.append(condition)
        group.conditions = allowed_conditions
    state.filter_groups = [group for group in state.filter_groups if group.conditions]
    state.select_fields = [field for field in state.select_fields if field in allowed_fields]
    state.sort = [item for item in state.sort if item.field in allowed_fields]
    for field in dict.fromkeys(removed):
        warning = f"removed_non_family_technical_filter:{field}"
        if warning not in state.compatibility_warnings:
            state.compatibility_warnings.append(warning)
    return state
