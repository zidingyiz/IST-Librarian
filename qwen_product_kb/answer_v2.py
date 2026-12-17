"""Answer composition for the experimental Query Schema V2 path."""

from __future__ import annotations

import json
import re

from kb import Settings
from product_filter_v2 import render_field_value, render_filter_evidence
from query_schema_v2 import QueryState, presentation_field_registry as build_field_registry
from answer_integrity import (build_contract, model_instruction, requires_integrity,
                              render_answer, validate_model_output, answer_completion, application_requirement, application_followup)


def _product_advantage_requested(question: str) -> bool:
    return bool(re.search(r"优势|优点|卖点|亮点|特点|特色|强项", question, re.I))


def _product_profile_text(
    products: list[dict],
    manifest: dict,
    *,
    max_fields: int = 40,
) -> str:
    """Render direct, deduplicated product facts for feature/advantage analysis."""
    if not products:
        return "产品资料暂未提供可分析的参数。"
    registry = build_field_registry(manifest, products[0].get("category"))
    lines = [
        f"基础型号：{products[0].get('model_name') or '-'}",
        f"该基础型号下纳入分析的产品变体数：{len(products)}",
    ]
    rendered_fields = 0
    for field, metadata in registry.items():
        if field in {"product_name", "order_code", "model_name"}:
            continue
        values = list(
            dict.fromkeys(
                value
                for item in products
                if (value := render_field_value(item, field)) != "资料未提供"
            )
        )
        if not values:
            continue
        label = metadata.get("label") or field
        if len(values) == 1:
            lines.append(f"- {label}：{values[0]}")
        else:
            shown = "；".join(values[:8])
            suffix = f"；另有 {len(values) - 8} 种" if len(values) > 8 else ""
            lines.append(f"- {label}（可选规格）：{shown}{suffix}")
        rendered_fields += 1
        if rendered_fields >= max_fields:
            break
    return "\n".join(lines)


def _condition_text(field: str, operator: str, value: object, unit: str | None, registry: dict) -> str:
    from query_schema_v2 import field_display_label
    label = field_display_label(field, registry.get(field, {}).get("label"))
    operator_text = {
        "contains": "包含",
        "covers": "覆盖",
        "<=": "不超过",
        ">=": "不低于",
        "<": "小于",
        ">": "大于",
        "=": "等于",
        "in": "可为",
        "max>=": "上限不低于", "max<=": "上限不超过",
        "min>=": "下限不低于", "min<=": "下限不超过",
    }.get(operator, operator)
    return f"{label} {operator_text} {value}{unit or ''}"


def _candidate_table(
    products: list[dict],
    state: QueryState,
    manifest: dict,
    tightening: list[dict] | None = None,
    *,
    parameter_contract: bool = False,
) -> str:
    if parameter_contract:
        products = _unique_variant_products(products)
    shown = products[: state.limit]
    registry = build_field_registry(manifest, state.category)
    requested_fields = list(
        dict.fromkeys([item.field for item in state.sort] + list(state.select_fields))
    )
    if parameter_contract:
        requested_fields = list(dict.fromkeys(requested_fields + [
            'nominal_resistance', 'tolerance_class', 'operating_temperature_range']))
    selected = [
        field
        for field in requested_fields
        if field in registry
        and field not in {"product_name", "order_code"}
        and any(render_field_value(item, field) != "资料未提供" for item in shown)
    ]
    from query_schema_v2 import field_display_label
    headers = [field_display_label(field, registry[field].get("label")).split("（", 1)[0] for field in selected]
    lines = ([f"有 {len(products)} 款产品符合已核对的参数；本次列出 {len(shown)} 款。"]
             if parameter_contract else
             [f"根据现有产品资料，共有 {len(products)} 款产品满足当前筛选要求。"])
    metric_labels = {
        "value": "数值",
        "min": "区间下限",
        "max": "区间上限",
        "span": "区间跨度",
    }
    direction_labels = {"asc": "从低到高", "desc": "从高到低"}
    if state.sort:
        descriptions = []
        for operation in state.sort:
            field_label = registry.get(operation.field, {}).get("label") or operation.field
            descriptions.append(
                f"{field_label}的{metric_labels.get(operation.metric, '数值')}"
                f"{direction_labels.get(operation.direction, operation.direction)}"
            )
        lines.append("结果已按" + "、".join(descriptions) + "排序。")
    lines.extend([
        "",
        "| " + " | ".join(["产品名", "订货号", *headers]) + " |",
        "| " + " | ".join(["---"] * (2 + len(headers))) + " |",
    ])
    for item in shown:
        selected_values = [
            "-" if (value := render_field_value(item, field)) == "资料未提供" else value
            for field in selected
        ]
        values = [item.get('product_name') or '-', item.get('order_code') or '-'] + selected_values
        values = [str(value).replace('|', '\\|').replace('\n', ' ') for value in values]
        lines.append('| ' + ' | '.join(values) + ' |')
    if len(products) > len(shown) and not parameter_contract:
        lines.append(f"\n当前展示前 {len(shown)} 款。")
    if tightening:
        lines.extend(["", "结果较多，你可以继续按以下参数缩小范围："])
        for item in tightening:
            choices = "、".join(
                f"{choice['value']}（{choice['candidate_count']}款）"
                for choice in item.get("values", [])
            )
            lines.append(f"- {item.get('label') or item.get('field')}：{choices}")
    return "\n".join(lines)


