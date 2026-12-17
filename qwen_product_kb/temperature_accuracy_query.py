"""Small request parser and fixed rendering for the precomputed lookup."""
from __future__ import annotations

import re
from copy import deepcopy
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR

from temperature_accuracy_lookup import load_lookup, qualifying_records

NUMBER = r'[+-]?\d+(?:\.\d+)?'
UNIT = r'(?:°\s*C|℃|摄氏度|K)'
ERROR = re.compile(r'(?:±|\+\s*/\s*-|精度\s*(?:要求)?\s*(?:不超过|小于等于|≤|<=))\s*(\d+(?:\.\d+)?)\s*'+UNIT+r'(?![A-Za-z/])', re.I)


POINT_UNIT = r'(?:°\s*C|℃|摄氏度)'


def _binding(question: str) -> tuple[bool, dict | None]:
    whole = bool(re.search(r'整个|全(?:温|区|程)|全程|均(?:须|需|要|达到|满足|保证)|都(?:须|需|要|保证|达到|满足)|throughout|entire', question, re.I))
    interval = re.search(r'('+NUMBER+r')\s*(?:~|～|–|—|至|到|-)\s*('+NUMBER+r')\s*'+POINT_UNIT, question, re.I)
    if whole:
        target = None
        if interval and float(interval[1]) <= float(interval[2]):
            target = dict(kind='interval', value_c=[float(interval[1]), float(interval[2])])
        return True, target
    point_patterns = [
        r'(?:在|于)\s*('+NUMBER+r')\s*'+POINT_UNIT+r'\s*(?:时|处|下|点)?[，,:：\s]*(?:必须|需要|需|要|能|能够|保证|达到|满足|精度)',
        r'('+NUMBER+r')\s*'+POINT_UNIT+r'\s*(?:时|处|下|点)\s*(?:必须|需要|需|要|能|能够|保证|达到|满足|精度)',
        r'('+NUMBER+r')\s*'+POINT_UNIT+r'\s*(?:必须|保证|达到|满足)',
        r'(?:达到|满足|保证).{0,30}(?:在|于)\s*('+NUMBER+r')\s*'+POINT_UNIT,
    ]
    for pattern in point_patterns:
        match = re.search(pattern, question, re.I)
        if match:
            return True, dict(kind='point', value_c=float(match[1]))
    # @/at belongs to the preceding absolute precision expression, not another
    # parameter's reference temperature. Never invent a binding from co-occurrence.
    for error in ERROR.finditer(question):
        match = re.match(r'\s*(?:@|\bat\b)\s*('+NUMBER+r')\s*'+POINT_UNIT, question[error.end():], re.I)
        if match:
            return True, dict(kind='point', value_c=float(match[1]))
    return False, None


def measurement_target(question: str) -> dict | None:
    """Bind a single measurement range/point in the current user utterance."""
    if _independent_requested(question) or re.search(r"分别|独立|或者|\bor\b", question, re.I):
        return None
    context = r"(?:工作温(?:度)?范围|工作温区|测量范围|测量温度|测量|工作温度)"
    interval = re.compile(
        rf"{context}[^\d+\-，。；;]{{0,10}}({NUMBER})\s*(?:{POINT_UNIT})?\s*(?:~|～|–|—|至|到|-)\s*({NUMBER})\s*{POINT_UNIT}", re.I
    )
    ranges = list(interval.finditer(question))
    if ranges:
        if len(ranges) != 1:
            return None
        lo, hi = map(float, ranges[0].groups())
        return dict(kind="interval", value_c=[lo, hi]) if lo <= hi else None
    points = list(re.finditer(rf"{context}[^\d+\-，。；;]{{0,10}}({NUMBER})\s*{POINT_UNIT}", question, re.I))
    if len(points) == 1:
        return dict(kind="point", value_c=float(points[0][1]))
    return None


