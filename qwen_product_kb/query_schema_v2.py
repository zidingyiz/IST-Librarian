"""Query Schema V2: constrained natural-language product search plans."""

from __future__ import annotations

import json
import re
from math import isfinite
from copy import deepcopy
from dataclasses import asdict, dataclass, field

from kb import Settings
from planner_constraint_guard import guard_planner_constraints, prepare_qualitative_payload
from product_catalog import available_categories

ALLOWED_OPERATORS = {
    "=", "!=", "<", "<=", ">", ">=", "contains", "covers", "in",
    "max>=", "max<=", "min>=", "min<=",
}
ALLOWED_ACTIONS = {"add", "replace", "remove", "clear"}
OPERATOR_ALIASES = {
    "eq": "=",
    "==": "=",
    "ne": "!=",
    "neq": "!=",
    "lt": "<",
    "lte": "<=",
    "le": "<=",
    "gt": ">",
    "gte": ">=",
    "ge": ">=",
}

RTD_MATERIAL_SYMBOLS = {
    "pt": "Platinum",
    "ni": "Nickel",
}
RTD_DESIGNATION_RE = re.compile(
    r"(?<![A-Za-z0-9])(?P<symbol>pt|ni)\s*[-_]?\s*(?P<resistance>\d+(?:\.\d+)?)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
TOLERANCE_CLASS_RE = re.compile(
    r"(?:class\s*(?P<class_en>AA|A|B|C)\b|(?<![A-Za-z])(?P<class_zh>AA|A|B|C)\s*级)",
    re.IGNORECASE,
)
TOLERANCE_CLASS_LIMITS = {"AA": 0.1, "A": 0.15, "B": 0.3, "C": 0.6}
FLOW_MEDIUM_ALIASES = {
    "gas": "gas", "air": "gas", "气体": "gas", "空气": "gas",
    "liquid": "liquid", "water": "liquid", "oil": "liquid",
    "液体": "liquid", "水": "liquid", "油": "liquid",
}
FLOW_MEDIUM_FIELDS = {"measurement_medium", "medium", "measured_medium"}
@dataclass
class FilterOperation:
    field: str
    operator: str = "="
    value: object = None
    unit: str | None = None
    action: str = "replace"
    source_text: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class FilterGroup:
    """OR-connected conditions; separate groups are combined with AND."""

    group_id: str
    conditions: list[FilterOperation] = field(default_factory=list)
    logic: str = "or"
    action: str = "add"
    source_text: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class SortOperation:
    field: str
    direction: str = "asc"
    metric: str = "value"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class QueryPlan:
    category: str | None = None
    category_action: str | None = None
    subcategory: str | list[str] | None = None
    subcategory_action: str = "keep"
    operations: list[FilterOperation] = field(default_factory=list)
    filter_groups: list[FilterGroup] = field(default_factory=list)
    select_fields: list[str] = field(default_factory=list)
    sort: list[SortOperation] = field(default_factory=list)
    scenario: str | None = None
    scenario_action: str = "keep"
    limit: int = 10
    reset: bool = False
    confidence: float = 0.0
    ambiguities: list[str] = field(default_factory=list)
    raw: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        result = asdict(self)
        return result


@dataclass
class QueryState:
    category: str | None = None
    # Compatibility surface for the existing main query UI and session state.
    structured_facets: dict[str, object] = field(default_factory=dict)
    scope_state: object | None = None
    filters: list[FilterOperation] = field(default_factory=list)
    filter_groups: list[FilterGroup] = field(default_factory=list)
    select_fields: list[str] = field(default_factory=list)
    sort: list[SortOperation] = field(default_factory=list)
    scenario: str | None = None
    search_mode: str | None = None
    reference_product: dict[str, object] | None = None
    limit: int = 10
    compatibility_warnings: list[str] = field(default_factory=list)
    temperature_accuracy_request: dict | None = None
    ai_suggested_fields: list[str] = field(default_factory=list)
    dismissed_ai_suggestions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        filter_items = (
            list(self.filters.values())
            if isinstance(self.filters, dict)
            else self.filters
        )
        return {
            "category": self.category,
            "structured_facets": self.structured_facets,
            "filters": [item.to_dict() for item in filter_items],
            "filter_groups": [item.to_dict() for item in self.filter_groups],
            "select_fields": self.select_fields,
            "sort": [item.to_dict() for item in self.sort],
            "scenario": self.scenario,
            "search_mode": self.search_mode,
            "reference_product": self.reference_product,
            "limit": self.limit,
            "temperature_accuracy_request": self.temperature_accuracy_request,
            "ai_suggested_fields": self.ai_suggested_fields,
            "dismissed_ai_suggestions": self.dismissed_ai_suggestions,
            "compatibility_warnings": self.compatibility_warnings,
        }


def get_state_facet(state: QueryState, facet_name: str) -> object | None:
    return state.structured_facets.get(facet_name)


def set_state_facet(state: QueryState, facet_name: str, value: object) -> None:
    state.structured_facets[facet_name] = value


def clear_state_facet(state: QueryState, facet_name: str) -> None:
    state.structured_facets.pop(facet_name, None)


def normalize_structured_facets(state: QueryState) -> QueryState:
    if not isinstance(state.structured_facets, dict):
        state.structured_facets = {}
    if not isinstance(state.compatibility_warnings, list):
        state.compatibility_warnings = []
    return state


def canonical_field_key(name: object) -> str:
    """Generate a stable query key from an arbitrary JSON parameter label."""
    text = str(name or "").strip().casefold()
    text = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "_", text).strip("_")
    return text


FIELD_LABELS_ZH = {
    "conductivity_range": "电导率范围",
    "cell_constant": "电极常数",
    "measurement_frequency_range": "测量频率范围",
    "operating_temperature_range": "工作温度范围",
    "storage_temperature_range": "存储温度范围",
    "measurement_range": "测量范围",
    "operating_measurement_range": "工作测量范围",
    "measuring_temperature_range": "温度测量范围",
    "measuring_humidity_range": "湿度测量范围",
    "temperature_sensor_type": "温度传感器类型",
    "temperature_sensor_resistance": "温度传感器电阻",
    "temperature_sensor_accuracy": "温度传感器精度",
    "temperature_coefficient": "温度系数",
    "sensor_technology": "传感器技术",
    "sensor_material": "传感器材料",
    "characteristics_curve": "特性曲线",
    "long_term_stability": "长期稳定性",
    "long_term_drift": "长期漂移",
    "response_time": "响应时间",
    "nominal_resistance": "标称电阻",
    "reference_temperature": "参考温度",
    "tolerance_class": "精度等级",
    "tolerance_class_availability": "可选精度等级",
    "accuracy": "精度",
    "accuracy_class": "精度等级",
    "measurement_accuracy": "测量精度",
    "measurement_resolution": "测量分辨率",
    "recommended_applied_current": "推荐工作电流",
    "measuring_current": "测量电流",
    "wire_construction": "导线结构",
    "wire_material": "导线材料",
    "wire_length": "导线长度",
    "wire_diameter": "导线直径",
    "lead_wire_material": "引线材料",
    "lead_wire_diameter": "引线直径",
    "size": "尺寸",
    "length": "长度",
    "width": "宽度",
    "height": "高度",
    "diameter": "直径",
    "outer_diameter": "外径",
    "inner_diameter": "内径",
    "total_height": "总高度",
    "package_length": "封装长度",
    "package_width": "封装宽度",
    "package_height": "封装高度",
    "housing_length": "外壳长度",
    "sensor_element_length": "传感元件长度",
    "sensor_element_width": "传感元件宽度",
    "package_type": "封装类型",
    "packaging_type": "包装类型",
    "packaging_option": "包装选项",
    "connection_type": "连接类型",
    "connector_type": "连接器类型",
    "process_connector": "过程连接器",
    "output_signal_type": "输出信号类型",
    "output_signal_span": "输出信号范围",
    "output_protocol": "输出协议",
    "digital_interface": "数字接口",
    "signal_form": "信号形式",
    "supply_voltage": "供电电压",
    "operating_voltage": "工作电压",
    "working_voltage": "工作电压",
    "power_supply": "电源",
    "power_requirement": "电源要求",
    "power_consumption": "功耗",
    "supply_current": "供电电流",
    "current_consumption": "电流消耗",
    "sampling_rate": "采样率",
    "readings_per_second": "每秒读数",
    "chemical_resistance": "耐化学性",
    "maximal_allowed_pressure": "最大允许压力",
    "max_operating_pressure": "最大工作压力",
    "pressure_drop": "压降",
    "force_range": "力测量范围",
    "mass_flow_range": "质量流量范围",
    "minimum_flow_rate": "最小流量",
    "maximum_flow_rate": "最大流量",
    "recommended_flow_rate": "推荐流量",
    "flow_direction": "流动方向",
    "measured_medium": "被测介质",
    "humidity": "湿度",
    "ambient_humidity": "环境湿度",
    "operating_humidity_range": "工作湿度范围",
    "drift": "漂移",
    "repeatability": "重复性",
    "reproducibility": "再现性",
    "hysteresis": "迟滞",
    "sensitivity": "灵敏度",
    "typical_sensitivity": "典型灵敏度",
    "material": "材料",
    "substrate_material": "基板材料",
    "substrate_thickness": "基板厚度",
    "pcb_material": "PCB材料",
    "pcb_thickness": "PCB厚度",
    "mounting": "安装方式",
    "housing": "外壳",
    "ingress_protection": "防护等级",
    "weight": "重量",
}


def field_display_label(field: str, original_label: object = None) -> str:
    """Return a deterministic Chinese-first UI label with the source label retained."""
    original = str(original_label or field).strip()
    chinese = FIELD_LABELS_ZH.get(field)
    if not chinese:
        return original
    if canonical_field_key(original) == canonical_field_key(chinese):
        return chinese
    return f"{chinese}（{original}）"


def canonical_operator(value: object) -> str:
    operator = str(value or "=").strip().casefold()
    return OPERATOR_ALIASES.get(operator, operator)