def _unique_variant_products(products: list[dict]) -> list[dict]:
    """Keep Filter/Sort order and distinct Variants, never deduplicate by name."""
    seen = set()
    result = []
    for item in products:
        vid = item.get('variant_id')
        if vid and vid in seen:
            continue
        if vid:
            seen.add(vid)
        result.append(item)
    return result


def _temperature_selection(question: str, state: QueryState) -> bool:
    identity_fields = {'variant_id', 'model_id', 'product_name', 'model_name', 'order_code'}
    conditions = state.filters + [op for g in state.filter_groups for op in g.conditions]
    return (state.category == 'temperature_sensor'
            and not any(op.field in identity_fields for op in conditions)
            and not _product_advantage_requested(question)
            and bool(re.search(r'选型|推荐|筛选|帮.{0,6}选|\brecommend\b|\bselect\b', question, re.I)))


def _selection_missing_requirements(state: QueryState) -> list[str]:
    fields = {op.field for op in state.filters}
    fields.update(op.field for g in state.filter_groups for op in g.conditions)
    groups = [({'operating_temperature_range'}, '工作温区'),
              ({'tolerance_class', 'accuracy'}, '所需精度或等级'),
              ({'package_type', 'mounting_type', 'connection_type', 'wire_length', 'wire_material'}, '安装/封装及引线要求')]
    missing = [label for keys, label in groups if not fields.intersection(keys)]
    # Two independent technical requirements permit a neutral shortlist;
    # a shortlist still does not certify installation or application fitness.
    return missing if len(missing) > 1 else []


def _preliminary_display_fields(question: str, state: QueryState,
                                products: list[dict]) -> list[str]:
    """Admit parameter examples, without certifying application or ranking.

    Identity/material/resistance alone cannot justify a selection shortlist.
    A measured capability constraint or a preference with actual catalog
    values can justify a bounded table of DB matches.
    """
    conditions = state.filters + [op for group in state.filter_groups for op in group.conditions]
    identity = {'variant_id', 'model_id', 'product_name', 'model_name', 'order_code'}
    if any(op.field in identity for op in conditions):
        return []
    if not any(product.get('facts') for product in products[:state.limit]):
        return []
    capabilities = {
        'operating_temperature_range', 'length', 'width', 'height', 'diameter',
        'package_length', 'package_width', 'package_height', 'wire_length',
        'response_time', 'measurement_accuracy', 'conductivity_range',
        'operating_measurement_range', 'measurement_range',
    }
    def numeric(value):
        if isinstance(value, (list, tuple)):
            return bool(value) and all(numeric(v) for v in value)
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    meaningful = any(op.field in capabilities and numeric(op.value)
                     and op.action not in {'remove', 'clear'} for op in conditions)
    preference_fields = []
    if re.search(r'高浓度|high\s+concentration', question, re.I):
        preference_fields += ['conductivity_range', 'cell_constant']
    if re.search(r'响应.{0,8}快|响应时间尽可能|fast\s+response', question, re.I):
        preference_fields += ['response_time']
    if re.search(r'长期稳定|高稳定|低漂移|long.term\s+stabil', question, re.I):
        preference_fields += ['long_term_stability', 'long_term_drift', 'drift']
    available_preferences = [field for field in preference_fields
                             if any(p.get('facts') and render_field_value(p, field) != '资料未提供' for p in products[:state.limit])]
    if not meaningful and not available_preferences:
        return []
    fields = [op.field for op in conditions if op.field not in identity]
    fields += available_preferences
    return list(dict.fromkeys(fields))