def class_accuracy_request(question: str, _groups: list) -> dict | None:
    target = measurement_target(question)
    labels = set(value.upper() for pair in re.findall(r"(?:class\s+([yabc])(?![A-Za-z])|(?<![A-Za-z])([yabc])\s*级)", question, re.I) for value in pair if value)
    if not target or len(labels) != 1:
        return None
    if re.search(r"非铂|镍|nickel|gost", question, re.I):
        return None
    label = labels.pop()
    codes = dict(Y="F0.1", A="F0.15", B="F0.3", C="F0.6")
    better = bool(re.search(r"或以上|以上|更高|更好|至少|or better", question, re.I))
    allowed = list(codes.values())[:list(codes).index(label) + 1] if better else [codes[label]]
    return dict(temperature_binding_mode="EXPLICIT", temperature_target=target,
                allowed_grade_codes=allowed, grade_label=f"{label} 级"+("或更高" if better else ""),
                source_text=question, status="REQUESTED")


def _independent_requested(question: str) -> bool:
    return bool(re.search(r'无需在.{0,20}(?:保证|满足|达到)精度|精度.{0,12}(?:不用|不必|无需|不再).{0,15}(?:限定|绑定|温度点)|(?:改为|切换).{0,6}(?:Independent|独立精度)', question, re.I))


def accuracy_clear_requested(question: str) -> bool:
    return bool(re.search(r'(?:取消|移除|去掉|清除|清空|不限制|不要求).{0,8}精度|(?:clear|remove)\s+accuracy', question, re.I))


def parse_accuracy_request(question: str) -> dict | None:
    matches = list(ERROR.finditer(question))
    if not matches:
        return None
    # %FS / %reading / coefficients must never enter absolute temperature lookup.
    if re.search(r'%\s*(?:FS|reading|full.scale)|ppm\s*/\s*K', question, re.I):
        return None
    thresholds = {float(m[1]) for m in matches}
    explicit, target = _binding(question)
    target = target or measurement_target(question)
    explicit = explicit or target is not None
    if _independent_requested(question):
        explicit, target = False, None
    request = dict(threshold_abs_c=min(thresholds), temperature_binding_mode='EXPLICIT' if explicit or len(thresholds)>1 else 'INDEPENDENT',
                status='AMBIGUOUS_THRESHOLDS' if len(thresholds)>1 else 'REQUESTED', source_text=question)
    if explicit:
        request.update(temperature_target=target, binding_evidence=dict(source_text=question, target_origin='CURRENT_UTTERANCE'))
    return request


def update_request(question: str, previous: dict | None, *, reset: bool = False,
                   operating_context=None, diagnostics: list | None = None) -> dict | None:
    old = None if reset else deepcopy(previous)
    if _independent_requested(question) and old:
        old['temperature_binding_mode'] = 'INDEPENDENT'
        old.pop('temperature_target', None); old.pop('binding_evidence', None)
        old['source_text'] = question
        parsed = parse_accuracy_request(question)
        if parsed:
            old['threshold_abs_c'] = parsed['threshold_abs_c']
        return old
    if accuracy_clear_requested(question):
        return None
    parsed = parse_accuracy_request(question)
    if parsed and parsed['status'] == 'AMBIGUOUS_THRESHOLDS' and old:
        if diagnostics is not None: diagnostics.append('INVALID_ACCURACY_PATCH:AMBIGUOUS_THRESHOLDS')
        return old
    if parsed:
        if ((old and parsed['temperature_binding_mode'] == 'EXPLICIT' and not parsed.get('temperature_target'))
                    or (re.search(r'explicit|强绑定', question, re.I) and not parsed.get('temperature_target'))):
            if diagnostics is not None: diagnostics.append('INVALID_ACCURACY_PATCH:MISSING_TARGET')
            return old
        if old and old.get('temperature_binding_mode') == 'EXPLICIT' and parsed['temperature_binding_mode'] == 'INDEPENDENT':
            old.update(threshold_abs_c=parsed['threshold_abs_c'], source_text=question)
            return old
        return parsed
    if not old:
        if re.search(r'±|explicit|精度.{0,8}模式', question, re.I) and diagnostics is not None:
            diagnostics.append('INVALID_ACCURACY_PATCH:MISSING_TARGET_OR_THRESHOLD')
        return None
    explicit, target = _binding(question)
    origin = 'CURRENT_UTTERANCE'
    if explicit and target is None and re.search(r'(?:之前|上轮|那个).{0,8}工作区间', question):
        intervals = [o.value for o in operating_context or [] if o.field == 'operating_temperature_range'
                     and o.operator == 'covers' and isinstance(o.value, (list, tuple)) and len(o.value) == 2
                     and o.unit in {'°C', '℃'}]
        if len(intervals) == 1:
            target = dict(kind='interval', value_c=list(intervals[0]))
            origin = 'OPERATING_CONTEXT_REFERENCE'
    if explicit and target is not None:
        old.update(temperature_binding_mode='EXPLICIT', temperature_target=target, source_text=question,
                   binding_evidence=dict(source_text=question, target_origin=origin))
        return old
    if explicit or re.search(r'±|explicit|精度.{0,8}模式', question, re.I):
        if diagnostics is not None: diagnostics.append('INVALID_ACCURACY_PATCH:MISSING_TARGET_OR_THRESHOLD')
    return old