def _source_numbers(value: object) -> list[float]:
    if isinstance(value, (list, tuple)):
        return [number for item in value for number in _source_numbers(item)]
    text = str(value if value is not None else "").replace("−", "-")
    # A hyphen after a temperature unit is an interval separator, not the
    # sign of the next endpoint. A genuine second minus remains intact.
    text = re.sub(r"(℃|摄氏度|°\s*C|\bC)\s*-\s*(?=[+-]?\d)", r"\1 ~ ", text, flags=re.I)
    return [float(item) for item in re.findall(r"[-+]?\d+(?:\.\d+)?", text)]


def _normalize_range_intent(operation: FilterOperation) -> FilterOperation:
    """Do not let a single user point acquire an invented range endpoint."""
    if operation.operator != "covers" or not operation.source_text:
        return operation
    source_numbers = _source_numbers(operation.source_text)
    value_numbers = _source_numbers(operation.value)
    if len(source_numbers) == 1 and len(value_numbers) >= 2:
        operation.operator = "contains"
        operation.value = source_numbers[0]
    elif len(source_numbers) == 1 and len(value_numbers) == 1:
        operation.operator = "contains"
    return operation


def _merge_split_range_operations(
    operations: list[FilterOperation],
    question: str = "",
) -> list[FilterOperation]:
    """Merge scalar endpoints that the user explicitly stated as one range."""
    explicit_pairs: list[tuple[float, float]] = []
    number = r"([-+]?\d+(?:\.\d+)?)"
    text = str(question or "")
    pair_patterns = (
        rf"{number}\s*(?:°?C|℃|%RH|mm|cm|m)?\s*(?:到|至|~|～|–|—)\s*{number}",
        rf"(?:from|between)\s*{number}\s*(?:°?C|℃|%RH|mm|cm|m)?\s*(?:to|and)\s*{number}",
        rf"(?:包含|覆盖)\s*{number}\s*(?:°?C|℃|%RH|mm|cm|m)?\s*(?:和|及|与)\s*{number}",
    )
    for pattern in pair_patterns:
        explicit_pairs.extend(
            (float(left), float(right))
            for left, right in re.findall(pattern, text, re.IGNORECASE)
        )
    merged: list[FilterOperation] = []
    consumed: set[int] = set()
    for index, operation in enumerate(operations):
        if index in consumed:
            continue
        value_numbers = _source_numbers(operation.value)
        source_numbers = _source_numbers(operation.source_text)
        if operation.operator not in {"contains", "covers"} or len(value_numbers) != 1:
            merged.append(operation)
            continue
        value = value_numbers[0]
        question_pair = next(
            (
                pair for pair in explicit_pairs
                if value in pair
                and any(
                    peer.field == operation.field
                    and peer.operator in {"contains", "covers"}
                    and peer.unit == operation.unit
                    and len(_source_numbers(peer.value)) == 1
                    and _source_numbers(peer.value)[0] in pair
                    and _source_numbers(peer.value)[0] != value
                    for peer in operations
                )
            ),
            None,
        )
        peers = [
            (peer_index, peer)
            for peer_index, peer in enumerate(operations)
            if peer_index not in consumed
            and peer.field == operation.field
            and peer.operator in {"contains", "covers"}
            and peer.unit == operation.unit
            and len(_source_numbers(peer.value)) == 1
            and (
                peer.source_text == operation.source_text
                or question_pair is not None and _source_numbers(peer.value)[0] in question_pair
            )
        ]
        if len(peers) >= 2:
            values = [_source_numbers(peer.value)[0] for _, peer in peers]
            merged.append(
                FilterOperation(
                    field=operation.field,
                    operator="covers",
                    value=[min(values), max(values)],
                    unit=operation.unit,
                    action=operation.action,
                    source_text=(
                        question if question_pair is not None
                        else operation.source_text
                    ),
                )
            )
            consumed.update(peer_index for peer_index, _ in peers)
        else:
            # A planner sometimes emits only one endpoint even though its own
            # source_text contains one explicit two-ended interval. Recover
            # both user-written endpoints rather than silently weakening the
            # request to a point containment check.
            if len(source_numbers) == 2:
                operation.operator = "covers"
                operation.value = [min(source_numbers), max(source_numbers)]
            else:
                operation.operator = "contains"
            merged.append(operation)
    return merged


def _recover_explicit_range_semantics(
    question: str,
    plan: QueryPlan,
    registry: dict[str, dict],
) -> QueryPlan:
    """Recover range point and endpoint requirements stated explicitly."""
    text = str(question or "")
    field = "operating_temperature_range"

    upper_match = re.search(
        r"(?:工作|运行|操作)?温度(?:范围)?(?:的)?上限\s*"
        r"(?:不低于|至少|大于等于|>=)\s*([-+]?\d+(?:\.\d+)?)\s*(?:°?C|℃)",
        text,
        re.IGNORECASE,
    )
    point_match = re.search(
        r"(?:工作|运行|操作)?温度(?:范围)?\s*"
        r"(?:包含|含有|覆盖)\s*([-+]?\d+(?:\.\d+)?)\s*(?:°?C|℃)",
        text,
        re.IGNORECASE,
    )

    if upper_match and field in registry:
        value = float(upper_match.group(1))
        value = int(value) if value.is_integer() else value
        replaced = False
        for operation in plan.operations:
            if operation.field == field:
                operation.operator = "max>="
                operation.value = value
                operation.unit = operation.unit or "°C"
                operation.source_text = upper_match.group(0)
                replaced = True
        if not replaced:
            plan.operations.append(FilterOperation(
                field=field, operator="max>=", value=value, unit="°C",
                action="replace", source_text=upper_match.group(0),
            ))
    elif point_match and field in registry and not any(op.field == field for op in plan.operations):
        value = float(point_match.group(1))
        value = int(value) if value.is_integer() else value
        plan.operations.append(FilterOperation(
            field=field, operator="contains", value=value, unit="°C",
            action="replace", source_text=point_match.group(0),
        ))

    # Humidity ranges are frequently emitted by the planner with only the
    # upper endpoint in source_text. Recover both endpoints from the user's
    # complete sentence when the request explicitly describes a range.
    humidity_match = re.search(
        r"(?:测量|湿度)?范围.{0,8}?(?:覆盖|包含|从)?\s*"
        r"([-+]?\d+(?:\.\d+)?)\s*%?\s*RH\s*(?:到|至|[-~～–—])\s*"
        r"([-+]?\d+(?:\.\d+)?)\s*%?\s*RH",
        text,
        re.IGNORECASE,
    )
    if humidity_match and "measuring_humidity_range" in registry:
        bounds = sorted(float(humidity_match.group(index)) for index in (1, 2))
        bounds = [int(value) if value.is_integer() else value for value in bounds]
        replacement = FilterOperation(
            field="measuring_humidity_range",
            operator="covers",
            value=bounds,
            unit="% RH",
            action="replace",
            source_text=humidity_match.group(0),
        )
        plan.operations = [
            operation for operation in plan.operations
            if operation.field != "measuring_humidity_range"
        ]
        for group in plan.filter_groups:
            group.conditions = [
                operation for operation in group.conditions
                if operation.field != "measuring_humidity_range"
            ]
        plan.filter_groups = [group for group in plan.filter_groups if group.conditions]
        plan.operations.append(replacement)

    # Force Range is stored as an explicit [minimum, maximum] interval. Keep
    # both endpoints when the user asks the product range to cover 0..X N.
    force_match = re.search(
        r"(?:力)?量程.{0,8}?(?:覆盖|包含|从)?\s*0(?:\.0+)?\s*N?\s*"
        r"(?:到|至|[-~～–—])\s*([-+]?\d+(?:\.\d+)?)\s*N",
        text,
        re.IGNORECASE,
    )
    if force_match and "force_range" in registry:
        upper = float(force_match.group(1))
        upper = int(upper) if upper.is_integer() else upper
        replacement = FilterOperation(
            field="force_range",
            operator="covers",
            value=[0, upper],
            unit="N",
            action="replace",
            source_text=force_match.group(0),
        )
        plan.operations = [op for op in plan.operations if op.field != "force_range"]
        for group in plan.filter_groups:
            group.conditions = [op for op in group.conditions if op.field != "force_range"]
        plan.filter_groups = [group for group in plan.filter_groups if group.conditions]
        plan.operations.append(replacement)

    # Maximum pressure and maximum supply voltage are unrelated physical
    # quantities. Never silently substitute the voltage field when pressure
    # was requested and the catalog has no matching pressure field.
    maximum_pressure_requested = bool(
        re.search(r"最大(?:工作|允许|额定)?压力|max(?:imum)?\s+pressure", text, re.IGNORECASE)
    )
    if maximum_pressure_requested:
        plan.select_fields = [
            field for field in plan.select_fields
            if field != "maximal_supply_voltage"
        ]
        plan.sort = [
            operation for operation in plan.sort
            if operation.field != "maximal_supply_voltage"
        ]
        plan.operations = [
            operation for operation in plan.operations
            if operation.field != "maximal_supply_voltage"
        ]
        for group in plan.filter_groups:
            group.conditions = [
                operation for operation in group.conditions
                if operation.field != "maximal_supply_voltage"
            ]
        plan.filter_groups = [group for group in plan.filter_groups if group.conditions]

    # A field requested only for display must stay in select_fields. Remove a
    # categorical value guessed by the planner when that value never appears
    # in the user's text.
    display_cue = re.compile(r"显示|展示|列出|给出|说明|show|display|list", re.IGNORECASE)
    display_fields = set(plan.select_fields)
    retained = []
    for operation in plan.operations:
        value_text = str(operation.value or "").strip()
        source = str(operation.source_text or "")
        guessed_display_value = (
            operation.field in display_fields
            and (display_cue.search(source) or display_cue.search(text))
            and value_text
            and value_text.casefold() not in text.casefold()
        )
        if not guessed_display_value:
            retained.append(operation)
    plan.operations = retained
    for group in plan.filter_groups:
        group.conditions = [
            operation for operation in group.conditions
            if not (
                operation.field in display_fields
                and (
                    display_cue.search(str(operation.source_text or ""))
                    or display_cue.search(text)
                )
                and str(operation.value or "").strip()
                and str(operation.value).casefold() not in text.casefold()
            )
        ]
    plan.filter_groups = [group for group in plan.filter_groups if group.conditions]
    return plan


