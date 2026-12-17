"""Conservative reconciliation of planner predicates with explicit user evidence."""
from dataclasses import replace
import re

from conditional_filter import DELTA_CUE, FLOW_FIELDS, SPEED_CUE, VOLTAGE_FIELDS, flow_modes, number, _convert
from query_schema_v2 import _source_numbers


_MODES = {"cta", "full_bridge", "half_bridge", "laminar", "turbulent"}
_DISJUNCTION = re.compile(r"或者|或|\bor\b", re.I)
_NEGATION = re.compile(r"不是|不要|不测|不使用|不采用|不选|排除|非|\bnot\b|\bwithout\b", re.I)
_CLAUSE = re.compile(r"[，,。；;]|\band\b|并且", re.I)
_RTD_LABEL = re.compile(r"rtd|resistance temperature detector|电阻式温度传感器", re.I)
_MATERIAL = re.compile(r"铂|铜|镍|热敏|传感器技术|技术类型|材料|sensor technology|platinum|nickel|copper|\bpt\b", re.I)
_RATED_VOLTAGE = re.compile(r"(?:标称|额定).{0,8}电压|nominal\s+(?:operating\s+)?voltage", re.I)
_RATING_CUE = re.compile(rf"{DELTA_CUE}|{SPEED_CUE}", re.I)


def _mode_text(text):
    return " ".join({"cta": "CTA", "full_bridge": "full bridge", "half_bridge": "half bridge",
                     "laminar": "laminar", "turbulent": "turbulent"}[mode]
                    for mode in sorted(flow_modes(text) & _MODES))


def _reject(plan, op, reason, group_id=None):
    item = {"reason": reason, "operation": op.to_dict(), "executed": False}
    if group_id is not None:
        item["group_id"] = group_id
    plan.raw.setdefault("operation_validation", {}).setdefault("errors", []).append(item)


def _rating_qualifiers(question, plan):
    """Identify direct adjuncts of one voltage rating, never standalone or OR requests."""
    active = [op for op in plan.operations if op.action not in {"remove", "clear"}]
    nominal = [op for op in active if op.field in VOLTAGE_FIELDS - {"maximum_heater_voltage"}]
    if (len(nominal) != 1 or plan.filter_groups or _DISJUNCTION.search(question)
            or _NEGATION.search(question)):
        return []
    # A condition clause must end with an explicit "at/when" boundary before
    # the rating. An independently requested speed range has no such owner.
    found = re.search(rf"(?P<context>[^，,。；;]*(?:{_RATING_CUE.pattern})[^，,。；;]*?)"
                      rf"(?:时|下)\s*[，,]?\s*{_RATED_VOLTAGE.pattern}", question, re.I)
    if not found:
        return []
    context = found["context"]
    if re.search(r"并且|另外|同时|还需|分别|独立|\band\b", context, re.I):
        return []
    qualifiers = [op for op in active
                  if ((op.field == "delta_t_setting" and op.operator == "=")
                      or (op.field in FLOW_FIELDS and op.operator == "covers"))
                  and op.source_text and op.source_text in context
                  and _source_numbers(op.value) == _source_numbers(op.source_text)
                  and ((op.field == "delta_t_setting" and re.search(DELTA_CUE, op.source_text, re.I))
                       or (op.field in FLOW_FIELDS and re.search(SPEED_CUE, op.source_text, re.I)))]
    if any(op not in qualifiers and op is not nominal[0] and op.field != "measurement_medium" for op in active):
        return []
    return qualifiers


_COMPARATORS = {
    "至少": ">=", "不低于": ">=", "不小于": ">=", "at least": ">=", ">=": ">=", "≥": ">=",
    "最多": "<=", "不超过": "<=", "不高于": "<=", "不大于": "<=", "at most": "<=", "<=": "<=", "≤": "<=",
    "超过": ">", "大于": ">", "高于": ">", "more than": ">", ">": ">",
    "小于": "<", "低于": "<", "少于": "<", "less than": "<", "<": "<",
}
_COMPARISON = re.compile(
    r"(?P<cue>" + "|".join(re.escape(cue) for cue in sorted(_COMPARATORS, key=len, reverse=True))
    + r")\s*(?:要?达到\s*)?(?P<value>[-+]?\d+(?:\.\d+)?)\s*(?P<unit>[%°℃µμA-Za-zΩ/]+(?:\s+RH)?)",
    re.I,
)
_ENDPOINT = re.compile(r"上界|上限|最大|最高|下界|下限|最小|最低|\b(?:maximum|minimum|upper limit|lower limit)\b", re.I)
_COMPLEX_COMPARISON = re.compile(r"并非|不得|不应|不是|除非|分别|介于|(?:\bnot\b)|(?:\bunless\b)", re.I)