def remove_legacy_accuracy_filters(state) -> None:
    """Only after a valid absolute request exists; keep class/operating facts."""
    fields = {'accuracy', 'accuracy_class', 'temperature_sensor_accuracy'}
    state.filters = [o for o in state.filters if o.field not in fields]
    from dataclasses import replace
    state.filter_groups = [replace(g, conditions=[o for o in g.conditions if o.field not in fields])
                           for g in state.filter_groups]
    state.filter_groups = [g for g in state.filter_groups if g.conditions]


def accuracy_results(products: list[dict], request: dict, data: dict | None = None) -> tuple[list[dict], dict]:
    explicit = request["temperature_binding_mode"] == "EXPLICIT"
    target = request.get("temperature_target")
    metadata = dict(ordinary_candidate_count=len(products), qualified_candidate_count=0)
    if explicit and not target:
        metadata["status"] = "NOT_VERIFIED_AT_REQUESTED_TEMPERATURE"
        return [], metadata
    data = load_lookup() if data is None else data
    if not explicit:
        selected = qualifying_records(products, request["threshold_abs_c"], data)
        status = "INDEPENDENT_LOOKUP_MATCHED"
    else:
        wanted = target["value_c"]
        left, right = map(lambda value: Decimal(str(value)), wanted if target["kind"] == "interval" else [wanted, wanted])
        threshold = request.get("threshold_abs_c")
        threshold = Decimal(str(threshold)) if threshold is not None else None
        allowed = request.get("allowed_grade_codes")
        selected = []
        evidence = {"verified": [], "partial": [], "nonmatch": [], "unknown": []}
        best_partial = None
        best_error = None
        for product in products:
            ident = product["variant_id"]
            fact = data.get("variants", {}).get(ident, {})
            rule = data.get("rules", {}).get(fact.get("iec_rule_code"))
            if not fact.get("eligible") or not rule or rule.get("formula_kind") != "A_PLUS_B_ABS_T":
                evidence["unknown"].append(ident)
                continue
            lo = max(left, Decimal(str(fact["effective_temp_min_c"])))
            hi = min(right, Decimal(str(fact["effective_temp_max_c"])))
            if allowed and fact["iec_rule_code"] not in allowed:
                evidence["nonmatch"].append(ident)
                continue
            if lo > hi:
                evidence["unknown"].append(ident)
                continue
            intercept = Decimal(rule["formula_a_c"])
            slope = Decimal(rule["formula_b_c_per_c"])
            near = Decimal(0) if lo <= 0 <= hi else min(abs(lo), abs(hi))
            worst = intercept + slope * max(abs(lo), abs(hi))
            if threshold is not None and lo == left and hi == right and worst > threshold:
                choice = (worst, str(product.get("order_code") or ""), product)
                if best_error is None or choice[:2] < best_error[:2]:
                    best_error = choice
            if threshold is not None and intercept + slope * near > threshold:
                evidence["nonmatch" if lo == left and hi == right else "unknown"].append(ident)
            elif lo != left or hi != right or (threshold is not None and intercept + slope * max(abs(lo), abs(hi)) > threshold):
                evidence["partial"].append(ident)
                if threshold is not None and slope > 0:
                    radius = (threshold - intercept) / slope
                    lo, hi = max(lo, -radius), min(hi, radius)
                step = Decimal("0.1")
                lo = (lo / step).to_integral_value(rounding=ROUND_CEILING) * step
                hi = (hi / step).to_integral_value(rounding=ROUND_FLOOR) * step
                if lo <= hi:
                    choice = (hi - lo, str(product.get("order_code") or ""), product, lo, hi, fact)
                    if best_partial is None or choice[:2] > best_partial[:2]:
                        best_partial = choice
            else:
                evidence["verified"].append(ident)
                selected.append(dict(product, temperature_accuracy_lookup=fact))
        metadata["accuracy_evidence"] = evidence
        if not selected and best_partial is not None:
            _, _, product, lo, hi, fact = best_partial
            metadata["accuracy_partial_example"] = dict(order_code=product.get("order_code"),
                       name=product.get("product_name"), lower=float(lo), upper=float(hi),
                       basis=fact.get("range_basis"), variant_id=product["variant_id"])
        if not selected and best_error is not None:
            worst, _, product = best_error
            metadata["accuracy_error_example"] = dict(order_code=product.get("order_code"),
                       name=product.get("product_name"), error=str(worst), variant_id=product["variant_id"])
        status = "BOUND_ACCURACY_MATCHED" if selected else "NO_VERIFIED_ACCURACY_MATCH"
    metadata.update(status=status, qualified_candidate_count=len(selected),
                    source_fingerprint=data.get("source_fingerprint"), rule_set_id=data.get("rule_set_id"))
    return selected, metadata


