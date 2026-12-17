"""Deterministic integrity checks for explicit planner constraints."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from query_schema_v2 import FilterOperation, QueryPlan


_NUMBER = r"\d+(?:\.\d+)?"
_DIMENSION_TRIPLE_RE = re.compile(
    rf"(?P<length>{_NUMBER})\s*(?:[×xX*]|\bby\b)\s*"
    rf"(?P<width>{_NUMBER})\s*(?:[×xX*]|\bby\b)\s*"
    rf"(?P<height>{_NUMBER})\s*(?P<unit>mm|毫米)",
    re.IGNORECASE,
)
_MAXIMUM_DIMENSION_RE = re.compile(
    r"不超过|不能超过|不得超过|至多|最多|最大(?:尺寸)?|"
    r"no\s+more\s+than|up\s+to|maximum|max\.?",
    re.IGNORECASE,
)
_IEC_60751_RE = re.compile(r"(?<![A-Za-z0-9])IEC\s*60751(?!\d)", re.IGNORECASE)
_EXPLICIT_TOLERANCE_RE = re.compile(
    r"\bF\s*0\.\d+\b|\bclass\s*(?:AA|A|B|C)\b|"
    r"(?<![A-Za-z])(?:AA|A|B|C)\s*级",
    re.IGNORECASE,
)
_EPOXY_CONTEXT_RE = re.compile(r"环氧|灌封|epoxy|potting|encapsulat", re.IGNORECASE)
_PCB_CONTEXT_RE = re.compile(r"PCB|印刷电路板|电路板", re.IGNORECASE)
_EXPLICIT_SMD_RE = re.compile(r"(?<![A-Za-z0-9])(?:SMD|SMT)(?![A-Za-z0-9])|表面贴装|贴片", re.IGNORECASE)
_EXPLICIT_IC_RE = re.compile(r"(?<![A-Za-z0-9])IC(?![A-Za-z0-9])|芯片|集成电路|校准|calibrat|semiconductor|半导体", re.IGNORECASE)
_EXPLICIT_TECH_RE = re.compile(
    r"(?<![A-Za-z0-9])RTD(?![A-Za-z0-9])|热电阻|铂|镍|(?<![A-Za-z])(?:Pt|Ni)\s*\d+|"
    r"TSic|(?<![A-Za-z0-9])IC(?![A-Za-z0-9])|芯片|集成电路|校准|calibrat|semiconductor|半导体",
    re.IGNORECASE,
)
_GENERIC_TSIC_RE = re.compile(r"(?<![A-Za-z0-9])TSic(?!\s*[-_]?\s*\d)", re.IGNORECASE)
_DIGITAL_OUTPUT_RE = re.compile(r"数字(?:输出|信号)|digital\s*(?:output|signal)", re.IGNORECASE)
# Variant-level output facts identify the supplied product configuration.
# Family-level availability only says another configuration may be ordered.
_DIGITAL_FIELDS = {"output_signal", "output_signal_type"}
_SIGNAL_CAPABILITY_FIELDS = _DIGITAL_FIELDS | {
    "available_output_signal_types", "output_signal_family"
}


def _dimension_intent(question: str) -> tuple[re.Match[str], list[tuple[str, float]]] | None:
    match = _DIMENSION_TRIPLE_RE.search(question or "")
    if not match:
        return None
    context = (question or "")[max(0, match.start() - 32) : match.end() + 16]
    if not _MAXIMUM_DIMENSION_RE.search(context):
        return None
    values = [
        ("length", float(match.group("length"))),
        ("width", float(match.group("width"))),
        ("height", float(match.group("height"))),
    ]
    return match, values


def _numeric_value(value: object) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str):
        match = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*", value)
        if match:
            return float(match.group(1))
    return None


def _is_expected_dimension(operation: "FilterOperation", expected: float) -> bool:
    actual = _numeric_value(operation.value)
    return (
        operation.operator == "<="
        and actual is not None
        and abs(actual - expected) < 1e-9
        and (operation.unit or "mm").casefold() == "mm"
    )


def _unsupported_scenario_constraint(question: str, operation: "FilterOperation") -> str | None:
    source = str(operation.source_text or "")
    field = operation.field
    if _EPOXY_CONTEXT_RE.search(source):
        if field == "alternative_construction":
            return "epoxy_process_does_not_identify_catalog_construction"
        if field in {"special_handling_requirement", "chemical_application_restriction"} and not re.search(
            r"干燥|dry\s+environment|dry\s+only", question, re.IGNORECASE
        ):
            return "epoxy_process_does_not_imply_dry_environment"
    if field == "package_type" and _PCB_CONTEXT_RE.search(source) and not _EXPLICIT_SMD_RE.search(question):
        if _EXPLICIT_SMD_RE.search(str(operation.value or "")):
            return "pcb_mounting_does_not_require_smd"
    if field == "sensor_technology" and not _EXPLICIT_TECH_RE.search(question):
        return "application_does_not_specify_sensor_technology"
    return None


def customization_intent(question: str) -> str | None:
    text = question or ""
    if re.search(r"只要.{0,6}定制|仅要.{0,6}定制|必须.{0,6}定制|custom(?:ized)?\s+only", text, re.I):
        return "CUSTOMIZATION_REQUIRED"
    if re.search(r"是否.{0,8}定制|需要定制[？?]|有没有现成|现成.{0,12}定制|need.{0,12}custom", text, re.I):
        return "CUSTOMIZATION_INQUIRY"
    return None


def unresolved_preferences(question: str) -> list[str]:
    """Qualitative requests retain their meaning without invented thresholds."""
    text = question or ""
    result = []
    if re.search(r"高浓度|high\s+concentration", text, re.I):
        result.append("高浓度适用性尚未核验：请提供介质、浓度数值及单位、温度和使用条件；电导率量程不能直接代替浓度。")
    if re.search(r"长期稳定|高稳定|低漂移", text):
        result.append("长期稳定性尚未核验：请提供允许漂移、考核时间及温度条件；不能从定性偏好生成数值门槛。")
    if re.search(r"响应.{0,8}快|响应时间尽可能", text):
        result.append("快速响应偏好尚未完成同工况比较：请提供响应时间目标及测试介质；Fast 目录标记不等于数值排名。")
    return result


def prepare_qualitative_payload(question: str, payload: dict) -> dict:
    """Remove unsupported semantic guesses BEFORE typed validation, not its errors.

    Illegal comparisons such as <= Fast still reach the existing atomic Guard.
    All removed operations remain in raw diagnostics for auditability.
    """
    from copy import deepcopy
    result = deepcopy(payload)
    removed = []
    rejected_groups = []
    inquiry = customization_intent(question) == "CUSTOMIZATION_INQUIRY"
    def keep(raw):
        op = raw.get('filter') if isinstance(raw.get('filter'), dict) else raw
        field = str(op.get('field') or '')
        value = op.get('value')
        operator = op.get('operator', '=')
        if op.get('action') in {'remove', 'clear'}:
            return True
        custom = bool(re.search(r'custom|定制|customer.specific', field + ' ' + str(value), re.I))
        qualitative_source = str(op.get('source_text') or question)
        unsupported = inquiry and custom
        if re.search(r'高浓度|high\s+concentration', qualitative_source, re.I) and not re.search(r'\d', question):
            unsupported |= bool(re.search(r'conductivity|concentration|cell_constant', field, re.I))
        quantitative_units = {
            'response_time': r'(?:ms|µs|us|s|秒|毫秒)',
            'long_term_stability': r'(?:%|ppm)',
            'measurement_accuracy': r'(?:%|ppm)',
            'accuracy': r'(?:%|ppm|°\s*C|℃|K)',
            'tcr_variant': r'(?:ppm\s*/\s*K)',
        }
        explicit_quantity = (field in quantitative_units and bool(re.search(
            r'[+-]?\d+(?:\.\d+)?\s*' + quantitative_units[field] + r'(?![A-Za-z])',
            qualitative_source, re.I)))
        if field in quantitative_units and not explicit_quantity:
            # Preserve malformed numeric comparisons for P1 atomic rejection.
            numeric_operand = (isinstance(value, (int, float)) and not isinstance(value, bool)) or bool(re.fullmatch(r'\s*[+-]?\d+(?:\.\d+)?\s*', str(value)))
            malformed = operator in {'<', '<=', '>', '>='} and not numeric_operand
            unsupported |= not malformed and bool(re.search(r'\d', str(value)))
        if unsupported:
            removed.append(deepcopy(raw))
        return not unsupported
    result['operations'] = [op for op in result.get('operations', []) if keep(op)]
    for index, group in enumerate(result.get('filter_groups', [])):
        before = len(removed)
        conditions = group.get('conditions')
        if conditions is None:
            conditions = group.get('filters', [])
        group['conditions'] = [op for op in conditions if keep(op)]
        rejected_groups.extend(
            {'reason': 'UNSUPPORTED_QUANTIFICATION', 'operation': deepcopy(op),
             'group_id': group.get('group_id') or f'group_{index + 1}'}
            for op in removed[before:]
        )
    result['filter_groups'] = [g for g in result.get('filter_groups', []) if g.get('conditions')]
    if removed:
        result['qualitative_removed_guesses'] = removed
        result['qualitative_input_payload'] = deepcopy(payload)
        # Keep the rejection visible to partial-acceptance planning; these
        # operations must never silently disappear from the audit trail.
        result['qualitative_rejections'] = [
            {'reason': 'UNSUPPORTED_QUANTIFICATION', 'operation': deepcopy(op)}
            for op in removed
        ]
        for error in rejected_groups:
            result['qualitative_rejections'] = [e for e in result['qualitative_rejections'] if e['operation'] != error['operation']]
            result['qualitative_rejections'].append(error)
    return result


def guard_planner_constraints(
    question: str,
    plan: "QueryPlan",
    registry: dict[str, dict],
) -> "QueryPlan":
    """Repair omissions and remove narrowing unsupported by explicit user text."""
    from query_schema_v2 import FilterGroup, FilterOperation

    diagnostics: dict[str, object] = {
        "status": "pass",
        "missing_constraints": [],
        "unsupported_constraints": [],
        "recovered_constraints": [],
        "removed_constraints": [],
        "warnings": [],
    }

    # A formal Pt designation already has material/resistance enforcement.
    # Remove only an extra wording predicate whose own provenance consists
    # solely of those designations. Unknown provenance/configuration stays.
    from query_schema_v2 import RTD_DESIGNATION_RE
    designations = list(RTD_DESIGNATION_RE.finditer(question or ''))
    pt = [m for m in designations if m.group('symbol').casefold() == 'pt']
    explicit_configuration = bool(re.search(
        r'薄膜|厚膜|绕线|陶瓷|封装|安装|贴装|贴片|工艺|线制|四线|两线|三线|'
        r'thin[ -]?film|thick[ -]?film|wire[ -]?wound|ceramic|housing|package|mount|'
        r'\bSMD\b|\bSMT\b|\d[ -]?wire|半导体|镍|热电偶|TSic|semiconductor|\bIC\b', question, re.I))
    requested_resistance = {float(m.group('resistance')) for m in pt}
    material_preserved = any(o.field == 'sensor_material' and o.operator == '='
                             and str(o.value).casefold() == 'platinum'
                             and o.action not in {'remove', 'clear'} for o in plan.operations)
    resistance_sets = [{_numeric_value(o.value)} for o in plan.operations
                       if o.field == 'nominal_resistance' and o.operator == '='
                       and o.action not in {'remove', 'clear'}]
    resistance_sets.extend({_numeric_value(o.value) for o in g.conditions}
                           for g in plan.filter_groups if g.conditions and g.logic == 'or'
                           and all(o.field == 'nominal_resistance' and o.operator == '='
                                   and o.action not in {'remove', 'clear'} for o in g.conditions))
    # An exact catalog wording is stronger than the material/resistance
    # meaning of a formal Pt designation. Reject the proposed update unit;
    # let Phase1 preserve independent conditions and reject whole OR groups.
    pt_identity_complete = (pt and len(pt) == len(designations) and material_preserved
                            and requested_resistance in resistance_sets)
    technology_qualifiers = [
        (r'thin[ -]?film', r'薄膜|thin[ -]?film'),
        (r'cryogenic', r'低温型|低温技术|cryogenic'),
        (r'ceramic', r'陶瓷|ceramic'), (r'round', r'圆形|round'),
        (r'housing', r'外壳|壳体|housing'),
        (r'4[ -]?wire', r'四线|4[ -]?wire'),
        (r'gost', r'GOST'),
    ]
    def literal_catalog_value(value):
        value = str(value).strip()
        if not value:
            return False
        for match in re.finditer(re.escape(value), question, re.I):
            prefix = question[max(0, match.start()-60):match.start()]
            if re.search(r'(?:技术(?:字段|值)?|technology|连接类型|connection[_ ]type|导线结构|wire[_ ]construction)'
                         r'\s*(?:必须|限定|严格)?\s*(?:为|等于|=|:|：|is|must be)\s*[\"\x27“]?$', prefix, re.I):
                return True
        return False
    def explicit_technology(value):
        value = str(value).strip()
        if literal_catalog_value(value):
            return True
        required = [source for token, source in technology_qualifiers if re.search(token, value, re.I)]
        return bool(required) and all(re.search(source, question, re.I) for source in required)
    wire_phrase = re.compile(
        r'绝缘(?:导线|引线|电线|绞线)|(?:导线|引线|电线)(?:必须|需要|应)?绝缘|'
        r'(?<![A-Za-z])insulated\s+(?:stranded\s+)?(?:wires?|leads?)(?![A-Za-z])|'
        r'(?<![A-Za-z])(?:wire|lead)\s+insulation(?![A-Za-z])', re.I)
    def positive_source(match):
        return not re.search(r'(?:不(?:需要|要|用)?|无需|不要|非|\bnot|\bno)\s*$',
                             question[max(0, match.start()-10):match.start()], re.I)
    explicit_wire_insulation = any(positive_source(m) for m in wire_phrase.finditer(question or ''))
    semantic_errors = []
    units = [(op, None) for op in plan.operations]
    units.extend((op, group.group_id) for group in plan.filter_groups
                 if group.action not in {'remove', 'clear'} for op in group.conditions)
    for op, group_id in units:
        if op.action in {'remove', 'clear'}:
            continue
        reason = None
        values = op.value if isinstance(op.value, list) else [op.value]
        if (op.field == 'sensor_technology' and op.operator in {'=', 'in'}
                and pt_identity_complete and not all(explicit_technology(v) for v in values)):
            reason = 'UNSUPPORTED_RTD_TECHNOLOGY_LITERAL'
        whole_structure = bool(re.search(
            r'完全绝缘|整体绝缘|全绝缘|(?:fully|completely)\s+insulated|'
            r'insulated\s+(?:structure|assembly|body)', question, re.I))
        literal_wire_value = all(literal_catalog_value(v) for v in values)
        if (op.field == 'wire_construction' and op.operator in {'=', 'in'}
                and (whole_structure or any(re.search(r'insulat', str(v), re.I) for v in values))
                and not explicit_wire_insulation and not literal_wire_value):
            reason = 'UNVERIFIED_STRUCTURE_TO_WIRE_INSULATION'
        if (op.field == 'connection_type' and op.operator in {'=', 'in', 'contains'}
                and re.search(r'两线制|二线制|two[ -]?wire|(?<!\d)2[ -]?wire',
                              question, re.I)
                and not re.search(r'2P|焊盘|触点|连接类型|connection[_ ]type|引线连接|wired?\s+connection', question, re.I)
                and not all(literal_catalog_value(v) for v in values)):
            reason = 'UNVERIFIED_WIRE_COUNT_TO_CONNECTION_TYPE'
        if reason:
            error = {'reason': reason, 'operation': op.to_dict()}
            if group_id is not None:
                error['group_id'] = group_id
            semantic_errors.append(error)
    if semantic_errors:
        validation = plan.raw.setdefault('operation_validation', {})
        errors = validation.setdefault('errors', [])
        for error in semantic_errors:
            if error not in errors:
                errors.append(error)
        plan.raw['semantic_pending_requirements'] = [
            {'status': 'UNKNOWN', 'original_request': question, **error}
            for error in semantic_errors]
        diagnostics['unsupported_constraints'].extend(semantic_errors)
        diagnostics['warnings'].extend(error['reason'] for error in semantic_errors)
    if (pt and len(pt) == len(designations) and material_preserved
            and requested_resistance in resistance_sets and not explicit_configuration):
        def designation_only_technology(op):
            if op.field != 'sensor_technology' or op.operator not in {'=', 'in'} or op.action in {'remove', 'clear'}:
                return False
            values = op.value if isinstance(op.value, list) else [op.value]
            if any(str(value).strip() and str(value).casefold() in question.casefold() for value in values):
                return False
            source = str(op.source_text or '')
            source_matches = list(RTD_DESIGNATION_RE.finditer(source))
            if not source_matches or any(m.group('symbol').casefold() != 'pt' for m in source_matches):
                return False
            residue = RTD_DESIGNATION_RE.sub('', source)
            residue = re.sub(r'\bor\b|\band\b|或|和|及|型号|[\s/、，,;；()（）]+', '', residue, flags=re.I)
            return (not residue and {float(m.group('resistance')) for m in source_matches} <= requested_resistance)
        removed = [o for o in plan.operations if designation_only_technology(o)]
        plan.operations = [o for o in plan.operations if not designation_only_technology(o)]
        for group in list(plan.filter_groups):
            # Removing one arm from a mixed OR would change its meaning.
            if group.action not in {'remove', 'clear'} and group.conditions and all(designation_only_technology(o) for o in group.conditions):
                removed.extend(group.conditions)
                plan.filter_groups.remove(group)
        for op in removed:
            diagnostics['removed_constraints'].append({'constraint': op.to_dict(),
                'reason': 'pt_designation_already_encoded_no_independent_technology_source'})

    intent = customization_intent(question)
    if intent:
        plan.raw['customization_intent'] = intent
    single_pt_request = bool(re.search(r'(?:推荐|选|选择).{0,6}(?:一个|一款|单个)', question)) and bool(re.search(r'(?<![A-Za-z])Pt\s*\d+', question, re.I))
    if intent or single_pt_request:
        # A two-pad solder contact is not evidence of a two-wire configuration.
        # PT1000 supplies material/resistance, not one exact catalog technology
        # wording. Existing designation enforcement owns those explicit facts.
        def unsupported_custom_mapping(op):
            if op.action in {'remove', 'clear'}:
                return False
            if (op.field == 'connection_type' and re.search(r'两线制|2[- ]?wire', question, re.I)
                    and re.search(r'2P\s*contacts?', str(op.value), re.I)
                    and not re.search(r'2P|焊盘', question, re.I)):
                return True
            return (op.field == 'sensor_technology' and bool(re.search(r'(?<![A-Za-z])Pt\s*\d+', question, re.I))
                    and not re.search(r'薄膜|厚膜|绕线|陶瓷|封装|安装|贴装|贴片|工艺|thin.film|thick.film|wire.wound|ceramic|housing|package|mount|\bSMD\b|\bSMT\b', question, re.I)
                    and not any(str(value).strip() and str(value).casefold() in question.casefold()
                                for value in (op.value if isinstance(op.value, list) else [op.value])))
        rejected_mappings = [op for op in plan.operations if unsupported_custom_mapping(op)]
        plan.operations = [op for op in plan.operations if not unsupported_custom_mapping(op)]
        for group in plan.filter_groups:
            rejected_mappings.extend(op for op in group.conditions if unsupported_custom_mapping(op))
            group.conditions = [op for op in group.conditions if not unsupported_custom_mapping(op)]
        plan.filter_groups = [group for group in plan.filter_groups if group.conditions]
        for op in rejected_mappings:
            diagnostics['removed_constraints'].append({'constraint':op.to_dict(), 'reason':'nearby_catalog_wording_not_explicit_configuration'})
    if intent == 'CUSTOMIZATION_INQUIRY':
        def not_custom(op):
            return op.action in {'remove', 'clear'} or not re.search(
                r'custom|定制|customer.specific', op.field + ' ' + str(op.value), re.I)
        plan.operations = [op for op in plan.operations if not_custom(op)]
        for group in plan.filter_groups:
            group.conditions = [op for op in group.conditions if not_custom(op)]
        plan.filter_groups = [g for g in plan.filter_groups if g.conditions]
    if intent or unresolved_preferences(question):
        plan.scenario = question
        plan.scenario_action = 'replace'
        plan.raw['unverified_preferences'] = unresolved_preferences(question)

    dimension_intent = _dimension_intent(question)
    if dimension_intent:
        match, expected_dimensions = dimension_intent
        dimension_source = match.group(0)
        package_names = {"package_" + field for field, _ in expected_dimensions}
        bound_package = [op for op in plan.operations
                         if op.field in package_names and dimension_source in op.source_text]
        if bound_package and not re.search(r"封装|package", question, re.I):
            plan.operations = [op for op in plan.operations if op not in bound_package]
            plan.raw["dimension_object_unresolved"] = True
            for op in bound_package:
                diagnostics["removed_constraints"].append(
                    {"constraint": op.to_dict(), "reason": "dimension_object_unconfirmed"}
                )
            expected_dimensions = []
        elif bound_package:
            expected_dimensions = []
        unsupported_sort_fields = {"package_length", "package_width", "package_height"}
        removed_sort = [item for item in plan.sort if item.field in unsupported_sort_fields]
        plan.sort = [item for item in plan.sort if item.field not in unsupported_sort_fields]
        for item in removed_sort:
            diagnostics["removed_constraints"].append(
                {"constraint": item.to_dict(), "reason": "physical_dimension_is_not_package_dimension_sort"}
            )
        expected_fields = {field for field, _value in expected_dimensions}
        available_fields = {field for field in expected_fields if field in registry}

        removed_size = [op for op in plan.operations if op.field == "size"]
        plan.operations = [op for op in plan.operations if op.field != "size"]
        for group in plan.filter_groups:
            removed_size.extend(cond for cond in group.conditions if cond.field == "size")
            group.conditions = [cond for cond in group.conditions if cond.field != "size"]
        plan.filter_groups = [group for group in plan.filter_groups if group.conditions]
        for operation in removed_size:
            diagnostics["unsupported_constraints"].append(operation.to_dict())
            diagnostics["removed_constraints"].append(
                {"constraint": operation.to_dict(), "reason": "physical_dimension_is_not_size_code"}
            )

        for field, expected in expected_dimensions:
            if field not in available_fields:
                diagnostics["warnings"].append(f"field_not_available:{field}")
                continue
            candidates = [op for op in plan.operations if op.field == field]
            candidates.extend(
                cond
                for group in plan.filter_groups
                for cond in group.conditions
                if cond.field == field
            )
            if any(_is_expected_dimension(op, expected) for op in candidates):
                continue

            diagnostics["missing_constraints"].append(
                {"field": field, "operator": "<=", "value": expected, "unit": "mm"}
            )
            displaced = [op for op in candidates if not _is_expected_dimension(op, expected)]
            plan.operations = [op for op in plan.operations if op.field != field]
            for group in plan.filter_groups:
                group.conditions = [cond for cond in group.conditions if cond.field != field]
            plan.filter_groups = [group for group in plan.filter_groups if group.conditions]
            for operation in displaced:
                diagnostics["removed_constraints"].append(
                    {"constraint": operation.to_dict(), "reason": "replaced_by_explicit_dimension"}
                )
            recovered = FilterOperation(
                field=field,
                operator="<=",
                value=int(expected) if expected.is_integer() else expected,
                unit="mm",
                action="replace",
                source_text=match.group(0),
            )
            plan.operations.append(recovered)
            diagnostics["recovered_constraints"].append(recovered.to_dict())

    if _IEC_60751_RE.search(question or "") and not _EXPLICIT_TOLERANCE_RE.search(question or ""):
        unsupported_fields = {"tolerance_class", "characteristics_curve"}
        unsupported = [op for op in plan.operations if op.field in unsupported_fields]
        plan.operations = [op for op in plan.operations if op.field not in unsupported_fields]
        for group in plan.filter_groups:
            unsupported.extend(cond for cond in group.conditions if cond.field in unsupported_fields)
            group.conditions = [cond for cond in group.conditions if cond.field not in unsupported_fields]
        plan.filter_groups = [group for group in plan.filter_groups if group.conditions]
        for operation in unsupported:
            diagnostics["unsupported_constraints"].append(operation.to_dict())
            diagnostics["removed_constraints"].append(
                {"constraint": operation.to_dict(), "reason": "iec_derived_narrowing_not_explicit_in_user_text"}
            )

    unsupported = []
    kept = []
    for operation in plan.operations:
        reason = _unsupported_scenario_constraint(question, operation)
        if reason:
            unsupported.append((operation, reason))
        else:
            kept.append(operation)
    plan.operations = kept
    for group in plan.filter_groups:
        kept = []
        for operation in group.conditions:
            reason = _unsupported_scenario_constraint(question, operation)
            if reason:
                unsupported.append((operation, reason))
            else:
                kept.append(operation)
        group.conditions = kept
    plan.filter_groups = [group for group in plan.filter_groups if group.conditions]
    for operation, reason in unsupported:
        diagnostics["unsupported_constraints"].append(operation.to_dict())
        diagnostics["removed_constraints"].append(
            {"constraint": operation.to_dict(), "reason": reason}
        )

    if _GENERIC_TSIC_RE.search(question or "") and _DIGITAL_OUTPUT_RE.search(question or ""):
        fields = sorted(_DIGITAL_FIELDS & set(registry))
        if fields and "product_name" in registry:
            displaced_fields = _SIGNAL_CAPABILITY_FIELDS | {"product_name"}
            if not _EXPLICIT_IC_RE.search(question):
                displaced_fields.add("sensor_technology")
            displaced = [op for op in plan.operations if op.field in displaced_fields]
            plan.operations = [op for op in plan.operations if op.field not in displaced_fields]
            for group in plan.filter_groups:
                displaced.extend(op for op in group.conditions if op.field in displaced_fields)
                group.conditions = [op for op in group.conditions if op.field not in displaced_fields]
            plan.filter_groups = [group for group in plan.filter_groups if group.conditions]
            for operation in displaced:
                diagnostics["removed_constraints"].append(
                    {"constraint": operation.to_dict(), "reason": "replaced_by_tsic_digital_capability"}
                )
            plan.operations.append(FilterOperation(
                field="product_name", operator="contains", value="TSic",
                action="replace", source_text="TSic",
            ))
            plan.filter_groups.append(FilterGroup(
                group_id="tsic_digital_capability", logic="or", action="replace",
                conditions=[FilterOperation(
                    field=field, operator="contains", value="digital",
                    action="replace", source_text=question,
                ) for field in fields],
            ))
            diagnostics["recovered_constraints"].append({
                "field": "digital_output_capability", "fields": fields, "product_family": "TSic"
            })

    if diagnostics["recovered_constraints"] or diagnostics["removed_constraints"]:
        diagnostics["status"] = "repaired"
    elif diagnostics["warnings"]:
        diagnostics["status"] = "warning"
    plan.raw["constraint_integrity_guard"] = diagnostics
    return plan
