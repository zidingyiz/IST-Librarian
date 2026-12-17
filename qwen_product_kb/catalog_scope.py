"""Global catalog scope contract for Query Schema V2.

Catalog scope is resolved before technical planning and is immutable afterwards.
Offsets in evidence spans are Python Unicode code-point indices.
"""

from __future__ import annotations

import json
import re
import uuid
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from typing import Iterable


SCOPE_TAXONOMY_VERSION = "2026-09-03"
SCOPE_RESOLVED = "RESOLVED"
SCOPE_CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
MODEL_SOURCE = "scope_model"
USER_SOURCE = "user_selection"
USER_OVERRIDE_SOURCE = "user_override"


@dataclass(frozen=True)
class CatalogFacetConfig:
    canonical_values: tuple[str, ...]
    display_labels: dict[str, str]
    aliases: dict[str, tuple[str, ...]]


@dataclass(frozen=True)
class CatalogFamilyConfig:
    display_label: str
    subcategories: CatalogFacetConfig
    required_facets: tuple[str, ...] = ("subcategory",)
    facets: dict[str, CatalogFacetConfig] = field(default_factory=dict)
    protected_fields: tuple[str, ...] = ("category", "family", "subcategory")
    taxonomy_version: str = SCOPE_TAXONOMY_VERSION
    taxonomy_source: str = "MVP_sensor_product_knowledge.json"
    ready: bool = True


def _labels(values: Iterable[str]) -> dict[str, str]:
    return {value: value for value in values}


FLOW_SUBCATEGORIES = (
    "Flow Sensor Components",
    "Flow Sensor Modules",
    "Flow Evaluation Kits",
)
TEMPERATURE_SUBCATEGORIES = (
    "RTD: Temperature sensor components",
    "Calibrated Digital Temperature Sensors Components",
)
HUMIDITY_SUBCATEGORIES = (
    "Humidity Sensors, Capacitive Components",
    "Humidity Modules",
    "Humidity Evaluation Kits",
)

CATALOG_SCOPE_REGISTRY: dict[str, CatalogFamilyConfig] = {
    "flow_sensor": CatalogFamilyConfig(
        display_label="Flow Sensor",
        subcategories=CatalogFacetConfig(
            FLOW_SUBCATEGORIES,
            _labels(FLOW_SUBCATEGORIES),
            {
                FLOW_SUBCATEGORIES[0]: ("flow component", "flow components", "component", "流量传感器元件", "流量元件", "组件", "元件"),
                FLOW_SUBCATEGORIES[1]: ("flow module", "flow modules", "module", "流量传感器模块", "流量模块", "模块", "模组"),
                FLOW_SUBCATEGORIES[2]: ("flow evaluation kit", "flow evaluation kits", "evaluation kit", "kit", "开发套件", "评估套件", "套件"),
            },
        ),
        required_facets=("subcategory", "medium"),
        facets={
            "medium": CatalogFacetConfig(
                ("gas", "liquid"),
                {"gas": "Air", "liquid": "Liquid"},
                {
                    "gas": ("gas", "air", "气体", "气态", "空气"),
                    "liquid": ("liquid", "water", "oil", "液体", "液态", "水", "油"),
                },
            )
        },
        protected_fields=("category", "family", "subcategory", "medium", "measurement_medium", "measured_medium"),
    ),
    "temperature_sensor": CatalogFamilyConfig(
        display_label="Temperature Sensor",
        subcategories=CatalogFacetConfig(
            TEMPERATURE_SUBCATEGORIES,
            _labels(TEMPERATURE_SUBCATEGORIES),
            {
                TEMPERATURE_SUBCATEGORIES[0]: ("rtd", "pt100", "pt1000", "ni100", "ni1000", "铂电阻", "热电阻"),
                TEMPERATURE_SUBCATEGORIES[1]: (
                    "tsic",
                    "calibrated digital temperature sensor",
                    "calibrated sensor",
                    "calibrated",
                    "校准温度传感器",
                    "标定温度传感器",
                    "半导体温度传感器",
                ),
            },
        ),
    ),
    "humidity_sensor": CatalogFamilyConfig(
        display_label="Humidity Sensor",
        subcategories=CatalogFacetConfig(
            HUMIDITY_SUBCATEGORIES,
            _labels(HUMIDITY_SUBCATEGORIES),
            {
                HUMIDITY_SUBCATEGORIES[0]: (
                    "humidity component", "humidity components", "humidity sensor element",
                    "humidity sensor component", "capacitive humidity sensor",
                    "湿度元件", "湿敏元件", "湿度传感器元件", "湿度传感器组件", "电容式湿度传感器",
                ),
                HUMIDITY_SUBCATEGORIES[1]: (
                    "humidity module", "humidity modules", "humidity sensor module",
                    "湿度模块", "湿度模组", "湿度传感器模块", "湿度传感器模组",
                    "module", "modules", "模块", "模组",
                ),
                HUMIDITY_SUBCATEGORIES[2]: (
                    "humidity evaluation kit", "humidity evaluation kits",
                    "湿度评估套件", "湿度开发套件",
                    "evaluation kit", "evaluation kits", "evaluation board", "evaluation boards",
                    "development board", "development boards", "eval board", "kit",
                    "评估套件", "开发套件", "评估板", "开发板",
                ),
            },
        ),
    ),
    "conductivity_sensor": CatalogFamilyConfig(
        display_label="Conductivity Sensor",
        subcategories=CatalogFacetConfig(
            ("Conductivity Sensors",),
            {"Conductivity Sensors": "Conductivity Sensors"},
            {"Conductivity Sensors": ("conductivity sensor", "conductivity sensors", "电导率传感器")},
        ),
    ),
    "bio_sensor": CatalogFamilyConfig("Bio Sensor", CatalogFacetConfig((), {}, {}), ready=False),
    "bio_electronics": CatalogFamilyConfig("Bio Electronics", CatalogFacetConfig((), {}, {}), ready=False),
    "force_sensor": CatalogFamilyConfig("Force Sensor", CatalogFacetConfig((), {}, {}), ready=False),
}