def _reconcile_comparator(question, plan, registry):
    """Change a direction only when a single user clause proves the contrary."""
    from product_filter_v2 import operation_contract_error

    clauses = _CLAUSE.split(question)
    operations = [(op, None) for op in plan.operations]
    operations.extend((op, group.group_id) for group in plan.filter_groups for op in group.conditions)
    revised = {}
    for op, group_id in operations:
        direction = re.fullmatch(r"(?:(max|min))?([<>]=?)", op.operator)
        magnitude = number(op.value)
        if not direction or magnitude is None or op.action in {"remove", "clear"}:
            continue
        quote = op.source_text.strip()
        if not quote:
            continue
        matches = list(_COMPARISON.finditer(quote))
        if len(matches) != 1:
            continue
        match = matches[0]
        cue = match["cue"].casefold()
        wanted = _COMPARATORS[cue]
        if wanted[0] == direction[2][0]:
            continue
        original_value = number(match["value"])
        if _convert(original_value, match["unit"], op.unit) != magnitude:
            continue
        owners = [clause for clause in clauses if quote in clause]
        object_text = quote[:match.start()].strip()
        ambiguous = (len(owners) != 1 or not object_text or not re.search(r"[\u3400-\u9fffA-Za-z]", object_text)
                     or question.count(quote) != 1
                     or sum(quote in candidate.source_text for candidate, _ in operations) != 1
                     or _DISJUNCTION.search(question) or group_id is not None)
        if ambiguous or len(list(_COMPARISON.finditer(owners[0]))) != 1 or _NEGATION.search(owners[0]) or _COMPLEX_COMPARISON.search(owners[0]):
            _reject(plan, op, "COMPARATOR_BINDING_UNCERTAIN", group_id)
            continue
        endpoints = _ENDPOINT.findall(object_text)
        owner_prefix = owners[0][:owners[0].index(quote)] + object_text
        if len(endpoints) > 1 or _ENDPOINT.findall(owner_prefix) != endpoints:
            _reject(plan, op, "COMPARATOR_BINDING_UNCERTAIN", group_id)
            continue
        selector = ""
        if endpoints:
            selector = "max" if re.search(r"上|最[大高]|maximum|upper", endpoints[0], re.I) else "min"
        meta = registry.get(op.field, {})
        candidate = replace(op, operator=selector + wanted)
        if (not meta or (not selector and meta.get("kind") != "number"
                         and meta.get("measurement_profile") not in {"current", "humidity_measurement"})
                or (selector and len(wanted) == 1)
                or operation_contract_error(op, meta)
                or operation_contract_error(candidate, meta)):
            _reject(plan, op, "UNSUPPORTED_COMPARATOR_CORRECTION", group_id)
            continue
        revised[id(op)] = candidate
        plan.raw.setdefault("semantic_reconciliation", []).append({
            "reason": "COMPARATOR_DIRECTION_FROM_USER_CLAUSE", "operation": op.to_dict(),
            "effective_operation": candidate.to_dict(), "user_clause": owners[0].strip(),
        })
    plan.operations = [revised.get(id(op), op) for op in plan.operations]