def _preliminary_candidate_answer(question: str, state: QueryState,
                                  products: list[dict], manifest: dict,
                                  fields: list[str], preferences: list[str]) -> str:
    """Render DB_MATCH only; application evidence remains unverified."""
    from query_schema_v2 import field_display_label
    products = _unique_variant_products(products)
    shown = products[:state.limit]
    registry = build_field_registry(manifest, state.category)
    fields = [field for field in fields
              if any(render_field_value(p, field) != '资料未提供' for p in shown)]
    labels = [field_display_label(field, registry.get(field, {}).get('label')).split('（',1)[0] for field in fields]
    lines = [
        f'按已核实参数筛出的候选共 {len(products)} 款，本次展示 {len(shown)} 款。',
        '场景适用性尚未核验，显示顺序不代表性能优劣排序。',
        '',
        '| ' + ' | '.join(['产品名', '订货号'] + labels) + ' |',
        '| ' + ' | '.join(['---'] * (2 + len(fields))) + ' |',
    ]
    for product in shown:
        cells = [product.get('product_name') or '-', product.get('order_code') or '-']
        cells += [render_field_value(product, field) for field in fields]
        lines.append('| ' + ' | '.join(str(c).replace('|', '\\|').replace('\n', ' ') for c in cells) + ' |')
    has_followup = bool(preferences)
    lines += list(dict.fromkeys(preferences)) if 'conductivity_range' not in fields else []
    if 'conductivity_range' in fields:
        if not state.ai_suggested_fields:
            lines.append('电导率量程不能直接换算为实际介质浓度。')
        lines.append(application_followup(state.category))
        return '\n'.join(lines)
    if 'response_time' in fields:
        lines.append('Fast 是目录定性标签；没有相同测试介质、流速、安装方式及响应定义时，不能与秒数直接比较或宣称更快。')
    if re.search(r'PCB|电路板', question, re.I):
        lines.append('PCB 安装适配尚未核验；响应时间字段不能证明该候选可安装在 PCB 上。')
    if re.search(r'冷却液|coolant', question, re.I):
        lines.append('冷却液介质兼容性及该应用场景适配尚未核验，不能据此确认适用于燃料电池冷却液。')
    missing = _selection_missing_requirements(state)
    next_steps = '、'.join(missing) if missing else '尚缺的工况、比较目标及验证条件'
    if not has_followup:
        lines.append('下一步请补充' + next_steps + '，以继续缩小候选。')
    return '\n'.join(lines)


def _parameter_selection_answer(question: str, state: QueryState, products: list[dict],
                                knowledge_hits: list[dict], manifest: dict) -> str:
    """Own admission, count and rows in code; no free-form model re-approval."""
    from product_filter_v2 import _values
    products = _unique_variant_products(products)
    lines = [_candidate_table(products, state, manifest, parameter_contract=True)]
    lines.append('目前只确认表中列出的参数；安装、兼容性和使用工况仍需核对。')
    conflicts = []
    for item in products:
        values = {str(f.get('value')).strip() for f in _values(item, 'nominal_resistance')}
        if len(values) > 1:
            conflicts.append(str(item.get('variant_id') or 'UNKNOWN'))
    if conflicts:
        lines.append('部分目录记录的阻值存在冲突，建议以具体订货号的规格书核实。')
    return '\n\n'.join(lines)


def _invalid_candidate_names(answer: str, products: list[dict], manifest: dict) -> list[str]:
    allowed = {str(item.get("product_name", "")).casefold() for item in products}
    invalid = []
    for item in manifest.get("chunks", []):
        if item.get("record_type") not in {"variant", "unclassified_product"}:
            continue
        name = str(item.get("product_name") or "").strip()
        if name and name.casefold() not in allowed and re.search(re.escape(name), answer, re.I):
            invalid.append(name)
    return invalid


def _render_model_result(answer: str) -> str:
    """Render any JSON-shaped LLM result as user-facing Markdown."""
    text = answer.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL | re.I)
    candidate = fenced.group(1) if fenced else text
    try:
        payload = json.loads(candidate)
    except (json.JSONDecodeError, TypeError):
        return text
    if not isinstance(payload, (dict, list)):
        return text

    def title(value: object) -> str:
        return str(value).replace("_", " ").strip()

    def scalar(value: object) -> str:
        if value is None:
            return "-"
        if isinstance(value, bool):
            return "是" if value else "否"
        return str(value).replace("|", "\\|").replace("\n", "<br>")

    def render(value: object, level: int = 3) -> list[str]:
        if isinstance(value, dict):
            lines: list[str] = []
            for key, child in value.items():
                lines.extend([f"{'#' * min(level, 6)} {title(key)}", ""])
                lines.extend(render(child, level + 1))
                lines.append("")
            return lines
        if isinstance(value, list):
            if not value:
                return ["暂无内容"]
            if all(isinstance(item, dict) for item in value):
                columns = list(
                    dict.fromkeys(
                        key for item in value for key in item.keys()
                    )
                )
                lines = [
                    "| " + " | ".join(title(key) for key in columns) + " |",
                    "| " + " | ".join("---" for _ in columns) + " |",
                ]
                lines.extend(
                    "| "
                    + " | ".join(scalar(item.get(key)) for key in columns)
                    + " |"
                    for item in value
                )
                return lines
            return [f"- {scalar(item)}" for item in value]
        return [scalar(value)]

    return "\n".join(render(payload)).strip()