GLOBAL_PROTECTED_FIELDS = frozenset(
    alias
    for config in CATALOG_SCOPE_REGISTRY.values()
    for alias in config.protected_fields
)


@dataclass(frozen=True)
class ScopeSpan:
    start: int
    end: int
    text: str
    owner: str


@dataclass
class ScopeSelection:
    mode: str = "unresolved"
    values: list[str] = field(default_factory=list)
    source: str | None = None
    locked: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ScopeState:
    request_id: str
    status: str
    original_query: str
    family: ScopeSelection = field(default_factory=ScopeSelection)
    subcategory: ScopeSelection = field(default_factory=ScopeSelection)
    facets: dict[str, ScopeSelection] = field(default_factory=dict)
    consumed_spans: list[ScopeSpan] = field(default_factory=list)
    unresolved_fields: list[str] = field(default_factory=list)
    option_snapshot: dict[str, list[dict]] = field(default_factory=dict)
    taxonomy_version: str = SCOPE_TAXONOMY_VERSION
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class ScopeValidationError(ValueError):
    pass


def scope_state_from_dict(payload: dict) -> ScopeState:
    def selection(value: object) -> ScopeSelection:
        raw = value if isinstance(value, dict) else {}
        return ScopeSelection(
            mode=str(raw.get("mode") or "unresolved"),
            values=[str(item) for item in raw.get("values") or []],
            source=str(raw.get("source")) if raw.get("source") else None,
            locked=bool(raw.get("locked", False)),
        )
    return ScopeState(
        request_id=str(payload.get("request_id") or ""),
        status=str(payload.get("status") or SCOPE_CLARIFICATION_REQUIRED),
        original_query=str(payload.get("original_query") or ""),
        family=selection(payload.get("family")),
        subcategory=selection(payload.get("subcategory")),
        facets={str(key): selection(value) for key, value in (payload.get("facets") or {}).items()},
        consumed_spans=[ScopeSpan(**item) for item in payload.get("consumed_spans") or []],
        unresolved_fields=[str(item) for item in payload.get("unresolved_fields") or []],
        option_snapshot=dict(payload.get("option_snapshot") or {}),
        taxonomy_version=str(payload.get("taxonomy_version") or "2026-09-03"),
        error=str(payload.get("error")) if payload.get("error") else None,
    )


def _phrase_pattern(phrase: str) -> re.Pattern[str]:
    escaped = re.escape(phrase).replace(r"\ ", r"\s+")
    if re.fullmatch(r"[A-Za-z0-9 .:_/-]+", phrase):
        return re.compile(rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])", re.I)
    return re.compile(escaped, re.I)


def _resolve_values(query: str, config: CatalogFacetConfig, owner: str) -> tuple[list[str], list[ScopeSpan]]:
    found_values: list[str] = []
    spans: list[ScopeSpan] = []
    for canonical in config.canonical_values:
        phrases = (canonical,) + tuple(config.aliases.get(canonical, ()))
        matches = []
        for phrase in sorted(set(phrases), key=len, reverse=True):
            matches.extend(_phrase_pattern(phrase).finditer(query))
        if matches:
            found_values.append(canonical)
            for match in matches:
                span = ScopeSpan(match.start(), match.end(), query[match.start():match.end()], owner)
                if span not in spans:
                    spans.append(span)
    return found_values, spans


def _options(config: CatalogFacetConfig) -> list[dict]:
    return [
        {"value": value, "label": config.display_labels.get(value, value)}
        for value in config.canonical_values
    ]