def build_field_registry(
    manifest: dict, category: str | None = None, structured_facets: dict | None = None,
) -> dict[str, dict]:
    """Discover reviewed, executable fields in the complete current scope."""
    from filter_contract import catalog_for_products
    from product_filter_v2 import load_scope_products

    catalog = catalog_for_products(load_scope_products(manifest, category, structured_facets or {}), category)
    return {key: meta for key, meta in catalog.items() if not meta.get("conflicting_alias_records")}


def presentation_field_registry(manifest: dict, category: str | None = None) -> dict[str, dict]:
    """A missing source prevents queries, but cannot prevent rendering supplied evidence."""
    from filter_contract import FilterCatalogUnavailable

    try:
        return build_field_registry(manifest, category)
    except (FilterCatalogUnavailable, OSError, ValueError):
        return {}


def _extract_json(text: str) -> dict:
    text = text.strip()
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            return {}
        value = json.loads(match.group(0))
        return value if isinstance(value, dict) else {}


def _flow_medium_evidence(text: object) -> bool:
    source = str(text or "").casefold()
    # Application names do not independently authorize a medium hard filter.
    # An explicit additional "liquid/water" measurement phrase still can.
    source = re.sub(r'废水|污水|waste[ -]?water', '', source)
    if re.search(r"耐.{0,4}(?:腐蚀|侵蚀)|腐蚀|corrosion|corrosive", source) and not re.search(
        r"测量|被测|测介质|measurement\s+medium|measured\s+medium", source
    ):
        return False
    value = r"液体|水|油|气体|空气|liquid|water|oil|gas|air"
    owner = r"测量|被测|测|介质|流量|medium|media|flow"
    return bool(
        re.search(rf"(?:{owner}).{{0,8}}(?:{value})|(?:{value}).{{0,8}}(?:{owner})", source)
        or re.search(r"(?:用于|适用于)\s*(?:气体|空气|液体)", source)
        or (re.search(r"取消|删除|改成|换成|remove|clear|replace", source)
            and re.search(rf"{value}|介质|medium|media", source))
    )


def _explicit_flow_media(text: str) -> set[str]:
    if not _flow_medium_evidence(text):
        return set()
    clean = re.sub(r"油雾|油雾气溶胶|oil[- ]mist", "", text.casefold())
    return {canonical for alias, canonical in FLOW_MEDIUM_ALIASES.items()
            if re.search(rf"(?<![a-z]){re.escape(alias)}(?![a-z])", clean)}


def _same_medium(existing: object, proposed: object) -> bool:
    return existing == proposed or existing == [proposed] or existing == (proposed,)