def _facet_status_notice(state: QueryState, question: str) -> str:
    """Describe the active catalog facets and point users to the sidebar."""
    facets = state.structured_facets or {}

    def display(value: object) -> str:
        if isinstance(value, (list, tuple, set)):
            return "、".join(str(item) for item in value if str(item).strip())
        return str(value or "").strip()

    subcategory = display(facets.get("subcategory"))
    medium = display(facets.get("measurement_medium"))
    english = not bool(re.search(r"[\u4e00-\u9fff]", question or ""))
    medium_label = {"gas": "气体", "liquid": "液体"}.get(medium.casefold(), medium)

    if state.category == "flow_sensor":
        if english:
            sub_text = f"product subcategory is **{subcategory}**" if subcategory else "product subcategory is not restricted"
            medium_text = f"measurement medium is **{medium}**" if medium else "measurement medium is not restricted"
            return f"> Current filters: {sub_text}; {medium_text}. You can change either in the left sidebar."
        sub_text = f"产品子类别为 **{subcategory}**" if subcategory else "未限定产品子类别"
        medium_text = f"测量介质为 **{medium_label}**" if medium_label else "未限定测量介质"
        return f"> 当前筛选状态：{sub_text}；{medium_text}。如需修改，可在左侧筛选器中手动选择。"

    if english:
        status = f"the selected product subcategory is **{subcategory}**" if subcategory else "no product subcategory is currently restricted"
        return f"> Current filters: {status}. You can change it in the left sidebar."
    status = f"当前选择的产品子类别为 **{subcategory}**" if subcategory else "本次搜索未限定产品子类别"
    return f"> {status}。如需修改，可在左侧筛选器中手动选择。"


def _with_facet_status(answer: str, state: QueryState, question: str) -> str:
    return f"{_facet_status_notice(state, question)}\n\n{answer.strip()}"


def _missing_requested_field_notice(
    question: str,
    state: QueryState,
    manifest: dict,
) -> str:
    """State explicitly when a requested physical quantity is unavailable."""
    maximum_pressure_requested = bool(
        re.search(r"最大(?:工作|允许|额定)?压力|max(?:imum)?\s+pressure", question, re.IGNORECASE)
    )
    if not maximum_pressure_requested:
        return ""
    registry = build_field_registry(manifest, state.category)
    pressure_available = any(
        "pressure" in str(field).casefold()
        or "pressure" in str(metadata.get("label") or "").casefold()
        or "压力" in str(metadata.get("label") or "")
        for field, metadata in registry.items()
    )
    if pressure_available:
        return ""
    if re.search(r"[\u4e00-\u9fff]", question):
        return "> 结构化产品参数未提供统一的“最大压力”字段；如场景资料有直接证据，将在回答中按具体型号说明。"
    return "> The structured product parameters do not provide a common maximum-pressure field; any direct evidence in the application documents is reported for the specific models it supports."