def build_scope_state(original_query: str, family: str | None) -> ScopeState:
    """Build deterministic validated scope evidence; ambiguity always clarifies."""
    request_id = uuid.uuid4().hex
    state = ScopeState(request_id, SCOPE_CLARIFICATION_REQUIRED, original_query)
    config = CATALOG_SCOPE_REGISTRY.get(str(family or ""))
    if config is None:
        state.unresolved_fields = ["family"]
        state.error = "family_unresolved"
        state.option_snapshot["family"] = [
            {"value": key, "label": value.display_label}
            for key, value in CATALOG_SCOPE_REGISTRY.items()
            if value.ready
        ]
        return state
    state.family = ScopeSelection("selected", [family], MODEL_SOURCE, True)
    if not config.ready:
        state.unresolved_fields = ["subcategory"]
        state.error = "taxonomy_not_ready"
        return state

    subcategories, sub_spans = _resolve_values(original_query, config.subcategories, "subcategory")
    if subcategories:
        state.subcategory = ScopeSelection("selected", subcategories, MODEL_SOURCE, True)
        state.consumed_spans.extend(sub_spans)
    else:
        state.unresolved_fields.append("subcategory")
        state.option_snapshot["subcategory"] = _options(config.subcategories)

    for facet_name in config.required_facets:
        if facet_name == "subcategory":
            continue
        facet_config = config.facets[facet_name]
        values, spans = _resolve_values(original_query, facet_config, facet_name)
        if values:
            state.facets[facet_name] = ScopeSelection("selected", values, MODEL_SOURCE, True)
            state.consumed_spans.extend(spans)
        else:
            state.facets[facet_name] = ScopeSelection()
            state.unresolved_fields.append(facet_name)
            state.option_snapshot[facet_name] = _options(facet_config)
    state.status = SCOPE_RESOLVED if not state.unresolved_fields else SCOPE_CLARIFICATION_REQUIRED
    if state.status == SCOPE_RESOLVED:
        validate_scope_state(state)
    return state


def normalize_scope_values(values: list, config: CatalogFacetConfig) -> list[str]:
    """Accept exact canonical labels or unambiguous aliases, never fuzzy guesses."""
    normalized = []
    for value in values:
        token = " ".join(str(value).split()).casefold()
        matches = [canonical for canonical in config.canonical_values if any(
            token == " ".join(alias.split()).casefold()
            for alias in (canonical,) + tuple(config.aliases.get(canonical, ()))
        )]
        if len(matches) != 1:
            raise ScopeValidationError("Unknown or ambiguous catalog value")
        if matches[0] not in normalized:
            normalized.append(matches[0])
    return normalized


def planner_subcategory_catalog(category: object) -> list[dict]:
    """Return the family whitelist exposed to the single Query Planner."""
    config = CATALOG_SCOPE_REGISTRY.get(str(category or "").strip())
    if config is None or not config.ready:
        return []
    return [
        {
            "value": value,
            "aliases": list(config.subcategories.aliases.get(value, ())),
        }
        for value in config.subcategories.canonical_values
    ]


def normalize_planner_subcategory(category: object, value: object) -> str | None:
    """Validate Planner output against the selected family's exact taxonomy."""
    if value is None or not str(value).strip():
        return None
    config = CATALOG_SCOPE_REGISTRY.get(str(category or "").strip())
    if config is None or not config.ready:
        return None
    try:
        values = normalize_scope_values([value], config.subcategories)
    except ScopeValidationError:
        return None
    return values[0] if values else None


def resolve_scope_with_model(original_query: str, family: str | None, settings: object) -> ScopeState:
    """Compatibility shim: deterministic/UI scope only; no model is called."""
    return build_scope_state(original_query, family)


def apply_user_scope_selections(scope: ScopeState, selections: dict[str, dict]) -> ScopeState:
    """Atomically replace pending values for one request; never append filters."""
    config = CATALOG_SCOPE_REGISTRY[scope.family.values[0]]
    for field_name in list(scope.unresolved_fields):
        raw = selections.get(field_name) or {}
        mode = str(raw.get("mode") or "")
        values = list(dict.fromkeys(str(v) for v in raw.get("values") or []))
        if mode == "all":
            selection = ScopeSelection("all", [], USER_SOURCE, True)
        elif mode == "selected" and values:
            selection = ScopeSelection("selected", values, USER_SOURCE, True)
        else:
            raise ScopeValidationError(f"{field_name} 尚未选择")
        if field_name == "subcategory":
            scope.subcategory = selection
        else:
            scope.facets[field_name] = selection
    scope.unresolved_fields = []
    scope.status = SCOPE_RESOLVED
    scope.error = None
    validate_scope_state(scope)
    return scope