def _flow_medium_value(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    return FLOW_MEDIUM_ALIASES.get(value.strip().casefold())


def _canonical_subcategory(category: str | None, value: object) -> str | None:
    from catalog_scope import normalize_planner_subcategory

    canonical = normalize_planner_subcategory(category, value)
    if canonical is None and category == "temperature_sensor":
        from temperature_subcategory import resolve_temperature_subcategory

        resolved = resolve_temperature_subcategory(str(value or ""))
        if resolved.status == "resolved":
            canonical = resolved.subcategory
    return canonical


def _product_form_artifact(category: str | None, operation: FilterOperation) -> bool:
    """Return true for generic product-form text misfiled as an identity filter."""
    if operation.field not in {"product_name", "model_name"}:
        return False
    candidates = (operation.value, operation.source_text)
    return any(_canonical_subcategory(category, value) for value in candidates if value)


def _preserve_explicit_catalog_facets(question: str, category: str | None, plan: QueryPlan,
                                      active_medium=None) -> QueryPlan:
    """Recover explicit product form and Flow medium when the planner omits them."""
    from catalog_scope import CATALOG_SCOPE_REGISTRY

    config = CATALOG_SCOPE_REGISTRY.get(str(category or ""))
    text = str(question or "").casefold()
    removing = bool(re.search(r"取消|删除|去掉|移除|清除|不要|remove|clear", text))
    retained = []
    for operation in plan.operations:
        if operation.field == "subcategory":
            canonical = _canonical_subcategory(category, operation.value)
            if canonical:
                if operation.action in {"remove", "clear"}:
                    plan.subcategory_action = operation.action
                else:
                    plan.subcategory = canonical
                    plan.subcategory_action = "replace"
            # Product form is a catalog facet, never a technical filter.
            continue
        retained.append(operation)
    plan.operations = retained
    retained_groups = []
    for group in plan.filter_groups:
        if group.conditions and all(item.field == "subcategory" for item in group.conditions):
            values = [_canonical_subcategory(category, item.value) for item in group.conditions]
            if all(values):
                canonical_values = list(dict.fromkeys(values))
                plan.subcategory = canonical_values[0] if len(canonical_values) == 1 else canonical_values
                plan.subcategory_action = "replace"
            continue
        retained_groups.append(group)
    plan.filter_groups = retained_groups
    if category == "temperature_sensor":
        from temperature_subcategory import resolve_temperature_subcategory

        temperature_form = resolve_temperature_subcategory(question)
        if temperature_form.status == "clear":
            plan.subcategory_action = "clear"
        elif temperature_form.status == "resolved" and temperature_form.subcategory:
            if removing:
                plan.subcategory_action = "remove"
            else:
                plan.subcategory = temperature_form.subcategory
                plan.subcategory_action = "replace"
    if config:
        positive_matches = set()
        negative_matches = set()
        for canonical in config.subcategories.canonical_values:
            aliases = (canonical, *config.subcategories.aliases.get(canonical, ()))
            for alias in aliases:
                for match in re.finditer(rf"(?<![a-z]){re.escape(alias.casefold())}(?![a-z])", text):
                    prefix = text[max(0, match.start() - 12):match.start()]
                    if re.search(r"(?:不要|不需要|排除|取消|删除|去掉|移除|remove|exclude)\s*[^，,。;；]{0,6}$", prefix):
                        negative_matches.add(canonical)
                    else:
                        positive_matches.add(canonical)
        if len(positive_matches) == 1:
            plan.subcategory = next(iter(positive_matches))
            plan.subcategory_action = "replace"
        elif not positive_matches and len(negative_matches) == 1:
            plan.subcategory_action = "remove"
    if category == "flow_sensor" and _flow_medium_evidence(question):
        values = _explicit_flow_media(question)
        if ((len(values) == 1 or (removing and "介质" in text))
                and (removing or not _same_medium(active_medium, next(iter(values), None)))
                and not any(op.field == "measurement_medium" for op in plan.operations)):
            plan.operations.append(FilterOperation(
                field="measurement_medium", value=next(iter(values)) if len(values) == 1 else None,
                action="remove" if removing else "replace",
                source_text=question,
            ))
    if plan.subcategory:
        plan.operations = [
            operation for operation in plan.operations
            if not _product_form_artifact(category, operation)
        ]
        for group in plan.filter_groups:
            group.conditions = [
                operation for operation in group.conditions
                if not _product_form_artifact(category, operation)
            ]
        plan.filter_groups = [group for group in plan.filter_groups if group.conditions]
    return plan


def _filter_operation_error(operation: FilterOperation, meta: dict | None = None) -> str | None:
    """Validate operands, not just an operator's spelling. Never guess a value."""
    if not operation.field or operation.action not in ALLOWED_ACTIONS:
        return "INVALID_FIELD_OR_ACTION"
    if operation.action in {"remove", "clear"}:
        return None
    if operation.operator not in ALLOWED_OPERATORS:
        return "UNKNOWN_OPERATOR"
    value = operation.value
    def number(v):
        return (not isinstance(v, bool) and isinstance(v, (int, float, str))
                and bool(re.fullmatch(r"\s*[+-]?\d+(?:\.\d+)?\s*", str(v)))
                and isfinite(float(v)))
    if isinstance(value, bool):
        boolean_contract = meta is None or any(str(v).casefold() in {'true', 'false', 'yes', 'no'} for v in meta.get('enum_values', []) + meta.get('examples', []))
        return None if operation.operator in {'=', '!='} and boolean_contract and not operation.unit else "INVALID_BOOLEAN_OPERAND"
    if value is None or isinstance(value, dict) or (isinstance(value, str) and not value.strip()):
        return "INVALID_VALUE"
    if isinstance(value, float) and not isfinite(value):
        return "INVALID_VALUE"
    if operation.unit is not None and not isinstance(operation.unit, str):
        return "INVALID_UNIT_TYPE"
    if meta is not None and "units" in meta and operation.unit:
        from product_filter_v2 import _normalized_unit, _unit_info
        units = meta.get("units", [])
        requested = _normalized_unit(operation.unit)
        info = _unit_info(operation.unit)
        if not any(requested == _normalized_unit(u) or
                   (info and _unit_info(u) and info[0] == _unit_info(u)[0]) for u in units):
            return "INCOMPATIBLE_UNIT"
    numeric_ops = {"<", "<=", ">", ">=", "max>=", "max<=", "min>=", "min<="}
    if operation.operator in numeric_ops and not number(value):
        return "NUMERIC_OPERAND_REQUIRED"
    if operation.operator == "covers":
        if not (number(value) or (isinstance(value, (list, tuple)) and len(value) == 2
                and all(number(v) for v in value) and float(value[0]) <= float(value[1]))):
            return "INVALID_RANGE_OPERAND"
    elif isinstance(value, (list, tuple)):
        if operation.operator != "in" or not value:
            return "INVALID_LIST_OPERAND"
        if any(v is None or isinstance(v, (bool, dict, list, tuple)) or v == "" for v in value):
            return "INVALID_LIST_OPERAND"
    if meta is not None:
        range_field = any(str(v).lstrip().startswith("[") for v in meta.get("examples", []))
        if range_field and operation.operator == "contains" and not number(value):
            return "NUMERIC_OPERAND_REQUIRED"
        if operation.operator in {"=", "!=", "in"} and meta.get("units"):
            vocabulary = meta.get("enum_values", []) + meta.get("examples", [])
            for item in value if isinstance(value, (list, tuple)) else [value]:
                if not number(item) and str(item) not in vocabulary:
                    return "UNSUPPORTED_CATALOG_LITERAL"
    if (meta is not None and operation.source_text and not _source_numbers(operation.source_text)
            and (number(value) or re.search(r"^[<>≤≥±]\s*\d", str(value)))):
        return "UNSUPPORTED_QUANTIFICATION"
    return None


def validate_plan_operations(plan: QueryPlan, registry: dict | None = None, question: str | None = None) -> QueryPlan:
    """Invalid patches are atomic: retain diagnostics and apply none of the patch."""
    errors = list(plan.raw.get("operation_validation", {}).get("errors", []))
    units = [(operation, None) for operation in plan.operations]
    units.extend((operation, group.group_id) for group in plan.filter_groups for operation in group.conditions)
    for operation, group_id in units:
        meta = registry.get(operation.field) if registry is not None else None
        if registry is not None and meta is None:
            reason = "UNKNOWN_FIELD"
        elif meta and meta.get("operators"):
            from product_filter_v2 import operation_contract_error
            reason = operation_contract_error(operation, meta)
        else:
            reason = _filter_operation_error(operation, meta)
        if (not reason and question is not None and registry is not None
                and registry.get(operation.field, {}).get('units')
                and operation.action not in {'clear', 'remove'}):
            value = operation.value
            quantitative = (isinstance(value, (int, float, list, tuple)) and not isinstance(value, bool)) or bool(re.match(r'\s*[<>≤≥±]?\s*[+-]?\d', str(value)))
            if quantitative and not set(_source_numbers(value)).issubset(set(_source_numbers(question))):
                reason = 'UNSUPPORTED_QUANTIFICATION'
        item = {"reason": reason, "operation": operation.to_dict()}
        if group_id is not None:
            item['group_id'] = group_id
        if reason and item not in errors:
            errors.append(item)
    previous = plan.raw.get('operation_validation', {})
    plan.raw["operation_validation"] = {**previous, "status": "rejected" if errors else "pass", "errors": errors}
    return plan


def normalize_plan(
    payload: dict,
    field_registry: dict[str, dict] | None = None,
    allowed_categories: set[str] | None = None,
    planner_category: str | None = None,
    *, question: str | None = None, active_medium=None,
) -> QueryPlan:
    target = payload.get("target_entity") or {}
    category = target.get("category") or payload.get("category")
    if allowed_categories is not None and category not in allowed_categories:
        category = None
    operations = []
    registry = field_registry or {}
    validation_errors = deepcopy(payload.get('qualitative_rejections') or [])
    for fragment in payload.get("unresolved_requirements", []):
        if isinstance(fragment, str) and fragment.strip():
            validation_errors.append({"reason": "UNRESOLVED_REQUIREMENT", "operation": None,
                                      "source_text": fragment.strip()})
    medium_noops = []
    raw_flat = payload.get("operations") or payload.get("state_operations") or []
    flat_medium_count = sum(
        isinstance(op, dict) and canonical_field_key((op.get("filter") or op).get("field")) in FLOW_MEDIUM_FIELDS
        for op in raw_flat if isinstance(op, dict) and (not op.get("filter") or isinstance(op["filter"], dict))
    )
    current_group = None
    def reject(raw, reason):
        error = {"reason": reason, "operation": deepcopy(raw)}
        if current_group is not None:
            error['group_id'] = current_group
        validation_errors.append(error)
        return None
    from catalog_scope import normalize_planner_subcategory
    from filter_contract import resolve_field

    raw_subcategory = payload.get("subcategory")
    subcategory = normalize_planner_subcategory(planner_category, raw_subcategory)
    subcategory_action = str(payload.get("subcategory_action") or "keep").casefold()
    if subcategory_action not in {"keep", "replace", "remove", "clear"}:
        subcategory_action = "keep"
    if raw_subcategory not in (None, "") and subcategory is None:
        subcategory_action = "keep"

    def normalize_filter(raw: dict, default_action: str = "replace") -> FilterOperation | None:
        nested = raw.get("filter") if isinstance(raw.get("filter"), dict) else raw
        field_name = str(nested.get("field") or "").strip()
        if planner_category == "flow_sensor" and canonical_field_key(field_name) in FLOW_MEDIUM_FIELDS:
            field_name = "measurement_medium"
        canonical, resolution_error = resolve_field(field_name, registry)
        action = str(raw.get("action") or nested.get("action") or default_action)
        operator = canonical_operator(nested.get("operator"))
        if canonical is None:
            return reject(raw, resolution_error)
        if action not in ALLOWED_ACTIONS:
            return reject(raw, "INVALID_ACTION")
        if action not in {"remove", "clear"} and operator not in ALLOWED_OPERATORS:
            return reject(raw, "UNKNOWN_OPERATOR")
        raw_value = nested.get("value")
        def is_numeric_literal(value: object) -> bool:
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return True
            return bool(re.fullmatch(r"\s*[-+]?\d+(?:\.\d+)?\s*", str(value)))

        numeric_value = is_numeric_literal(raw_value) or (
            isinstance(raw_value, (list, tuple))
            and bool(raw_value)
            and all(is_numeric_literal(item) for item in raw_value)
        )
        source_text = str(nested.get("source_text") or "").strip()
        if canonical == "measurement_medium":
            if planner_category != "flow_sensor":
                return reject(raw, "INVALID_MEDIUM_EVIDENCE")
            if nested.get("unit"):
                return reject(raw, "INVALID_UNIT")
            if action not in {"remove", "clear"}:
                if operator != "=":
                    return reject(raw, "INVALID_MEDIUM_OPERATOR")
                medium_value = _flow_medium_value(nested.get("value"))
                if medium_value is None:
                    return reject(raw, "INVALID_MEDIUM_VALUE")
                if (current_group is None and flat_medium_count == 1 and not payload.get("reset")
                        and not payload.get("filter_groups")
                        and _same_medium(active_medium, medium_value)):
                    medium_noops.append(deepcopy(raw))
                    return None
                source_media = _explicit_flow_media(source_text)
                question_media = _explicit_flow_media(question or "")
                if question is not None and medium_value not in question_media:
                    return reject(raw, "INVALID_MEDIUM_EVIDENCE")
                if medium_value not in source_media:
                    if current_group is not None or question_media != {medium_value}:
                        return reject(raw, "INVALID_MEDIUM_EVIDENCE")
                    source_text = question
                nested = {**nested, "value": medium_value}
            elif not _flow_medium_evidence(question if question is not None else source_text):
                return reject(raw, "INVALID_MEDIUM_EVIDENCE")
            elif question is not None and not re.search(r"取消|删除|去掉|移除|清除|remove|clear", question, re.I):
                return reject(raw, "INVALID_MEDIUM_EVIDENCE")
        qualified_number = isinstance(raw_value, str) and re.match(r"^[<>≤≥±]\s*\d", raw_value)
        if (numeric_value or qualified_number) and source_text and not _source_numbers(source_text):
            return reject(raw, "UNSUPPORTED_QUANTIFICATION")
        operation = _normalize_range_intent(
            FilterOperation(
                field=canonical,
                operator=operator,
                value=nested.get("value"),
                unit=nested.get("unit"),
                action=action,
                source_text=source_text,
            )
        )
        meta = registry[canonical]
        if meta.get("operators"):
            from product_filter_v2 import operation_contract_error
            reason = operation_contract_error(operation, meta)
        else:
            reason = _filter_operation_error(operation, meta)
        return reject(raw, reason) if reason else operation

    raw_operations = payload.get("operations") or payload.get("state_operations") or []
    for raw in raw_operations:
        if not isinstance(raw, dict):
            reject(raw, "INVALID_OPERATION_TYPE")
            continue
        operation = normalize_filter(raw)
        if operation:
            operations.append(operation)
    operations = _merge_split_range_operations(operations)

    filter_groups = []
    for index, raw_group in enumerate(payload.get("filter_groups") or []):
        current_group = str(raw_group.get('group_id') or f'group_{index + 1}') if isinstance(raw_group, dict) else f'group_{index + 1}'
        if not isinstance(raw_group, dict):
            reject(raw_group, "INVALID_GROUP_TYPE")
            continue
        action = str(raw_group.get("action") or "add")
        logic = str(raw_group.get("logic") or "or").casefold()
        if action not in ALLOWED_ACTIONS or logic != "or":
            reject(raw_group, "INVALID_GROUP_ACTION_OR_LOGIC")
            continue
        group_id = str(raw_group.get("group_id") or f"group_{index + 1}").strip()
        conditions = []
        raw_conditions = raw_group.get("conditions")
        if raw_conditions is None:
            # Accept the common planner alias while keeping ``conditions`` as
            # the canonical public schema emitted by QueryPlan.to_dict().
            raw_conditions = raw_group.get("filters")
        if raw_conditions is not None and not isinstance(raw_conditions, list):
            reject(raw_group, "INVALID_GROUP_CONDITIONS")
            continue
        for raw_condition in raw_conditions or []:
            if not isinstance(raw_condition, dict):
                reject(raw_condition, "INVALID_OPERATION_TYPE")
                continue
            condition = normalize_filter(raw_condition, default_action="add")
            if condition:
                condition.action = "add"
                conditions.append(condition)
        if action in {"remove", "clear"} or conditions:
            filter_groups.append(
                FilterGroup(
                    group_id=group_id,
                    conditions=conditions,
                    logic="or",
                    action=action,
                    source_text=str(raw_group.get("source_text") or "").strip(),
                )
            )
    current_group = None
    select_fields = []
    for raw_field in payload.get("select_fields") or []:
        matched, _ = resolve_field(raw_field, registry)
        if matched and matched not in select_fields:
            select_fields.append(matched)
    sort = []
    for raw_sort in payload.get("sort") or []:
        if not isinstance(raw_sort, dict):
            continue
        raw_field = str(raw_sort.get("field") or "")
        matched, _ = resolve_field(raw_field, registry)
        direction = str(raw_sort.get("direction") or "asc").casefold()
        metric = str(raw_sort.get("metric") or "value").casefold()
        if matched and direction in {"asc", "desc"} and metric in {
            "value", "min", "max", "span"
        }:
            sort.append(SortOperation(matched, direction, metric))
    scenario_obj = payload.get("scenario")
    if isinstance(scenario_obj, dict):
        scenario = str(scenario_obj.get("description") or "").strip()
        if not scenario:
            scenario = "；".join(
                str(value).strip()
                for value in scenario_obj.values()
                if value is not None and str(value).strip()
            )
    elif isinstance(scenario_obj, (list, tuple)):
        scenario_parts = []
        for item in scenario_obj:
            if isinstance(item, dict):
                value = next(
                    (
                        item.get(key)
                        for key in ("description", "source_text", "value", "application_context")
                        if item.get(key) is not None and str(item.get(key)).strip()
                    ),
                    None,
                )
            else:
                value = item
            rendered = str(value or "").strip()
            if rendered and rendered not in scenario_parts:
                scenario_parts.append(rendered)
        scenario = "；".join(scenario_parts)
    else:
        scenario = str(scenario_obj or "").strip()
    scenario = scenario or None
    try:
        limit = max(1, min(50, int(payload.get("limit", 10))))
    except (TypeError, ValueError):
        limit = 10
    try:
        confidence = max(0.0, min(1.0, float(payload.get("confidence", 0))))
    except (TypeError, ValueError):
        confidence = 0.0
    raw_ambiguities = payload.get("ambiguities")
    if raw_ambiguities is None:
        raw_ambiguities = []
    elif not isinstance(raw_ambiguities, (list, tuple, set)):
        raw_ambiguities = [raw_ambiguities]
    scenario_action = str(payload.get("scenario_action") or "keep").casefold()
    if scenario_action not in {"keep", "replace", "remove", "transient"}:
        scenario_action = "keep"
    normalized = QueryPlan(
        category=category,
        subcategory=subcategory,
        subcategory_action=subcategory_action,
        operations=operations,
        filter_groups=filter_groups,
        select_fields=select_fields,
        sort=sort,
        scenario=scenario,
        scenario_action=scenario_action,
        limit=limit,
        reset=bool(payload.get("reset", False)),
        confidence=confidence,
        ambiguities=[
            str(x)
            for x in raw_ambiguities
            if str(x).strip()
        ],
        raw=payload,
    )
    if medium_noops:
        normalized.raw["medium_noops"] = medium_noops
    normalized.raw["operation_validation"] = {"status": "rejected" if validation_errors else "pass", "errors": validation_errors}
    return validate_plan_operations(normalized, registry)


def enforce_standard_designation_constraints(
    question: str,
    plan: QueryPlan,
    registry: dict[str, dict],
) -> QueryPlan:
    """Deterministically expand formally encoded RTD material/resistance names."""
    matches = list(RTD_DESIGNATION_RE.finditer(question or ""))
    if not matches or not {"sensor_material", "nominal_resistance"} <= set(registry):
        return plan

    materials = {
        RTD_MATERIAL_SYMBOLS[match.group("symbol").casefold()]
        for match in matches
    }
    available_materials = {
        str(value).casefold()
        for value in registry["sensor_material"].get("enum_values", [])
    }
    if len(materials) != 1 or any(
        material.casefold() not in available_materials for material in materials
    ):
        return plan

    material = next(iter(materials))
    if plan.category is None:
        plan.category = "temperature_sensor"
    resistances = list(
        dict.fromkeys(
            float(match.group("resistance"))
            for match in matches
        )
    )
    explicit_reference = re.search(
        r'(\d+(?:\.\d+)?)\s*(?:Ω|ohms?|欧姆)\s*(?:@|在|at)\s*0\s*(?:°\s*C|℃|摄氏度)',
        question, re.IGNORECASE,
    )
    if explicit_reference:
        # A named Ni1000 curve is not permission to overwrite 891Ω@0°C.
        resistances = [float(explicit_reference[1])]
        plan.raw['explicit_resistance_reference'] = explicit_reference.group(0)
    resistances = [int(value) if value.is_integer() else value for value in resistances]
    source_text = "、".join(match.group(0) for match in matches)
    target_fields = {"sensor_material", "nominal_resistance"}
    if explicit_reference:
        # The reference belongs to the nominal-resistance fact ("at 0°C"),
        # not to an unrelated standalone Reference Temperature property.
        target_fields |= {'reference_temperature', 'sensor_technology'}
    plan.operations = [
        operation for operation in plan.operations if operation.field not in target_fields
    ]
    plan.filter_groups = [
        group
        for group in plan.filter_groups
        if not any(condition.field in target_fields for condition in group.conditions)
    ]
    plan.operations.append(
        FilterOperation(
            field="sensor_material",
            operator="=",
            value=material,
            action="replace",
            source_text=source_text,
        )
    )
    if len(resistances) == 1:
        plan.operations.append(
            FilterOperation(
                field="nominal_resistance",
                operator="=",
                value=resistances[0],
                unit="Ω",
                action="replace",
                source_text=explicit_reference.group(0) if explicit_reference else source_text,
            )
        )
    else:
        plan.filter_groups.append(
            FilterGroup(
                group_id="standard_rtd_nominal_resistance",
                logic="or",
                conditions=[
                    FilterOperation(
                        field="nominal_resistance",
                        operator="=",
                        value=value,
                        unit="Ω",
                        action="replace",
                        source_text=source_text,
                    )
                    for value in resistances
                ],
                action="replace",
            )
        )
    plan.raw["standard_designations"] = [match.group(0) for match in matches]
    return plan


def enforce_tolerance_class_constraints(
    question: str,
    plan: QueryPlan,
    registry: dict[str, dict],
) -> QueryPlan:
    """Normalize IEC-style class names against the catalog's heterogeneous labels."""
    match = TOLERANCE_CLASS_RE.search(question or "")
    if not match or "tolerance_class" not in registry:
        return plan
    requested_class = (match.group("class_en") or match.group("class_zh")).upper()
    threshold = TOLERANCE_CLASS_LIMITS[requested_class]
    include_gost = "gost" in (question or "").casefold()
    accepted = []
    for raw_value in registry["tolerance_class"].get("enum_values", []):
        value = str(raw_value).strip()
        folded = value.casefold()
        if "gost" in folded and not include_gost:
            continue
        if not include_gost:
            from temperature_accuracy_canonical import normalize_accuracy
            canonical = normalize_accuracy(value, 'PLATINUM')
            if not canonical['iec_rule_code']:
                continue
        f_match = re.search(r"\bf\s*(0\.\d+)\b", value, re.IGNORECASE)
        class_match = re.search(r"\bclass\s*(AA|A|B|C)\b", value, re.IGNORECASE)
        qualifies = bool(f_match and float(f_match.group(1)) <= threshold)
        if class_match:
            class_limit = TOLERANCE_CLASS_LIMITS[class_match.group(1).upper()]
            qualifies = qualifies or class_limit <= threshold
        if qualifies and value not in accepted:
            accepted.append(value)
    if not accepted:
        return plan

    plan.operations = [
        operation for operation in plan.operations if operation.field != "tolerance_class"
    ]
    plan.filter_groups = [
        group
        for group in plan.filter_groups
        if not any(condition.field == "tolerance_class" for condition in group.conditions)
    ]
    plan.filter_groups.append(
        FilterGroup(
            group_id="standard_tolerance_class",
            logic="or",
            conditions=[
                FilterOperation(
                    field="tolerance_class",
                    operator="=",
                    value=value,
                    action="replace",
                    source_text=match.group(0),
                )
                for value in accepted
            ],
            action="replace",
        )
    )
    plan.raw["standard_tolerance_class"] = {
        "requested": requested_class,
        "accepted_values": accepted,
    }
    return plan


def build_planning_prompt(categories: list[str]) -> str:
    """Describe the generic boundary between identity and parameter parsing."""
    return (
        "把用户的产品需求转换成查询状态变更，只输出 JSON。"
        f"不要回答问题，不要推荐产品。target_entity.category 只能从 {categories} "
        "中选择或为 null。"
        "产品身份已经由完整 JSON 预解析层负责；不要为 product_name、model_name 或 "
        "order_code 创建 operations。身份解析不会替代参数解析，即使已确认具体产品，"
        "仍必须独立理解用户同时提出的温度、阻值、精度、尺寸等参数要求。"
        "operations 每项包含 action(add/replace/remove/clear)、field、operator、"
        "value、unit、source_text。field 必须从本轮 JSON 动态字段目录选择，"
        "不得自己创造或用相近但不同的字段。"
        "字段名称相似不代表物理量相同；例如最大压力不得映射为最大供电电压。"
        "技术筛选必须与用户明确指定的物理量及对象一致。层厚、基材高度和封装尺寸是不同规格。"
        "已经确认的类别或形式名称不再推断为技术、材料等附加筛选。只在用户独立明确要求时增加技术谓词。"
        "source_text 应逐字保留该谓词的测量对象、数值、单位及所属模式或工况。"
        "某项规格的额定或测量工况仅作为该谓词的证据上下文；不要再将它拆为额外独立 AND 条件。"
        "不同参数或 OR 分支的工况必须区分。无法绑定时，记录原要求于 unresolved_requirements。"
        "分辨率若缺少可判定测量对象的单位，不凭产品类别补单位；记录 ambiguities 并澄清。"
        "有合法参数和无法执行的独立应用要求时，保留参数筛选，并在 unresolved_requirements 标出应用要求。"

        "operator 只能原样使用 =、!=、<、<=、>、>=、contains、covers、in、"
        "max>=、max<=、min>=、min<=；区间上限/下限要求必须使用对应 max/min operator；"
        "相等必须写成 =，不得输出 eq、== 或其他别名。"
        "你必须根据字段 label、units、examples 和用户原话自行判断字段语义；"
        "特别核对用户数值的单位与字段单位，不要仅凭字段都含有 range 就选择。"
        "对于以区间保存的产品字段，用户只明确给出一个目标数值时必须使用 contains，"
        "value 只能是该单一数值；只有用户明确给出两个端点并要求覆盖整个区间时才使用 covers。"
        "用户明确给出范围时，必须为该字段生成且只生成一个 covers operation，value 必须是"
        "[lower, upper] 两端完整数组；不得把两个端点拆成两个 operation，也不得只保留其中一端。"
        "测量数值、阈值和区间端点必须能从对应 source_text 直接找到，确定的单位换算除外。"
        "examples 只用于理解字段格式和字段语义，不得从 examples 或产品资料补出用户没有提出的测量端点。"
        "动态字段目录中的 enum_values 表示由产品资料归纳出的完整、低基数枚举词表，并非测量值示例。"
        "当用户使用标准名称、等级、类别、规格别名或‘某级及以上/更好’等语义时，你必须自行判断"
        "用户表达与 enum_values 的等价关系及顺序，只选语义满足的字段原值。多个可接受枚举值必须"
        "放入同一个 OR filter_group，组内使用精确 =，不得用 contains 代替等级或标准语义判断。"
        "枚举值内部的数字属于标准或规格标识，不受测量端点来源限制。若无法可靠判断枚举值之间的"
        "等价关系或顺序，不生成该条件并在 ambiguities 说明，不得猜测。"
        "明确的产品自身参数放 operations；安装位置、使用环境、外部介质、配套材料、"
        "灌封或粘接材料以及客户侧加工工艺放 scenario。不得仅因场景词语与字段名称或示例"
        "相似，就映射为材料、结构、construction 或其他产品参数。无法确定归属时放 scenario，"
        "不生成 operation，同一要求不得同时进入 operation 和 scenario。"
        "产品形态、集成程度、是否装配完成或是否可直接使用等表达，如果动态字段目录中"
        "存在对应的分类参数，应按该参数的 enum_values 生成精确筛选条件；无法可靠映射时不猜测。"
        "只为用户原话具有明确直接依据的技术要求生成 operation；不确定时不得为了生成筛选条件而猜测。"
        "场景词语也不得进入 select_fields，除非用户明确要求查看对应的产品参数。"
        "用户明确表达或、或者、任选一种、二者均可时，将备选条件放入同一个 filter_groups"
        "项目；组内 logic 固定为 or，不同组及普通 operations 之间使用 AND。"
        "对于标准规格、等级或复合技术术语，如果其含义能够由动态字段目录中的直接参数"
        "准确表达，必须生成该直接参数条件。标准化产品名称若按其正式定义明确编码多个独立属性，"
        "应拆成对应的全部直接参数条件；这只允许定义性展开，不允许根据名称相似、编码规律或经验"
        "猜测材料、结构、工艺或应用条件。"
        "当同一需求已经由更直接、明确的结构化字段完整表达时，只保留该直接条件，"
        "不得增加语义重复的过滤条件。"
        "scenario 表达无法由结构化字段完成的语义要求，不得把已有过滤条件改写后重复放入 scenario。"
        "scenario_action 只能是 keep、replace、remove、transient："
        "一般知识说明问题（例如询问某类产品的原理、安装、维护、使用说明或注意事项）"
        "需要结合非结构化资料回答，但不构成后续选型条件，必须把本轮完整要求放入 scenario，"
        "并设置 scenario_action=transient；"
        "用户描述需要跨轮持续用于选型的应用环境、安装约束或使用目标时，"
        "设置 scenario_action=replace 并保存为 scenario；"
        "明确取消现有场景时使用 remove；没有新增或变更场景语义时使用 keep。"
        "不要因为问题没有具体产品型号就把一般知识问题转换成产品目录查询。"
        "用户说改成、换成时 replace；增加条件时 add；取消条件时 remove；"
        "重新开始时 reset=true。后续省略类别时沿用现有状态。"
        "用户要求查看参数时，把想查看的参数放入 select_fields。排序要求放入 sort，"
        "每项包含 field、direction(asc/desc) 和 metric(value/min/max/span)。"
        "对区间能力的高、强、大等偏好使用 max desc，对低端能力使用 min asc，对覆盖宽度使用 span desc；"
        "不得用区间第一个数字代替上限或跨度。精度高表示误差数值更小时，"
        "应使用 <= 或 asc，但只有字段示例中的定义、基准、单位和测试条件可直接比较时才允许"
        "排序。固定绝对误差、标准等级、读数百分比、满量程百分比、重复性和长期漂移不得混排；"
        "无法确认可比性时只放入 select_fields，并在 ambiguities 说明原因，不生成 sort。"
        "对于没有具体阈值的定性或相对偏好，自行根据用户语义与动态字段元数据"
        "判断是否存在可比较的代理字段；存在时不要虚构 filter 数值，而应使用"
        "select_fields 和 sort 表达偏好。若需求同时包含无法由结构化字段完全表达的"
        "应用语义，可以同时输出 scenario，由回答阶段说明代理指标的边界。"
        "返回字段：target_entity、operations、filter_groups、select_fields、sort、scenario、scenario_action、limit、"
        "reset、confidence、ambiguities。"
    )


def plan_query(
    question: str,
    state: QueryState,
    settings: Settings,
    manifest: dict,
    resolved_category: str | None = None,
) -> QueryPlan:
    """Ask Qwen-Flash for executable state changes, not an abstract intent."""
    categories = available_categories(manifest)
    standard_rtd_category = (
        "temperature_sensor"
        if "temperature_sensor" in categories and RTD_DESIGNATION_RE.search(question or "")
        else None
    )
    category_catalog = [
        {
            "category": family.get("category"),
            "family_name": family.get("name"),
        }
        for family in manifest.get("families", [])
        if family.get("category")
    ]
    if standard_rtd_category:
        category = standard_rtd_category
    elif resolved_category in categories:
        category = resolved_category
    else:
        category_response = settings.client().chat.completions.create(
            model=settings.classifier_model,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "只判断本轮产品需求所属类别，不回答问题。输出 JSON："
                        f"可用产品类别及名称为 {category_catalog}。"
                        f"category 只能从 {categories} 中选择或为 null。"
                        "若本轮是省略类别的后续筛选，"
                        "返回 current_category。"
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"current_category={state.category}; user_input={question}"
                    ),
                },
            ],
        )
        category_payload = _extract_json(
            category_response.choices[0].message.content or "{}"
        )
        proposed_category = category_payload.get("category")
        category = (
            proposed_category
            if proposed_category in categories
            else state.category
        )
    locked_facets = dict(state.structured_facets) if category == state.category else {}
    if state.scope_state is not None and category == state.category:
        from catalog_scope import apply_scope_to_query_state, scope_state_from_dict
        scope = (scope_state_from_dict(state.scope_state) if isinstance(state.scope_state, dict)
                 else state.scope_state)
        locked_facets = apply_scope_to_query_state(deepcopy(state), scope).structured_facets
    else:
        explicit_scope = _preserve_explicit_catalog_facets(question, category, QueryPlan())
        if explicit_scope.subcategory:
            locked_facets["subcategory"] = explicit_scope.subcategory
        elif explicit_scope.subcategory_action in {"clear", "remove"}:
            locked_facets.pop("subcategory", None)
        for operation in explicit_scope.operations:
            if operation.action in {"clear", "remove"}:
                locked_facets.pop(operation.field, None)
            else:
                locked_facets[operation.field] = operation.value
    try:
        registry = build_field_registry(manifest, category, locked_facets)
    except (OSError, ValueError, TypeError) as exc:
        from filter_contract import FilterCatalogUnavailable
        raise FilterCatalogUnavailable("FILTER_CATALOG_UNAVAILABLE") from exc
    field_catalog = [
        {
            "field": key,
            "label": value["label"],
            "units": value["units"],
            "type": value.get("kind"),
            **({"examples": value["examples"][:1]} if value.get("examples") and not value.get("enum_values") else {}),
            "operators": value.get("operators"),
            **({"description": value["description"]} if value.get("description") else {}),
            **(
                {"enum_values": value["enum_values"]}
                if value.get("enum_values")
                else {}
            ),
        }
        for key, value in registry.items()
    ]
    from catalog_scope import planner_subcategory_catalog

    prompt = build_planning_prompt(categories) + (
        " 只使用当前目录的字段 ID 和运算符。含义或单位不明时，"
        "把原始需求片段放入 unresolved_requirements 字符串数组，勿生成操作。"
        " 产品形式使用 subcategory 和 subcategory_action(keep/replace/remove/clear)，"
        "从合法目录选择，不放入 operations。"
        "Flow 的被测介质使用 measurement_medium operation，值仅 gas 或 liquid；"
        "耐腐蚀、环境介质不算被测介质。"
    )
    response = settings.client().chat.completions.create(
        model=settings.planner_model,
        extra_body={"enable_thinking": getattr(settings, "planner_thinking", False) is True},
        temperature=0,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": prompt},
            {
                "role": "user",
                "content": (
                    f"已判断类别：{category}\n"
                    f"当前查询状态：{json.dumps(state.to_dict(), ensure_ascii=False)}\n"
                    f"合法 Subcategory 目录：{json.dumps(planner_subcategory_catalog(category), ensure_ascii=False)}\n"
                    f"JSON动态字段目录：{json.dumps(field_catalog, ensure_ascii=False, separators=(',', ':'))}\n"
                    f"本轮用户输入：{question}"
                ),
            },
        ],
    )
    raw_response = response.choices[0].message.content or ""
    try:
        payload = _extract_json(raw_response)
    except (ValueError, TypeError, AttributeError):
        payload = {}
    if not payload or any(
        key in payload and not isinstance(payload[key], list) for key in ("operations", "state_operations", "filter_groups", "unresolved_requirements")
    ) or ("target_entity" in payload and payload["target_entity"] is not None
          and not isinstance(payload["target_entity"], dict)):
        return QueryPlan(category=category, raw={"operation_validation": {
            "errors": [{"reason": "INVALID_PLANNER_PAYLOAD", "operation": None, "source_text": question}]
        }})
    payload = prepare_qualitative_payload(question, payload)
    # If the category is introduced in this turn, validate against that
    # category's complete field catalog rather than the previous empty state.
    active_medium = state.structured_facets.get("measurement_medium") if state.category == category else None
    normalized = normalize_plan(payload, registry, set(categories), planner_category=category,
                                question=question, active_medium=active_medium)
    # The model may understand a range but emit its endpoints as separate
    # operations with different source snippets.  Reconcile them against the
    # complete user utterance before any replace operation reaches state.
    normalized.operations = _merge_split_range_operations(normalized.operations, question)
    # The category resolver owns this decision; the parameter planner cannot switch it.
    normalized.category = category
    normalized = _preserve_explicit_catalog_facets(question, category, normalized, active_medium)
    from semantic_filter_guard import reconcile_semantic_predicates
    normalized = reconcile_semantic_predicates(question, state, normalized, registry)
    normalized = _recover_explicit_range_semantics(question, normalized, registry)
    normalized = enforce_standard_designation_constraints(question, normalized, registry)
    normalized = enforce_tolerance_class_constraints(question, normalized, registry)
    normalized = guard_planner_constraints(question, normalized, registry)
    if (normalized.raw.get('customization_intent') or normalized.raw.get('unverified_preferences')) and state.scenario and not normalized.reset and state.category == category:
        normalized.scenario = state.scenario + '；' + question
    normalized = validate_plan_operations(normalized, registry, question)
    for rejected in normalized.raw["operation_validation"]["errors"]:
        rejected.update(scope={"category": category, **locked_facets}, executed=False)
        operation = rejected.get("operation") or {}
        rejected.setdefault("source_text", operation.get("source_text") or question)
    return normalized