def answer_v2(
    question: str,
    state: QueryState,
    products: list[dict],
    knowledge_hits: list[dict],
    settings: Settings,
    manifest: dict,
    adjustments: list[dict] | None = None,
    tightening: list[dict] | None = None,
    diagnostics: dict | None = None,
) -> str:
    def finalize(text: str) -> str:
        notice = _missing_requested_field_notice(question, state, manifest)
        body = f"{notice}\n\n{text.strip()}" if notice else text
        return _with_facet_status(body, state, question)

    advantage_question = _product_advantage_requested(question)
    from planner_constraint_guard import customization_intent, unresolved_preferences
    context = '；'.join(dict.fromkeys(part for part in (state.scenario, question) if part))
    application = application_requirement(question) or (state.scenario and application_requirement(state.scenario))
    preferences = unresolved_preferences(context)
    custom = customization_intent(context)
    single = bool(re.search(r'(?:推荐|选|选择).{0,6}(?:一个|一款|单个)(?:型号|产品|传感器)?', question))
    selection = _temperature_selection(question, state)
    missing = _selection_missing_requirements(state) if selection else []
    if products and not custom and ((selection and missing) or preferences):
        display_fields = _preliminary_display_fields(context, state, products)
        if display_fields:
            return finalize(_preliminary_candidate_answer(
                context.strip('；'), state, products, manifest, display_fields, preferences))
    if selection and missing and products and (state.filters or state.filter_groups) and not custom and not application:
        table = _candidate_table(products, state, manifest, parameter_contract=True)
        return finalize(table + "\n\n请补充" + "、".join(missing) + "，以便从候选中进一步选择。")
    if selection and missing and not single and not preferences and not custom:
        known = '已提供的参数要求会继续保留。' if state.filters or state.filter_groups else ''
        return finalize(f'当前明确条件下共有 {len(_unique_variant_products(products))} 个普通参数候选；当前展示 0 款。'
                        + known + '现有条件不足以进行具体选型，请补充' + '、'.join(missing)
                        + '。将保留已提供的要求，不会任取目录前几款作为推荐。')
    if single and products and (state.filters or state.filter_groups) and not custom and not application:
        return finalize(_candidate_table(products, state, manifest, parameter_contract=True)
                        + "\n\n" + application_followup(state.category))
    if preferences or custom or single:
        lines = [f'按已明确的结构化条件得到 {len(products)} 款候选；这不代表全部应用需求均已满足。']
        if state.filters or state.filter_groups:
            registry = build_field_registry(manifest, state.category)
            lines.append('已执行参数筛选：' + '；'.join(
                _condition_text(op.field, op.operator, op.value, op.unit, registry)
                for op in state.filters))
        lines.extend(dict.fromkeys(preferences))
        if custom:
            lines.append('定制需求尚未核验：' + ('您明确只要定制版本，不能将普通目录候选认定为符合定制要求。' if custom == 'CUSTOMIZATION_REQUIRED' else '这是是否需要定制的询问，不是只选定制产品的条件；现有证据不足以断言必须定制或无需定制。'))
            lines.append('这些要求需要逐项核对产品规格及工况。')
            if re.search(r'两线制|PTFE|环氧', context, re.I):
                lines.append('线制、PTFE 材料、完全绝缘及灌封兼容性尚需逐项核验；2P 焊盘触点不能替代两线制证据，相近目录措辞也不等于完整结构适配。')
        if not products:
            lines.append('当前合法参数条件组合下未找到候选；未核验的场景要求不能据此判定可行或不可行。可以调整明确参数后继续查询。')
        elif single and not preferences and not custom and len(products) == 1:
            item = products[0]
            lines.append(f"当前明确参数下的唯一候选：{item.get('product_name') or item.get('model_name')}；订货号：{item.get('order_code') or '资料未提供'}。应用适配仍需核验。当前展示 1 款。")
        elif single:
            lines.append('现有资料无法唯一推荐，当前展示 0 款，完整候选集仍保留。请补充工作温区、精度等级、安装/封装及引线要求，以便缩小到一个型号；不会任取第一款。')
        else:
            lines.append('当前展示 0 款。请先补充上述待核验信息，再进行具体型号推荐。')
        return finalize('\n'.join(lines))
    if selection and not application:
        return finalize(_parameter_selection_answer(question, state, products, knowledge_hits, manifest))
    if not products:
        registry = build_field_registry(manifest, state.category)
        active_items = [
            _condition_text(item.field, item.operator, item.value, item.unit, registry)
            for item in state.filters
        ]
        active_items.extend(
            " 或 ".join(
                _condition_text(item.field, item.operator, item.value, item.unit, registry)
                for item in group.conditions
            )
            for group in state.filter_groups
            if group.conditions
        )
        lines = [
            "根据现有产品资料，暂时没有产品能够同时满足以下要求：",
            "",
            *[f"- {item}" for item in active_items or ["当前筛选要求"]],
        ]
        if adjustments:
            lines.extend(["", "你可以选择以下调整方案："])
            lines.extend(
                f"- {item['label']}"
                for item in adjustments[:8]
            )
        return finalize("\n".join(lines))

    sample_order_request = bool(
        re.search(r"\border\b|订购|下单|采购", question, re.IGNORECASE)
        and re.search(r"\bsamples?\b|样品|样件|\bpcs\b", question, re.IGNORECASE)
    )
    if sample_order_request:
        shown = products[: state.limit]
        english = not bool(re.search(r"[\u4e00-\u9fff]", question))
        if english:
            lines = [
                f"You want to order sample units of the following confirmed product{'s' if len(shown) != 1 else ''}:",
                "",
                "| Product Name | Order Code |",
                "| --- | --- |",
                *[f"| {item.get('product_name') or '-'} | {item.get('order_code') or '-'} |" for item in shown],
                "",
                "The available product documentation does not specify ordering channels, ordering procedures, minimum order quantity (MOQ), sample policies, prices, lead time, payment terms, or authorized distributors. It therefore cannot confirm that the requested sample quantity can be ordered directly.",
                "",
                "Contact iST's official sales team or an authorized distributor, quote the order code above, state the requested sample quantity, and ask them to confirm availability and commercial terms.",
            ]
        else:
            lines = [
                f"您希望订购以下已确认产品的样品：",
                "",
                "| 产品名 | 订货号 |",
                "| --- | --- |",
                *[f"| {item.get('product_name') or '-'} | {item.get('order_code') or '-'} |" for item in shown],
                "",
                "现有产品资料未提供下单渠道、采购流程、最小起订量（MOQ）、样品政策、价格、交期、付款条款或授权分销商信息，因此无法确认所需样品数量能否直接订购。",
                "",
                "请联系 iST 官方销售团队或授权分销商，提供上述订货号和样品数量，并确认库存及商务条款。",
            ]
        return finalize("\n".join(lines))

    contact_request = bool(
        re.search(r"contact|联系人|联系方式|销售电话|销售邮箱", question, re.IGNORECASE)
        and re.search(r"China|中国", question, re.IGNORECASE)
    )
    if contact_request:
        if re.search(r"[\u4e00-\u9fff]", question):
            return finalize("产品资料未提供中国地区的销售、技术支持或售后联系方式，因此无法确认或输出相关联系人、电话、邮箱或地址。")
        return finalize(
            "The product documentation does not provide sales, technical-support, or after-sales contact information for China. "
            "Related names, phone numbers, email addresses, and physical addresses cannot be confirmed or output from the available documentation."
        )

    if (
        state.category == "temperature_sensor"
        and re.search(r"环氧|epoxy", question, re.IGNORECASE)
        and re.search(r"灌封|potting|encapsulat", question, re.IGNORECASE)
        and state.scenario
    ):
        lines = [
            f"根据当前明确的产品参数条件，共有 {len(products)} 款温度传感器候选；以下展示前 {min(len(products), state.limit)} 款。",
            "产品资料未将环氧树脂灌封兼容性明确绑定到这些具体型号，不能确认它们适用于电机绕组灌封。",
            "选定具体环氧材料、固化温度和工况后，还需验证绝缘与长期可靠性。",
            "",
            "| 产品名 | 订货号 | 工作温度范围 |",
            "| --- | --- | --- |",
        ]
        for item in products[: state.limit]:
            lines.append(
                f"| {item.get('product_name') or '-'} | {item.get('order_code') or '-'} | "
                f"{render_field_value(item, 'operating_temperature_range')} |"
            )
        return finalize("\n".join(lines))

    dimension_fields = {"length", "width", "height"}
    if (
        dimension_fields <= {item.field for item in state.filters}
        and re.search(
            r"\d+(?:\.\d+)?\s*[×xX*]\s*\d+(?:\.\d+)?\s*[×xX*]\s*"
            r"\d+(?:\.\d+)?\s*(?:mm|毫米)", question, re.IGNORECASE,
        )
    ):
        lines = [
            f"根据尺寸及其他明确筛选条件，共有 {len(products)} 款产品符合要求；以下展示前 {min(len(products), state.limit)} 款。",
            "",
            "| 产品名 | 订货号 | 长度 | 宽度 | 高度 | 工作温度范围 |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for item in products[: state.limit]:
            values = [render_field_value(item, field) for field in (
                "length", "width", "height", "operating_temperature_range"
            )]
            lines.append(
                f"| {item.get('product_name') or '-'} | {item.get('order_code') or '-'} | "
                + " | ".join(values) + " |"
            )
        return finalize("\n".join(lines))

    if not state.scenario and not advantage_question and not application:
        return finalize(_candidate_table(products, state, manifest, tightening))

    integrity_contract = (build_contract(question, state, products, knowledge_hits)
                          if requires_integrity(question, state) else None)
    comparison_fields = list(
        dict.fromkeys([item.field for item in state.sort] + list(state.select_fields))
    )
    candidates = products
    if state.sort and integrity_contract is None:
        fully_described = [
            item
            for item in candidates
            if all(render_field_value(item, field) != "资料未提供" for field in comparison_fields)
        ]
        # Optional comparison columns must not erase products already proven
        # to satisfy the user's explicit filters.
        if fully_described or not (state.filters or state.filter_groups):
            candidates = fully_described
    candidates = candidates[: state.limit]
    registry = build_field_registry(manifest, state.category)
    candidate_text = "\n".join(
        f"- 候选ID={item.get('variant_id') or item.get('model_id') or 'UNKNOWN'}；"
        f"Variant ID={item.get('variant_id') or 'UNKNOWN'}；Model ID={item.get('model_id') or 'UNKNOWN'}；"
        f"产品名={item.get('product_name')}；订货号={item.get('order_code') or '-'}；"
        f"基础型号={item.get('model_name') or '-'}；"
        f"筛选依据={render_filter_evidence(item, state)}；"
        + "；".join(
            f"{registry.get(field, {}).get('label') or field}={render_field_value(item, field)}"
            for field in comparison_fields
        )
        for item in candidates
    )
    product_profile = (
        _product_profile_text(products, manifest)
        if advantage_question
        else "本轮不是产品优势或特点说明问题。"
    )
    evidence_blocks = []
    current_candidate_ids = {
        str(item.get("variant_id") or item.get("model_id") or "").strip()
        for item in candidates
        if str(item.get("variant_id") or item.get("model_id") or "").strip()
    }
    evidence_index = 0
    for item in knowledge_hits:
        bindings = [
            entry for entry in (item.get("applicable_candidates") or [])
            if str(entry.get("candidate_id") or "") in current_candidate_ids
        ]
        category_general = item.get("binding_basis") == "category_general_only"
        structural_explanatory = (
            item.get("binding_basis") == "structural_group_explanatory_only"
        )
        if not category_general and not structural_explanatory and not bindings:
            continue
        evidence_index += 1
        if category_general:
            applicability = "仅类别通用；不得作为任何具体候选的专属特性"
        elif structural_explanatory:
            applicability = "仅用于结构、原理或应用解释；不得据此认定任何具体候选具备该特性"
        else:
            applicability = "；".join(
                f"候选ID={entry.get('candidate_id')}，Model ID={entry.get('model_id')}，"
                f"Variant ID={entry.get('variant_id')}，产品名={entry.get('product_name') or '-'}"
                for entry in bindings
            ) or "无获准候选"
        evidence_blocks.append(
            f"[资料{evidence_index}] scope={item.get('scope') or '-'}；绑定依据={item.get('binding_basis') or '-'}；"
            f"获准适用范围={applicability}\n"
            f"来源={item.get('source', '')}；页码={item.get('page', '-')}\n{item.get('text', '')}"
        )
    evidence = "\n\n".join(evidence_blocks) or "本轮没有检索到场景资料。"
    pcb_evidence_rule = (
        "用户要求安装在 PCB 上。不得仅凭 IC、薄膜或传感器类别推断某款产品可在 PCB 上安装；"
        "必须有该候选型号或其明确绑定的基础型号的封装、安装或焊接资料支持。"
        "否则明确说 PCB 安装尚未确认。"
        if re.search(r"PCB|印刷电路板|电路板", question, re.IGNORECASE)
        else ""
    )
    candidate_count_note = (
        f"结构化筛选共找到 {len(_unique_variant_products(products))} 款产品；下面仅展示前 {len(candidates)} 款。"
        "回答时区分总数与展示数。只有明确的筛选条件对全部候选成立；"
        "其余材料、技术、尺寸、导线和场景事实仅能用于实际列出的对应产品，"
        "不得由前几款推断全部候选都有这些属性。\n"
    )
    reference_note = ""
    if state.search_mode == "similarity" and state.reference_product:
        reference_note = (
            "本轮是相似产品搜索，参照产品不在候选列表中。"
            f"参照产品：{state.reference_product.get('product_name') or '-'}；"
            f"订货号：{state.reference_product.get('order_code') or '-'}；"
            f"基础型号：{state.reference_product.get('model_name') or '-'}。\n"
            "候选已按产品子类别、测量介质、基础型号和直接技术参数的接近程度排序；"
            "同一基础型号只是加分项，不是硬性限制。\n"
        )
    response, completion_errors = answer_completion(settings, integrity_contract,
        model=settings.chat_model,
        temperature=0,
        messages=[
            {
                "role": "system",
                "content": (
                    "你是产品选型助手。只能从候选产品中选择并原样输出产品名和订货号。"
                    "候选中的产品参数是直接产品事实。产品入选、产品参数和场景适用性必须有"
                    "直接证据；没有直接证据时只能说产品资料暂未提供、无法确认，不得把该产品"
                    "列为满足相应要求。不得根据名称相似、型号前后缀、编码规律、候选相邻、同一"
                    "文本出现、同类别、所谓同代平台、衍生系列或行业惯例推断产品关系或性能继承。"
                    "只有候选中明确给出的基础型号关系才允许把明确绑定基础型号的资料用于其变体。"
                    "候选白名单只证明产品存在，不证明其性能或场景适用性。不得使用“【推断】”、"
                    "“可能”、“通常”、“命名逻辑”或“系列延伸”作为产品入选依据。"
                    "如果场景资料没有直接绑定候选产品，只能把产品称为“产品参数符合的候选”，"
                    "必须明确说明尚不能确认场景适用性，不得称为场景推荐或同时满足场景要求。"
                    "用户要求的数量高于直接证据支持的数量时，如实返回较少数量并说明资料只能确认"
                    "这些产品，不得凑数。不得发明参数、产品或订货号。"
                    "每条场景资料都带有获准适用范围。产品级结论只能用于该资料列出的候选ID；"
                    "不得把资料扩展到未列出的兄弟 Variant、同类别产品或其他 Model。标记为“仅类别通用”"
                    "的资料只能解释一般原理，不能证明任一具体产品具有该特性。"
                    "当用户询问优势、优点、特点或卖点时，只有资料明确使用优势性表述的内容，"
                    "才能称为“优势”；仅由产品参数直接确认的内容必须称为“产品特点”或“可选规格”。"
                    "没有直接比较对象、测试条件和比较数据时，不得使用领先、优于、更高、更快、"
                    "更稳定等比较结论。可以先回答可确认的特点，再明确说明哪些优势缺少比较依据。"
                    f"{pcb_evidence_rule}"
                    "必须逐项回应用户明确提出的定量和定性要求；若使用量程上限、下限或跨度作为"
                    "定性要求的代理指标，必须说明该指标如何对应要求，不能略过该要求。"
                    "如果用户只询问一般应用场景、安装方式、维护或原理，并未要求选型、推荐、列举"
                    "产品或确认某个具体产品，则只回答资料支持的通用信息，不输出产品名、订货号或"
                    "候选产品表。"
                    "面向用户展示参数时，将含义明确且可自然翻译的英文参数名译成简洁中文；型号、"
                    "订货号、单位、标准等级、协议名和容易产生歧义的专有名称保留原文。不要输出"
                    "snake_case 内部字段键；必要时可使用“中文（原英文）”避免歧义。"
                    "最终直接输出简洁的中文 Markdown：候选产品使用表格，应用场景和"
                    "说明使用短段落或列表；使用“产品资料、筛选要求”等用户语言，不要输出 JSON、"
                    "代码块、白名单、硬条件或内部字段名。"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"用户本轮问题：{question}\n"
                    f"本轮分析要求：{state.scenario or ('说明该型号的优势和特点' if advantage_question else '-')}\n\n"
                    f"{reference_note}{candidate_count_note}符合产品参数筛选的候选及其实际参数：\n{candidate_text}\n\n"
                    f"该型号的直接产品事实：\n{product_profile}\n\n"
                    f"本轮 Top-K 文本切片：\n{evidence}"
                ),
            },
            *([{"role": "system", "content": model_instruction(integrity_contract)}]
              if integrity_contract is not None else []),
        ],
        **({"response_format": {"type": "json_object"}} if integrity_contract is not None else {}),
    )
    if integrity_contract is not None:
        raw = response.choices[0].message.content or "" if response is not None else ""
        errors = completion_errors or validate_model_output(raw, integrity_contract)
        if diagnostics is not None:
            diagnostics.update(answer_validation_errors=errors, answer_evidence=integrity_contract)
        return finalize(render_answer(question, state, products, manifest, integrity_contract, errors))
    answer = _render_model_result(response.choices[0].message.content or "")
    if diagnostics is not None:
        diagnostics["raw_answer_model_text"] = answer
    if re.search(r"安装|维护|注意事项|installation|maintenance", question, re.I):
        paragraphs = re.split(r"\n\s*\n", answer)
        answer = "\n\n".join(part for part in paragraphs if not re.search(
            r"仅有上述|只有上述|无其他(?:经资料|安装)|全部.{0,8}(?:候选|产品)均|候选\s*ID", part, re.I))
        if answer:
            answer = "以下建议来自本次查到的资料。\n\n" + answer
    if _invalid_candidate_names(answer, candidates, manifest):
        return finalize(
            "场景资料未能为当前候选提供充分的产品级直接证据，以下仅展示产品参数候选，"
            "不代表已经确认适用于该场景。\n\n"
            + _candidate_table(products, state, manifest, tightening)
        )
    return finalize(answer)