def render_accuracy_answer(products: list[dict], request: dict, metadata: dict, limit: int) -> str:
    status = metadata["status"]
    if status == "NOT_VERIFIED_AT_REQUESTED_TEMPERATURE":
        return "请确认在哪个温度点或整个温区需要达到所述精度。"
    if status == "LOOKUP_UNAVAILABLE":
        return "目前无法核验温度精度，请提供产品规格书或向技术支持确认。"
    bound = request["temperature_binding_mode"] == "EXPLICIT"
    target = request.get("temperature_target", {}).get("value_c") if bound else None
    scope = (f"{target[0]:g} 至 {target[1]:g} °C" if isinstance(target, list)
             else f"{target:g} °C" if target is not None else "部分温度点")
    threshold = request.get("threshold_abs_c")
    accuracy = f"±{threshold:g} °C" if threshold is not None else request["grade_label"]
    if bound:
        prefix = f"在 {scope} 内，现有资料可核实满足 {accuracy}的产品有 {len(products)} 款。"
        evidence = metadata.get("accuracy_evidence", {})
        partial = len(evidence.get("partial", []))
        unknown = len(evidence.get("unknown", []))
        detail = (f"另有 {partial} 款仅得到部分温区的支持，{unknown} 款证据不足。"
                  "工作温区与精度适用温区分别核对；误差公式取所需区间的最大绝对误差。")
        lines = [prefix,detail]
        example = metadata.get("accuracy_partial_example")
        if example:
            lines.append(f"若保持 {accuracy}，可参考 {example['name']}（{example['order_code']}）"
                         f"在 {example['lower']:g} 至 {example['upper']:g} °C 的支持范围。")
        example = metadata.get("accuracy_error_example")
        if example:
            error = Decimal(example['error']).normalize()
            lines.append(f"若保持 {scope}，{example['name']}（{example['order_code']}）按同一规则计算的最大误差上界为 ±{error:f} °C。")
        if metadata.get("accuracy_partial_example") or metadata.get("accuracy_error_example") or products:
            lines.append("这些结果来自项目精度规则及已有产品资料。需要更改温区或目标精度时，请先确认新的要求。")
    else:
        lines = [f"找到 {len(products)} 款在部分温度点可达到 {accuracy}的产品。"
                 "若需在指定温度下保持该精度，请告诉我温度点或温区。"]
    if not products:
        if threshold is not None and threshold < 0.1:
            lines.append("项目采用的常规铂电阻四个等级中，最小基础误差上界为 ±0.10 °C，且随温度绝对值增加；公式仅在各等级适用温区内有效。")
        lines.append("特殊等级、其他传感器技术或定制方案需按专属资料另行核验。")
        return "\n\n".join(lines)
    lines.append(f"以下展示 {min(len(products),limit)} 款：")
    for product in products[:limit]:
        fact = product["temperature_accuracy_lookup"]
        lines.append(f"- {product.get('product_name','')}（订货号 {product.get('order_code') or '待确认'}），"
                     f"工作温区 [{fact['operating_temp_min_c']:g}, {fact['operating_temp_max_c']:g}] °C，精度适用温区 {fact['effective_temp_min_c']:g} 至 {fact['effective_temp_max_c']:g} °C，"
                     f"{fact['formula_display']}。")
    return "\n".join(lines)