def _safe_plan_update(state: QueryState, plan: QueryPlan) -> QueryPlan:
    """Prepare independent update units before any state is committed.

    OR groups and all operations touching the same field are indivisible.
    Rejected raw operations remain in diagnostics even after normalization.
    """
    safe = deepcopy(plan)
    validate_plan_operations(safe)
    errors = deepcopy(safe.raw['operation_validation']['errors'])
    fatal = []

    def reject(operation, reason, group_id=None):
        item = {'reason': reason, 'operation': operation.to_dict()}
        if group_id is not None:
            item['group_id'] = group_id
        if item not in errors:
            errors.append(item)

    # The resolver/classifier owns family. A pre-existing locked scope owns
    # its selected/all facets; explicit UI changes use catalog_scope APIs.
    scope = state.scope_state
    if isinstance(scope, dict):
        from catalog_scope import scope_state_from_dict
        scope = scope_state_from_dict(scope)
    if scope is not None:
        from catalog_scope import validate_scope_state
        try:
            validate_scope_state(scope)
        except ValueError:
            fatal.append('INVALID_EXISTING_SCOPE')
        if scope.family.locked and safe.category and safe.category not in scope.family.values:
            fatal.append('LOCKED_FAMILY')
        if safe.reset:
            fatal.append('LOCKED_SCOPE_RESET_REQUIRES_SCOPE_RESOLUTION')
        if scope.subcategory.locked and (safe.subcategory or safe.subcategory_action in {'clear', 'remove'}):
            wanted = safe.subcategory if isinstance(safe.subcategory, list) else [safe.subcategory]
            if safe.subcategory_action in {'clear', 'remove'} or set(wanted) != set(scope.subcategory.values):
                errors.append({'reason': 'LOCKED_SUBCATEGORY', 'operation': {
                    'field': 'subcategory', 'operator': '=', 'value': safe.subcategory,
                    'action': safe.subcategory_action, 'source_text': ''}})
                safe.subcategory = None
                safe.subcategory_action = 'keep'
        medium = scope.facets.get('medium')
        if medium is not None and medium.locked:
            for op in safe.operations:
                if op.field == 'measurement_medium' and (op.action in {'remove', 'clear'} or op.value not in medium.values):
                    reject(op, 'LOCKED_MEDIUM')
        for op, group_id in [(op, None) for op in safe.operations] + [
            (op, group.group_id) for group in safe.filter_groups for op in group.conditions
        ]:
            if op.field == 'subcategory' and scope.subcategory.locked:
                reject(op, 'LOCKED_SUBCATEGORY', group_id)
            if group_id is not None and op.field in FLOW_MEDIUM_FIELDS and medium is not None and medium.locked:
                reject(op, 'LOCKED_MEDIUM', group_id)

    existing_medium = state.structured_facets.get("measurement_medium")
    if (state.category == "flow_sensor" and safe.category in (None, state.category)
            and not safe.reset and sum(op.field == "measurement_medium" for op in safe.operations) == 1
            and not any(op.field in FLOW_MEDIUM_FIELDS for group in safe.filter_groups for op in group.conditions)):
        kept = []
        for op in safe.operations:
            if (op.field == "measurement_medium" and op.action in {"add", "replace"} and op.operator == "="
                    and not op.unit and _flow_medium_value(op.value) is not None
                    and _same_medium(existing_medium, op.value)):
                safe.raw.setdefault("medium_noops", []).append(op.to_dict())
            else:
                kept.append(op)
        safe.operations = kept

    effective_family = safe.category or state.category
    for op in safe.operations + [op for group in safe.filter_groups for op in group.conditions]:
        if op.field in FLOW_MEDIUM_FIELDS and effective_family != 'flow_sensor':
            reject(op, 'MEDIUM_NOT_SUPPORTED_FOR_FAMILY')
        elif op.field == 'measurement_medium' and op.action not in {'remove', 'clear'}:
            if op.operator != '=' or _flow_medium_value(op.value) is None:
                reject(op, 'INVALID_MEDIUM_VALUE')

    # Arbitrary cross-field dependencies have no supported schema. Never
    # guess their semantics. reset + a rejected unit must not erase old state.
    if any(safe.raw.get(key) for key in ('dependencies', 'dependency_groups', 'depends_on')):
        fatal.append('UNSUPPORTED_DEPENDENCY')
    raw_ops = list(safe.raw.get('operations') or [])
    raw_ops.extend(op for group in safe.raw.get('filter_groups', []) if isinstance(group, dict) and isinstance(group.get('conditions'), list) for op in group['conditions'])
    if any(isinstance(op, dict) and any(op.get(key) for key in ('depends_on', 'dependency_id', 'dependency_group')) for op in raw_ops):
        fatal.append('UNSUPPORTED_DEPENDENCY')

    # Conflicting or order-dependent actions on one field are rejected as a
    # unit, rather than relying on planner array order to choose a winner.
    by_field = {}
    for op in safe.operations:
        by_field.setdefault(op.field, []).append(op)
    for field_name, operations in by_field.items():
        signatures = {(op.action, op.operator, json.dumps(op.value, sort_keys=True), op.unit) for op in operations}
        if len(signatures) > 1:
            mutations = {op.action for op in operations}
            equalities = {json.dumps(op.value, sort_keys=True) for op in operations if op.operator == '='}
            conflict = bool(mutations & {'remove', 'clear', 'replace'}) or len(equalities) > 1
            lower = []; upper = []
            for op in operations:
                if isinstance(op.value, (int, float)) and not isinstance(op.value, bool):
                    if op.operator in {'>', '>='}: lower.append((op.value, op.operator == '>'))
                    if op.operator in {'<', '<='}: upper.append((op.value, op.operator == '<'))
            if lower and upper:
                lo, hi = max(lower), min(upper)
                conflict |= lo[0] > hi[0] or (lo[0] == hi[0] and (lo[1] or hi[1]))
            numeric_equalities = [op.value for op in operations if op.operator == '=' and isinstance(op.value, (int, float))]
            for value in numeric_equalities:
                conflict |= any(value < bound or (strict and value == bound) for bound, strict in lower)
                conflict |= any(value > bound or (strict and value == bound) for bound, strict in upper)
            if conflict:
                for op in operations:
                    reject(op, 'CONFLICTING_FIELD_UPDATE')
    if any(op.action == 'clear' for op in safe.operations) and len(safe.operations) > 1:
        fatal.append('AMBIGUOUS_CLEAR_DEPENDENCY')

    group_ids = [group.group_id for group in safe.filter_groups]
    if len(group_ids) != len(set(group_ids)):
        fatal.append('DUPLICATE_GROUP_ID')
    # A replace group can delete ordinary predicates on its fields. Treat
    # overlapping groups / ordinary operations as one dependent component.
    for group in safe.filter_groups:
        fields = {op.field for op in group.conditions}
        if fields & set(by_field) or any(fields & {op.field for op in other.conditions} for other in safe.filter_groups if other is not group):
            for op in group.conditions:
                reject(op, 'OVERLAPPING_DEPENDENCY', group.group_id)

    rejected_fields = set()
    rejected_groups = set()
    for error in errors:
        raw = error.get('operation') or {}
        nested = raw.get('filter') if isinstance(raw, dict) and isinstance(raw.get('filter'), dict) else raw
        if isinstance(nested, dict) and nested.get('field'):
            field_name = canonical_field_key(nested['field'])
            if effective_family == 'flow_sensor' and field_name in FLOW_MEDIUM_FIELDS:
                field_name = 'measurement_medium'
            rejected_fields.add(field_name)
        elif not error.get('group_id') and error.get('reason') != 'UNRESOLVED_REQUIREMENT':
            fatal.append('UNLOCATABLE_INVALID_OPERATION')
        if error.get('group_id'):
            rejected_groups.add(error['group_id'])
    # Propagate rejections through entire overlapping dependency components.
    changed = True
    while changed:
        before = (len(rejected_fields), len(rejected_groups))
        for group in safe.filter_groups:
            fields = {op.field for op in group.conditions}
            if group.group_id in rejected_groups or fields & rejected_fields:
                rejected_groups.add(group.group_id)
                rejected_fields.update(fields)
        changed = before != (len(rejected_fields), len(rejected_groups))
    accepted_ops = []
    for op in safe.operations:
        if op.field in rejected_fields:
            reject(op, 'DEPENDENT_UNIT_REJECTED')
        else:
            accepted_ops.append(op)
    accepted_groups = []
    for group in safe.filter_groups:
        if group.group_id in rejected_groups:
            for op in group.conditions:
                reject(op, 'DEPENDENT_UNIT_REJECTED', group.group_id)
        else:
            accepted_groups.append(group)
    if safe.reset and errors:
        fatal.append('RESET_WITH_REJECTED_UNIT')
    safe.operations = [] if fatal else accepted_ops
    safe.filter_groups = [] if fatal else accepted_groups
    independent_scope = bool(safe.category and safe.category != state.category) or bool(safe.subcategory) or safe.subcategory_action in {'remove', 'clear'}
    has_update = bool(safe.operations or safe.filter_groups or independent_scope or safe.scenario or safe.scenario_action == 'remove' or safe.select_fields or safe.sort)
    status = 'rejected' if fatal or (errors and not has_update) else 'partial' if errors else 'pass'
    safe.raw['operation_validation'] = {
        'status': status, 'errors': errors, 'fatal_errors': list(dict.fromkeys(fatal)),
        'accepted_operations': [op.to_dict() for op in safe.operations],
        'accepted_groups': [group.to_dict() for group in safe.filter_groups],
        'rejected_operations': errors,
    }
    if safe.raw.get('medium_noops'):
        plan.raw['medium_noops'] = deepcopy(safe.raw['medium_noops'])
    plan.raw['operation_validation'] = deepcopy(safe.raw['operation_validation'])
    return safe