def reconcile_semantic_predicates(question, state, plan, registry=None):
    """Restore a uniquely bound mode and remove only evidenced duplicate constraints."""
    suppressed = []
    if (plan.category == "temperature_sensor" and plan.subcategory == "RTD: Temperature sensor components"
            and not plan.filter_groups and not _MATERIAL.search(question)
            and any(op.field == "temperature_coefficient" and op.action in {"add", "replace"}
                    for op in plan.operations)):
        for op in plan.operations:
            if (op.field == "sensor_technology" and op.action in {"add", "replace"} and op.operator == "="
                    and _RTD_LABEL.fullmatch(op.source_text.strip())
                    and re.search(r"resistance temperature detector\s*\(rtd\)", str(op.value), re.I)):
                # The quoted evidence identifies the RTD scope. It supplies no
                # independent evidence for the inferred material attribute.
                # Standards and tolerance queries are outside this narrow TCR guard.
                suppressed.append((op, "SCOPE_LABEL_NOT_INDEPENDENT_TECHNOLOGY"))
    if plan.category == "flow_sensor":
        suppressed.extend((op, "RATING_QUALIFIER_BOUND_TO_VOLTAGE") for op in _rating_qualifiers(question, plan))
    if suppressed:
        plan.operations = [op for op in plan.operations if all(op is not removed for removed, _ in suppressed)]
        plan.raw["semantic_reconciliation"] = [
            {"reason": reason, "operation": op.to_dict()} for op, reason in suppressed
        ]

    if plan.category == "flow_sensor":
        requested_modes = flow_modes(question) & _MODES
        prior_flow = [op for op in state.filters if op.field in FLOW_FIELDS] if state.category == plan.category else []
        if (requested_modes and prior_flow and not any(op.field in FLOW_FIELDS for op in plan.operations)
                and not any(op.field in FLOW_FIELDS for g in plan.filter_groups for op in g.conditions)
                and re.search(r"换成|改成|改为|切换|switch|change", question, re.I)):
            _reject(plan, prior_flow[0], "OPERATING_MODE_UPDATE_UNBOUND")

        def bind(op, group_id=None):
            if op.field not in FLOW_FIELDS or op.action in {"remove", "clear"}:
                return op
            question_modes = requested_modes
            own_modes = flow_modes(op.source_text) & _MODES
            if not question_modes:
                previous = [old for old in prior_flow if old.field == op.field and flow_modes(old.source_text) & _MODES]
                if not own_modes and len(previous) == 1 and op.action == "replace" and not group_id:
                    if re.search(r"其他条件保持|保持其他条件|其余不变|只改|only change", question, re.I):
                        # Reuse only the previously confirmed mode, not the
                        # old numerical limit or other conditions.
                        return replace(op, source_text=f"{op.source_text} ({_mode_text(previous[0].source_text)})")
                return op
            if group_id is None and len(question_modes) > 1 and _DISJUNCTION.search(question):
                _reject(plan, op, "OPERATING_MODE_BINDING_UNCERTAIN")
                return op
            clauses = [part.strip() for part in _CLAUSE.split(question)]
            owners = [part for part in clauses if op.source_text and op.source_text in part]
            if len(owners) == 1:
                clause = owners[0]
                modes = flow_modes(clause) & _MODES
                if (len(modes) == 1 and not _NEGATION.search(clause)
                        and not _DISJUNCTION.search(clause) and (not own_modes or own_modes == modes)):
                    if own_modes:
                        return op
                    plan.raw.setdefault("semantic_reconciliation", []).append(
                        {"reason": "BOUND_MODE_FROM_USER_CLAUSE", "operation": op.to_dict(), "bound_source_text": clause}
                    )
                    return replace(op, source_text=clause)
                if not modes and not own_modes:
                    # Another clause may describe another scope. Do not borrow its mode.
                    _reject(plan, op, "OPERATING_MODE_BINDING_UNCERTAIN", group_id)
                    return op
            _reject(plan, op, "OPERATING_MODE_BINDING_UNCERTAIN", group_id)
            return op

        plan.operations = [bind(op) for op in plan.operations]
        for group in plan.filter_groups:
            group.conditions = [bind(op, group.group_id) for op in group.conditions]

    if plan.category == "humidity_sensor":
        # A bare resolution threshold cannot distinguish the two measurement
        # objects. Scope labels such as "humidity module" do not choose % RH.
        rh = re.compile(r"%\s*r\.?h\.?", re.I)
        temp = re.compile(r"°\s*c|℃|摄氏度", re.I)
        resolution_clauses = [clause for clause in _CLAUSE.split(question)
                              if re.search(r"分辨率|resolution", clause, re.I)]
        operators = [(op, None) for op in plan.operations]
        operators.extend((op, group.group_id) for group in plan.filter_groups for op in group.conditions)
        for op, group_id in operators:
            if op.field != "resolution" or op.action in {"clear", "remove"}:
                continue
            scope = [clause for clause in resolution_clauses
                     if set(_source_numbers(op.value)) <= set(_source_numbers(clause))]
            matching_unit = ((rh.search(str(op.unit)) and any(rh.search(clause) for clause in scope))
                             or (temp.search(str(op.unit)) and any(temp.search(clause) for clause in scope)))
            if not matching_unit:
                _reject(plan, op, "RESOLUTION_OBJECT_OR_UNIT_UNCONFIRMED", group_id)
    if registry is not None:
        _reconcile_comparator(question, plan, registry)
    return plan