def apply_user_scope_override(
    scope: ScopeState,
    field_name: str,
    values: list[str],
) -> ScopeState:
    """Apply an explicit UI scope change while retaining model lockout."""
    result = deepcopy(scope)
    if result.status != SCOPE_RESOLVED:
        raise ScopeValidationError("只有已闭合的 scope 可以通过 UI 修改")
    family = result.family.values[0]
    config = CATALOG_SCOPE_REGISTRY[family]
    chosen = list(dict.fromkeys(str(value) for value in values if str(value).strip()))
    if field_name != "subcategory":
        raise ScopeValidationError("当前仅支持 UI 修改 subcategory")
    if not chosen or any(value not in config.subcategories.canonical_values for value in chosen):
        raise ScopeValidationError("subcategory UI override 包含非法值")
    result.subcategory = ScopeSelection("selected", chosen, USER_OVERRIDE_SOURCE, True)
    result.consumed_spans = [span for span in result.consumed_spans if span.owner != "subcategory"]
    result.option_snapshot.pop("subcategory", None)
    result.unresolved_fields = [name for name in result.unresolved_fields if name != "subcategory"]
    result.error = None
    validate_scope_state(result)
    return result


def validate_scope_state(scope: ScopeState) -> ScopeState:
    if scope.status not in {SCOPE_RESOLVED, SCOPE_CLARIFICATION_REQUIRED}:
        raise ScopeValidationError("非法 scope status")
    if scope.family.mode != "selected" or len(scope.family.values) != 1 or not scope.family.locked:
        raise ScopeValidationError("family 必须单值且锁定")
    family = scope.family.values[0]
    config = CATALOG_SCOPE_REGISTRY.get(family)
    if config is None or not config.ready:
        raise ScopeValidationError("family taxonomy 尚未就绪")

    def validate_selection(name: str, selection: ScopeSelection, allowed: tuple[str, ...]) -> None:
        if selection.mode == "all":
            if selection.source != USER_SOURCE or selection.values:
                raise ScopeValidationError(f"{name}: ALL 只能由用户明确授权")
        elif selection.mode == "selected":
            if not selection.values or any(value not in allowed for value in selection.values):
                raise ScopeValidationError(f"{name}: 非法 canonical value")
        else:
            raise ScopeValidationError(f"{name}: scope 未闭合")
        if not selection.locked:
            raise ScopeValidationError(f"{name}: scope 未锁定")
        if selection.source == MODEL_SOURCE and selection.mode == "selected":
            if not any(span.owner == name for span in scope.consumed_spans):
                raise ScopeValidationError(f"{name}: model scope 缺少原文 evidence span")

    if scope.status == SCOPE_RESOLVED:
        validate_selection("subcategory", scope.subcategory, config.subcategories.canonical_values)
        for facet_name in config.required_facets:
            if facet_name != "subcategory":
                validate_selection(facet_name, scope.facets.get(facet_name, ScopeSelection()), config.facets[facet_name].canonical_values)
        if scope.unresolved_fields:
            raise ScopeValidationError("RESOLVED scope 仍含 pending 字段")
    if family != "flow_sensor" and "medium" in scope.facets:
        raise ScopeValidationError("非 Flow family 不得保留 medium")
    for span in scope.consumed_spans:
        if span.start < 0 or span.end <= span.start or span.end > len(scope.original_query):
            raise ScopeValidationError("scope span 越界或为空")
        if scope.original_query[span.start:span.end] != span.text:
            raise ScopeValidationError("scope span 无法回指原文")
    ordered = sorted(scope.consumed_spans, key=lambda item: (item.start, item.end))
    for left, right in zip(ordered, ordered[1:]):
        if right.start < left.end and right.owner != left.owner:
            raise ScopeValidationError("不同 owner 的 scope spans overlap")
    return scope


def protected_scope_fields(family: str | None = None) -> frozenset[str]:
    config = CATALOG_SCOPE_REGISTRY.get(str(family or ""))
    return GLOBAL_PROTECTED_FIELDS | (frozenset(config.protected_fields) if config else frozenset())


def apply_scope_to_query_state(query_state: object, scope: ScopeState) -> object:
    """Compile validated scope to the existing execution state without losing audit."""
    validate_scope_state(scope)
    family = scope.family.values[0]
    previous_family = getattr(query_state, "category", None)
    if previous_family and previous_family != family:
        query_state.filters = []
        query_state.filter_groups = []
        query_state.select_fields = []
        query_state.sort = []
        query_state.scenario = None
    query_state.category = family
    query_state.scope_state = scope
    query_state.structured_facets = {}
    if scope.subcategory.mode == "selected":
        query_state.structured_facets["subcategory"] = list(scope.subcategory.values)
    medium = scope.facets.get("medium")
    if family == "flow_sensor" and medium and medium.mode == "selected":
        query_state.structured_facets["measurement_medium"] = list(medium.values)
    from facet_registry import sanitize_state_for_family
    sanitize_state_for_family(query_state)
    return query_state