def apply_plan(state: QueryState, plan: QueryPlan) -> QueryState:
    plan = _safe_plan_update(state, plan)
    diagnostics = plan.raw['operation_validation']
    errors = diagnostics['errors']
    if diagnostics['status'] == 'rejected':
        unchanged = deepcopy(state)
        unchanged.compatibility_warnings = [w for w in unchanged.compatibility_warnings if not w.startswith("FILTER_UPDATE_REJECTED:")]
        unchanged.compatibility_warnings.append("FILTER_UPDATE_REJECTED: " + ", ".join(dict.fromkeys([e['reason'] for e in errors] + diagnostics['fatal_errors'])))
        return unchanged
    state = deepcopy(state)
    same_category = not plan.category or plan.category == state.category
    category_changed = bool(
        state.category and plan.category and state.category != plan.category
    )
    previous_filters = (
        list(state.filters.values())
        if isinstance(state.filters, dict)
        else list(state.filters)
    )
    result = QueryState() if plan.reset or category_changed else QueryState(
        category=state.category,
        structured_facets=dict(state.structured_facets) if same_category else {},
        scope_state=state.scope_state if same_category else None,
        filters=previous_filters,
        filter_groups=list(state.filter_groups),
        select_fields=list(state.select_fields),
        sort=list(state.sort),
        scenario=state.scenario,
        search_mode=state.search_mode,
        reference_product=(
            dict(state.reference_product) if state.reference_product else None
        ),
        limit=state.limit,
        compatibility_warnings=list(state.compatibility_warnings),
        temperature_accuracy_request=deepcopy(state.temperature_accuracy_request),
        ai_suggested_fields=[f for f in state.ai_suggested_fields
                             if f not in {op.field for op in plan.operations}
                             and f not in {op.field for group in plan.filter_groups for op in group.conditions}],
        dismissed_ai_suggestions=list(dict.fromkeys([*state.dismissed_ai_suggestions,
                             *(op.field for op in plan.operations if op.field in state.ai_suggested_fields
                               and op.action in {"remove", "clear"})])),
    )
    if plan.category:
        result.category = plan.category
    result.compatibility_warnings = [w for w in result.compatibility_warnings if not w.startswith(("FILTER_UPDATE_REJECTED:", "FILTER_UPDATE_PARTIAL:"))]
    if errors:
        result.compatibility_warnings.append('FILTER_UPDATE_PARTIAL: ' + '; '.join(dict.fromkeys(
            str((e.get('operation') or {}).get('field', 'group')) + '=' + e['reason'] for e in errors)))
    if plan.subcategory_action in {"remove", "clear"}:
        clear_state_facet(result, "subcategory")
    elif plan.subcategory:
        set_state_facet(result, "subcategory", plan.subcategory)
        # Earlier planner versions sometimes stored “humidity sensor element”
        # and similar form labels as product_name filters. Once a formal
        # subcategory is selected, those stale pseudo-identity constraints
        # must not survive a form switch.
        result.filters = [
            operation for operation in result.filters
            if not _product_form_artifact(result.category, operation)
        ]
        for group in result.filter_groups:
            group.conditions = [
                operation for operation in group.conditions
                if not _product_form_artifact(result.category, operation)
            ]
        result.filter_groups = [group for group in result.filter_groups if group.conditions]
    for operation in plan.operations:
        if plan.subcategory and _product_form_artifact(result.category, operation):
            continue
        if operation.field == "measurement_medium" and result.category == "flow_sensor":
            if operation.action in {"remove", "clear"}:
                clear_state_facet(result, "measurement_medium")
            else:
                set_state_facet(result, "measurement_medium", operation.value)
            continue
        if operation.action == "clear":
            result.filters = []
        elif operation.action == "remove":
            result.filters = [item for item in result.filters if item.field != operation.field]
        elif operation.action == "replace":
            result.filters = [item for item in result.filters if item.field != operation.field]
            result.filters.append(operation)
        else:
            signature = (operation.field, operation.operator, str(operation.value), operation.unit)
            existing = {
                (item.field, item.operator, str(item.value), item.unit)
                for item in result.filters
            }
            if signature not in existing:
                result.filters.append(operation)
    for group in plan.filter_groups:
        if group.action == "clear":
            result.filter_groups = []
        elif group.action == "remove":
            result.filter_groups = [
                item for item in result.filter_groups if item.group_id != group.group_id
            ]
        elif group.action == "replace":
            replacement_fields = {item.field for item in group.conditions}
            result.filters = [
                item for item in result.filters if item.field not in replacement_fields
            ]
            result.filter_groups = [
                item
                for item in result.filter_groups
                if item.group_id != group.group_id
                and not any(
                    condition.field in replacement_fields
                    for condition in item.conditions
                )
            ]
            result.filter_groups.append(group)
        else:
            existing = next(
                (item for item in result.filter_groups if item.group_id == group.group_id),
                None,
            )
            if existing:
                signatures = {
                    (item.field, item.operator, str(item.value), item.unit)
                    for item in existing.conditions
                }
                for condition in group.conditions:
                    signature = (
                        condition.field,
                        condition.operator,
                        str(condition.value),
                        condition.unit,
                    )
                    if signature not in signatures:
                        existing.conditions.append(condition)
            else:
                result.filter_groups.append(group)
    if plan.select_fields:
        result.select_fields = plan.select_fields
    if plan.sort:
        result.sort = plan.sort
    if plan.scenario_action == "remove":
        result.scenario = None
    elif plan.scenario and plan.scenario_action != "transient":
        result.scenario = plan.scenario
    result.limit = plan.limit
    return result


def apply_adjustment_option(state: QueryState, option: dict) -> QueryState:
    """Apply a deterministic UI adjustment without asking the planner to reinterpret it."""
    result = deepcopy(state)
    scope = str(option.get("scope") or "")
    try:
        index = int(option.get("index"))
    except (TypeError, ValueError):
        return result
    if option.get("kind") == "cancel":
        if scope == "filter" and 0 <= index < len(result.filters):
            result.filters.pop(index)
        elif scope == "group" and 0 <= index < len(result.filter_groups):
            result.filter_groups.pop(index)
        return result
    conditions = []
    for raw in option.get("conditions") or []:
        if not isinstance(raw, dict):
            continue
        conditions.append(
            FilterOperation(
                field=str(raw.get("field") or ""),
                operator=canonical_operator(raw.get("operator")),
                value=raw.get("value"),
                unit=str(raw.get("unit") or "").strip() or None,
                action="replace",
                source_text=str(raw.get("source_text") or "").strip(),
            )
        )
    if not conditions:
        return result
    if scope == "filter" and 0 <= index < len(result.filters):
        result.filters[index] = conditions[0]
    elif scope == "group" and 0 <= index < len(result.filter_groups):
        result.filter_groups[index].conditions = conditions
    return result


def remove_active_conditions(
    state: QueryState,
    filter_indices: set[int] | list[int] | tuple[int, ...] = (),
    group_ids: set[str] | list[str] | tuple[str, ...] = (),
    facet_names: set[str] | list[str] | tuple[str, ...] = (),
) -> QueryState:
    """Return a copy with selected filters, groups, and UI facets removed."""
    selected_filter_indices = {
        int(index)
        for index in filter_indices
        if isinstance(index, int) or str(index).strip().lstrip("-").isdigit()
    }
    selected_group_ids = {str(group_id) for group_id in group_ids}
    result = deepcopy(state)
    result.filters = [
        item
        for index, item in enumerate(result.filters)
        if index not in selected_filter_indices
    ]
    result.filter_groups = [
        group
        for group in result.filter_groups
        if group.group_id not in selected_group_ids
    ]
    for facet_name in facet_names:
        clear_state_facet(result, str(facet_name))
    return result
