"""One-turn orchestration for the parallel Query Schema V2 experiment."""

from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import replace

from catalog_scope import (SCOPE_RESOLVED, SCOPE_TAXONOMY_VERSION, ScopeState, ScopeValidationError, apply_scope_to_query_state,
                           build_scope_state, scope_state_from_dict, validate_scope_state)
from conditional_filter import rating_field, rating_requirement

import numpy as np

from answer_v2 import answer_v2
from kb import Settings
from product_catalog import resolve_product_identity, resolve_similar_product_identity
from product_filter_v2 import (
    adjustment_options,
    FilterQueryResult,
    InvalidFilterQuery,
    execute_filter_query,
    filter_products,
    matching_manifest_hits,
    rank_similar_products,
    sort_products,
    tightening_options,
)
from query_schema_v2 import (
    FilterOperation,
    RTD_DESIGNATION_RE,
    RTD_MATERIAL_SYMBOLS,
    FilterGroup,
    QueryPlan,
    QueryState,
    apply_plan,
    presentation_field_registry,
    plan_query,
)
from retrieval_router import retrieve_balanced_context
from question_classifier import classify_sensor_category


def _identity_removal_requested(question: str) -> bool:
    return bool(re.search(r"取消|删除|移除|去掉|清除", question, re.I))


def _product_advantage_requested(question: str) -> bool:
    """Detect requests for a named product's strengths or distinguishing features."""
    return bool(re.search(r"优势|优点|卖点|亮点|特点|特色|强项", question, re.I))


def _product_application_requested(question: str) -> bool:
    """Detect evidence questions about where a named product can be used."""
    return bool(
        re.search(
            r"使用场景|适用场景|应用场景|应用领域|适用于什么|用于什么|能用在哪|用在哪里",
            question,
            re.I,
        )
    )


def _product_variants_requested(question: str) -> bool:
    """Detect requests for siblings belonging to the same catalog model."""
    return bool(re.search(r"变体|变型|衍生型号|版本|同系列", question, re.I))


def _similarity_search_requested(question: str) -> bool:
    """Detect when a named identity is a reference, not a hard constraint."""
    return bool(re.search(
        r"相似|类似|近似|替代|替代品|同类|可替换|"
        r"similar|alternative|replacement|equivalent",
        question,
        re.IGNORECASE,
    ))


def _without_identity_constraints(state: QueryState) -> QueryState:
    """Release a prior exact lookup before searching around its reference."""
    result = deepcopy(state)
    identity_fields = {"product_name", "model_name", "order_code"}
    result.filters = [item for item in result.filters if item.field not in identity_fields]
    for group in result.filter_groups:
        group.conditions = [
            item for item in group.conditions if item.field not in identity_fields
        ]
    result.filter_groups = [group for group in result.filter_groups if group.conditions]
    return result


def _resolved_reference_product(identity, manifest: dict) -> dict | None:
    if identity.status != "exact":
        return None
    lookup = QueryState(
        category=identity.category,
        filters=[FilterOperation(str(identity.entity_type), "=", identity.value)],
        limit=1,
    )
    products = filter_products(manifest, lookup)
    return dict(products[0]) if products else None


def _narrowing_followup_keeps_category(question: str, state: QueryState) -> bool:
    """Keep the active family when the user explicitly refines the current result."""
    if not state.category:
        return False
    text = question or ""
    if re.search(
        r"流量传感器|flow\s+sensor|电导率传感器|conductivity\s+sensor|"
        r"温度传感器|temperature\s+sensor",
        text,
        re.IGNORECASE,
    ):
        return False
    return bool(re.search(
        r"进一步|继续|缩小|筛选|只要|只看|仅要|"
        r"\bfurther\b|\bnarrow\b|\bfilter\b|\bonly\b|\bnow\b",
        text,
        re.IGNORECASE,
    ))


def _single_candidate_model(products: list[dict]) -> str | None:
    models = {
        str(item.get("model_name") or "").strip()
        for item in products
        if str(item.get("model_name") or "").strip()
    }
    return next(iter(models)) if len(models) == 1 else None


def _state_for_answer(state: QueryState, plan: QueryPlan) -> QueryState:
    """Apply a one-turn scenario to answering without persisting it."""
    if plan.scenario_action != "transient" or not plan.scenario:
        return state
    answer_state = deepcopy(state)
    answer_state.scenario = plan.scenario
    return answer_state


def _relative_product_selection_requested(question: str) -> bool:
    text = str(question or "")
    return bool(
        re.search(
            r"(?:选择|选中|就选|就要|我要|pick|select|choose).{0,14}"
            r"(?:排在)?(?:第一|首个|第一个|第一款|first)",
            text,
            re.IGNORECASE,
        )
    )


def _lock_relative_product_selection(
    question: str,
    state: QueryState,
    manifest: dict,
    plan: QueryPlan,
) -> QueryPlan:
    """Turn “select the first result” into a stable order-code identity."""
    if not _relative_product_selection_requested(question):
        return plan
    current_products = sort_products(filter_products(manifest, state), state)
    selected = next(
        (
            product for product in current_products
            if str(product.get("order_code") or "").strip()
            and str(product.get("order_code") or "").strip().casefold()
            not in {"on_request", "on request", "n/a", "-"}
        ),
        None,
    )
    if selected is None:
        return plan
    order_code = str(selected["order_code"]).strip()
    plan.operations = [FilterOperation(
        field="order_code",
        operator="=",
        value=order_code,
        action="replace",
        source_text=question,
    )]
    plan.filter_groups = []
    plan.limit = 10
    plan.raw["relative_selection"] = {
        "position": "first_with_order_code",
        "product_name": selected.get("product_name"),
        "order_code": order_code,
    }
    return plan


def run_v2_state(
    question: str,
    state: QueryState,
    manifest: dict,
    vectors: np.ndarray,
    settings: Settings,
) -> tuple[str, list[dict], dict]:
    """Validate state and execute from the same scoped catalog snapshot."""
    rejected = [w for w in state.compatibility_warnings if w.startswith("FILTER_UPDATE_REJECTED:")]
    if rejected:
        return ("这次修改未执行，已保留原筛选条件。", [], dict(status="INVALID_FILTER_UPDATE", diagnostics=rejected))
    ordinary_state = deepcopy(state)
    ordinary_state.temperature_accuracy_request = None
    execution = execute_filter_query(manifest, ordinary_state)
    return _answer_filter_query(question, state, manifest, vectors, settings, execution)


def _answer_filter_query(
    question: str, state: QueryState, manifest: dict, vectors: np.ndarray,
    settings: Settings, execution: FilterQueryResult,
) -> tuple[str, list[dict], dict]:
    metadata = {"status": execution.status, "unresolved_filters": execution.rejected,
                "unverified_product_ids": execution.unverified_product_ids}
    if execution.status not in {"OK", "PARTIAL_FILTER_UPDATE"}:
        if execution.rejected:
            note = "所有请求的筛选条件均未执行，请确认字段、值及单位。"
        else:
            note = "筛选目录或范围校验不可用，本次筛选未执行。"
        return note, [], metadata
    accepted_state = execution.state
    metadata.update(applied_filters=[operation.to_dict() for operation in accepted_state.filters],
                    applied_filter_groups=[group.to_dict() for group in accepted_state.filter_groups])
    accepted_state.temperature_accuracy_request = state.temperature_accuracy_request
    state = accepted_state
    products = sort_products(execution.products, state)
    unapplied_note = ""
    if execution.rejected:
        unapplied_note = "以下条件未执行，候选仅满足已执行条件。"
        state.compatibility_warnings.append(unapplied_note)
    if execution.unverified_product_ids:
        evidence_note = f"{len(execution.unverified_product_ids)} 个产品的规格证据不足，未计入已证实的候选。"
        state.compatibility_warnings.append(evidence_note)
        unapplied_note = " ".join(note for note in (unapplied_note, evidence_note) if note)
    if state.category == 'temperature_sensor' and state.temperature_accuracy_request:
        from temperature_accuracy_query import accuracy_results, render_accuracy_answer
        try:
            selected, metadata = accuracy_results(products, state.temperature_accuracy_request)
        except (OSError, ValueError, KeyError):
            selected, metadata = [], dict(status='LOOKUP_UNAVAILABLE', ordinary_candidate_count=len(products), qualified_candidate_count=0)
        metadata.update(adjustment_options=[], tightening_options=[], unresolved_filters=execution.rejected,
                        applied_filters=[operation.to_dict() for operation in state.filters],
                        applied_filter_groups=[group.to_dict() for group in state.filter_groups])
        text = render_accuracy_answer(selected, state.temperature_accuracy_request, metadata, state.limit)
        context = state.scenario
        if re.search(r'PCB|印刷电路板|电路板', question, re.I) and not re.search(r'PCB|印刷电路板|电路板', context or '', re.I):
            context = (context + '；' if context else '') + question
        if context:
            if re.search(r'PCB|印刷电路板|电路板', context, re.I):
                text += '\nPCB 安装适配尚未核验；温区/精度查表结果不代表已确认 PCB 安装能力。'
            elif context:
                text += '\n其他应用或安装条件仍需按具体产品资料核验。' 
        return ((unapplied_note + "\n\n" if unapplied_note else "") + text,
                matching_manifest_hits(manifest, selected, state.limit), metadata)
    if state.search_mode == "similarity" and state.reference_product:
        products = rank_similar_products(products, state.reference_product)
    rating_operations = state.filters + [op for group in state.filter_groups for op in group.conditions]
    if (not products and execution.unverified_product_ids
            and any(rating_field(state.category, op.field) for op in rating_operations)):
        return unapplied_note + "\n现有资料无法确认有产品满足全部条件。", [], metadata
    adjustments = adjustment_options(manifest, state) if not products else []
    tightening = tightening_options(products, state) if len(products) > 20 else []
    product_hits = matching_manifest_hits(manifest, products, state.limit)
    _, knowledge_hits = retrieve_balanced_context(
        question,
        state.category,
        manifest,
        vectors,
        settings,
        model=_single_candidate_model(products),
        candidates=products[: state.limit],
        limit_per_source=settings.top_k,
    )
    result = answer_v2(
        question,
        state,
        products,
        knowledge_hits,
        settings,
        manifest,
        adjustments=adjustments,
        tightening=tightening,
        diagnostics=metadata,
    )
    metadata.update(adjustment_options=adjustments, tightening_options=tightening)
    metadata["candidate_ids"] = [p["variant_id"] for p in products]
    metadata["knowledge_bindings"] = [{k: h.get(k) for k in ("chunk_id", "source", "page", "binding_basis", "applicable_candidate_ids")} for h in knowledge_hits]
    from product_filter_v2 import render_filter_evidence
    if products and any(rating_field(state.category, op.field) for op in rating_operations):
        scoped_evidence = list(dict.fromkeys(
            render_filter_evidence(product, state) for product in products[:state.limit]
        ))
        result += "\n\n额定规格证据（限下列资料工况）：\n" + "\n".join(f"- {item}" for item in scoped_evidence)
    from suggested_filters import suggestion_text
    reference = suggestion_text(state)
    metadata["ai_suggested_filters"] = [op.to_dict() for op in state.filters if op.field in state.ai_suggested_fields]
    notices = [notice for notice in (reference, unapplied_note) if notice]
    if notices:
        result = "\n\n".join([*notices, result])
    return result, product_hits + knowledge_hits, metadata


def _bind_rating_requirements(question, state, plan):
    """Bind known rating context to each relevant predicate, using the user utterance."""
    family = plan.category
    explicit = rating_requirement(family, question)
    active = [(op, group) for group in plan.filter_groups for op in group.conditions
              if group.action not in {"remove", "clear"}]
    active += [(op, None) for op in plan.operations if op.action not in {"remove", "clear"}]
    relevant = [op for op, _ in active if rating_field(family, op.field)]
    previous = [op for op in state.filters if rating_field(family, op.field)]
    previous += [op for group in state.filter_groups for op in group.conditions
                 if rating_field(family, op.field)]
    if not relevant:
        mentions_rating = re.search(r"标称.{0,8}电压|额定.{0,8}电压|加热器电压|nominal voltage|"
                                    r"heater voltage|漂移|drift", question, re.I)
        removing = any(op.action in {"remove", "clear"} and rating_field(family, op.field)
                       for op in plan.operations)
        return not (explicit and (mentions_rating or (previous and not active)) and not removing)

    clauses = re.split(r"[；;。]|并且|同时|\band\b", question, flags=re.I)
    has_heater = any(op.field == "maximum_heater_voltage" for op in relevant)
    has_nominal = any(op.field in {"nominal_voltage_range", "voltage_range_nominal"} for op in relevant)

    def bound(op):
        if not rating_field(family, op.field) or op.action in {"remove", "clear"}:
            return op
        if explicit:
            evidence = question
            if has_heater and has_nominal:
                name = (r"最大加热器电压|maximum heater voltage" if op.field == "maximum_heater_voltage"
                        else r"标称.{0,8}电压|额定.{0,8}电压|nominal voltage")
                found = [clause for clause in clauses if re.search(name, clause, re.I)]
                evidence = found[0] if len(found) == 1 and rating_requirement(family, found[0]) else "工况无法绑定"
            return replace(op, source_text=evidence)
        inherited = {old.source_text for old in previous if old.field == op.field
                     and rating_requirement(family, old.source_text)}
        if len(inherited) == 1:
            return replace(op, source_text=inherited.pop())
        if len(inherited) > 1:
            return replace(op, source_text="环境工况未明确")
        return op

    plan.operations = [bound(op) for op in plan.operations]
    for group in plan.filter_groups:
        if group.action not in {"remove", "clear"}:
            group.conditions = [bound(op) for op in group.conditions]
    return True


def _covered_designation_rejections(question, plan, rejections, metadata):
    """Omit only redundant RTD wording from the public disclosure."""
    designations = plan.raw.get("standard_designations", [])
    if len(designations) != 1 or plan.raw.get("explicit_resistance_reference"):
        return set()
    designation = designations[0]
    match = RTD_DESIGNATION_RE.fullmatch(designation)
    if not match or match.group("symbol").casefold() != "pt":
        return set()
    # A disjunction, exclusion or independently requested construction cannot
    # be inferred from the material and resistance pair.
    if re.search(
        r"或(?!以上|以下)|或者|不(?:要|用|是|接受|考虑|含|包括|能)|无需|排除|非|"
        r"薄膜|厚膜|绕线|线制|[两二三四]线|工艺|陶瓷|封装|低温型|技术(?:字段|值)|"
        r"\d\s*(?:Ω|欧姆|ohms?\b)|"
        r"\b(?:or|not|no|without|except|exclude|GOST|technology)\b|"
        r"thin[ -]?film|thick[ -]?film|wire[ -]?wound|[234][ -]?wire|ceramic|housing",
        question, re.I,
    ):
        return set()
    source_pattern = re.compile(re.escape(designation) + r"(?:\s*热电阻)?", re.I)
    applied = metadata.get("applied_filters", [])
    material = RTD_MATERIAL_SYMBOLS[match.group("symbol").casefold()]
    required = {"sensor_material": (material, None),
                "nominal_resistance": (float(match.group("resistance")), "Ω")}
    for field, (value, unit) in required.items():
        operations = [op for op in applied if op["field"] == field]
        if len(operations) != 1:
            return set()
        op = operations[0]
        if not (op["operator"] == "=" and op["value"] == value and op["unit"] == unit
                and op["source_text"] == designation and op["action"] == "replace"):
            return set()

    primary = "UNSUPPORTED_RTD_TECHNOLOGY_LITERAL"
    units = {}
    for index, issue in enumerate(rejections):
        group = issue.get("group_id")
        op = issue.get("operation") or {}
        # Ungrouped dependent rejection echoes the same predicate.
        key = ("group", group) if group is not None else ("operation", op.get("field"), op.get("source_text"))
        units.setdefault(key, []).append((index, issue))

    def redundant(issue):
        op = issue.get("operation") or {}
        reason = issue["reason"]
        source = op.get("source_text") or ""
        if not (source_pattern.fullmatch(source) and source.casefold() in question.casefold()
                and op.get("action") in {"add", "replace"}):
            return False
        if reason in {primary, "DEPENDENT_UNIT_REJECTED"} and op.get("field") == "sensor_technology":
            return op.get("operator") in {"=", "in"} and op.get("unit") is None
        return (reason == "DEPENDENT_UNIT_REJECTED" and issue.get("group_id") is not None
                and op.get("field") == "sensing_material_variant" and op.get("operator") == "="
                and op.get("value") == material and op.get("unit") is None)

    return {
        index
        for unit in units.values()
        if any(issue["reason"] == primary for _, issue in unit)
        and all(redundant(issue) for _, issue in unit)
        for index, _ in unit
    }


def _planner_disclosure(plan, diagnostics, scenario=None):
    lines = []
    for issue in diagnostics:
        op = issue.get("operation") or {}
        label = issue.get("source_text") or op.get("source_text") or "筛选条件"
        reason = issue["reason"]
        if reason == "RESOLUTION_OBJECT_OR_UNIT_UNCONFIRMED":
            lines.append("请确认分辨率指相对湿度（% RH）还是温度（°C），以及单位。")
        elif re.search(r"响应|response", label, re.I):
            lines.append("请说明希望多快得到读数，以及传感器与被测介质的接触方式。")
        elif re.search(r"稳定|漂移|drift", label, re.I):
            lines.append("请提供允许漂移、考核时长和温度条件。")
        elif re.search(r"精度|accuracy", label, re.I):
            lines.append("请提供允许误差和对应量程或测量条件。")
        elif re.search(r"废水|冷却液", label):
            lines.append("请提供介质成分、温度及测量范围，以便核对产品适用性。")
        elif label and label != "筛选条件":
            lines.append(f"「{label}」尚未用于筛选，请确认具体要求。")
        else:
            lines.append("请补充用途和需要核对的规格。")
    if any("单位" in text for text in plan.ambiguities) and not any("单位" in text for text in lines):
        lines.append("请确认所用计量单位。")
    if plan.raw.get("dimension_object_unresolved"):
        lines.append("所给尺寸是封装本体的限制，还是包括引线或安装附件的整体尺寸？")
    if scenario and not plan.raw.get("answer_intent"):
        lines.append("应用适用性仍以具体产品资料为准。")
    return "\n".join(dict.fromkeys(lines))


def run_v2_turn(
    question: str,
    state: QueryState,
    manifest: dict,
    vectors: np.ndarray,
    settings: Settings,
    *,
    validated_scope: ScopeState | None = None,
    confirm_scope: bool = False,
    scope_family: str | None = None,
) -> tuple[str, QueryState, QueryPlan, list[dict]]:
    scope = validated_scope if validated_scope is not None else state.scope_state
    if confirm_scope and validated_scope is None:
        category = scope_family
        if category is None:
            identity = resolve_product_identity(question, manifest)
            category = identity.category if identity.status == "exact" else classify_sensor_category(
                question, manifest, settings, current_category=state.category
            ).sensor_type
        pending = build_scope_state(question, category)
        plan = QueryPlan(category=state.category, raw={"status": "SCOPE_CLARIFICATION_REQUIRED"})
        if pending.error:
            return "请说明要确认目录范围的传感器类别。", state, plan, []
        plan.raw["pending_scope_request"] = pending.to_dict()
        return "请确认目录范围，然后继续筛选。", state, plan, []
    migration_diagnostics = []
    if scope is not None:
        try:
            if validated_scope is None and isinstance(scope, dict):
                scope = scope_state_from_dict(scope)
            if (not isinstance(scope, ScopeState) or scope.status != SCOPE_RESOLVED or not scope.request_id or scope.error
                    or scope.taxonomy_version != SCOPE_TAXONOMY_VERSION
                    or (validated_scope is not None and scope.original_query != question)):
                raise ScopeValidationError("INVALID_OR_STALE_SCOPE")
            validate_scope_state(scope)
            if validated_scope is None and state.category and state.category != scope.family.values[0]:
                raise ScopeValidationError("INVALID_EXISTING_SCOPE")
            scoped = apply_scope_to_query_state(deepcopy(state), deepcopy(scope))
            if validated_scope is not None and (scoped.filters or scoped.filter_groups):
                migrated = execute_filter_query(manifest, scoped)
                if migrated.status == "FILTER_EXECUTION_UNAVAILABLE":
                    raise ScopeValidationError("SCOPE_CATALOG_UNAVAILABLE")
                scoped.filters = migrated.state.filters
                scoped.filter_groups = migrated.state.filter_groups
                migration_diagnostics = migrated.rejected
            state = scoped
        except (ValueError, TypeError, KeyError, AttributeError):
            plan = QueryPlan(category=state.category, raw={"status": "SCOPE_CLARIFICATION_REQUIRED"})
            return "已确认的目录范围无效或已过期，请重新确认。", state, plan, []
    identity = resolve_product_identity(question, manifest)
    removing_identity = _identity_removal_requested(question)
    similarity_requested = _similarity_search_requested(question)
    if not removing_identity and identity.status == "ambiguous":
        plan = QueryPlan(category=state.category, raw={"identity": identity.__dict__})
        names = "、".join(str(item.get("value")) for item in identity.matches[:5])
        message = f"“{identity.query}”可对应多个产品或型号：{names}。请确认要查询哪一个。"
        return message, state, plan, []

    if scope is not None and identity.status == "exact" and identity.category != state.category:
        plan = QueryPlan(category=state.category, raw={"status": "SCOPE_CLARIFICATION_REQUIRED"})
        return "产品所属类别与已确认范围冲突，请先确认是否切换类别。", state, plan, []
    resolved_category = state.category if scope is not None else identity.category if identity.status == "exact" else None
    category_action = (
        "replace"
        if resolved_category and state.category and resolved_category != state.category
        else None
    )
    if scope is None and identity.status != "exact":
        category_resolution = classify_sensor_category(
            question, manifest, settings, current_category=state.category
        )
        category_action = getattr(category_resolution, "category_action", None)
        resolved_category = (
            category_resolution.sensor_type
            if not state.category or category_action == "replace"
            else state.category
        ) or state.category
    from filter_contract import FilterCatalogUnavailable
    try:
        plan = plan_query(
            question, state, settings, manifest, resolved_category=resolved_category,
        )
    except (FilterCatalogUnavailable, OSError):
        plan = QueryPlan(category=state.category, raw={"status": "FILTER_EXECUTION_UNAVAILABLE"})
        return "筛选目录不可用，本次筛选未执行。", state, plan, []
    plan.category = resolved_category
    plan.category_action = category_action
    if not _bind_rating_requirements(question, state, plan):
        plan.raw.update(status="SCOPE_CLARIFICATION_REQUIRED", unresolved_filters=[
            {"reason": "RATING_CONDITION_UNBOUND", "source_text": question, "executed": False},
        ])
        return "请确认工况要应用到哪一项规格及阈值。现有证据不足，本轮未执行该请求。", state, plan, []
    consumed_parameter_evidence = [
        str(operation.source_text or "")
        for operation in plan.operations
        if str(operation.source_text or "").strip()
    ]
    consumed_parameter_evidence.extend(
        str(condition.source_text or "")
        for group in plan.filter_groups
        for condition in group.conditions
        if str(condition.source_text or "").strip()
    )
    if identity.status != "exact" and not removing_identity:
        similar_identity = resolve_similar_product_identity(
            question,
            manifest,
            consumed_parameter_evidence,
        )
        if similar_identity.status == "similar":
            names = "、".join(similar_identity.suggestions)
            clarification_plan = QueryPlan(
                category=state.category,
                raw={
                    "identity": similar_identity.__dict__,
                    "discarded_plan": plan.to_dict(),
                },
            )
            return (
                f"产品资料中没有找到“{similar_identity.query}”。"
                f"相似的产品或型号有：{names}。请确认具体名称。",
                state,
                clarification_plan,
                [],
            )
    if identity.status == "exact":
        identity_fields = {"product_name", "model_name", "order_code"}
        plan.operations = [item for item in plan.operations if item.field not in identity_fields]
        for group in plan.filter_groups:
            group.conditions = [
                item for item in group.conditions if item.field not in identity_fields
            ]
        plan.filter_groups = [group for group in plan.filter_groups if group.conditions]
        if removing_identity:
            plan.operations.append(
                FilterOperation(
                    field=str(identity.entity_type),
                    operator="=",
                    value=identity.value,
                    action="remove",
                    source_text=str(identity.query or ""),
                )
            )
        elif similarity_requested:
            plan.raw["answer_intent"] = "similar_products"
            plan.raw["reference_product"] = _resolved_reference_product(identity, manifest)
        elif _product_variants_requested(question):
            parent_model = next(
                (
                    str(item.get("model_name") or "").strip()
                    for item in identity.matches
                    if str(item.get("model_name") or "").strip()
                ),
                "",
            )
            plan.operations.append(
                FilterOperation(
                    field="model_name" if parent_model else str(identity.entity_type),
                    operator="=",
                    value=parent_model or identity.value,
                    action="replace",
                    source_text=str(identity.query or ""),
                )
            )
            plan.raw["answer_intent"] = "product_variants"
        else:
            plan.operations.append(
                FilterOperation(
                    field=str(identity.entity_type),
                    operator="=",
                    value=identity.value,
                    action="replace",
                    source_text=str(identity.query or ""),
                )
            )
        plan.category = identity.category
        plan.category_action = category_action
        plan.raw["resolved_identity"] = identity.__dict__
        if not removing_identity and _product_advantage_requested(question):
            # This is a one-turn answer intent, not a persistent application scenario.
            plan.raw["answer_intent"] = "product_advantages"
        if not removing_identity and _product_application_requested(question):
            # Force the evidence-aware answer route even if the planner omitted
            # a scenario for an exact product or order-code question.
            plan.scenario = question
            plan.scenario_action = "transient"
            plan.raw["answer_intent"] = "product_application"
        if not removing_identity and any(word in question for word in ("参数", "规格")):
            plan.select_fields = list(
                presentation_field_registry(manifest, identity.category).keys()
            )

    if identity.status != "exact" and not removing_identity:
        try:
            plan = _lock_relative_product_selection(question, state, manifest, plan)
        except InvalidFilterQuery as exc:
            plan.raw.update(status=exc.result.status, unresolved_filters=exc.result.rejected)
            return "当前筛选状态需要确认，本次查询未执行。", state, plan, []

    if re.search(r"Johnson Controls|Ni1000", question, re.I) and any(
        op.field == "sensor_material" and str(op.value).casefold() == "nickel"
        for op in plan.operations
    ):
        plan.operations = [op for op in plan.operations
                           if not (op.field == "sensing_material_variant"
                                   and str(op.value).casefold() == "nickel"
                                   and op.source_text in question)]
    state_for_plan = _without_identity_constraints(state) if similarity_requested else state
    next_state = apply_plan(state_for_plan, plan)
    from suggested_filters import propose_reference
    suggestion_state = deepcopy(next_state)
    if not suggestion_state.category and not state.category:
        suggestion_state.category = plan.category
    suggestion_state.compatibility_warnings = [
        w for w in suggestion_state.compatibility_warnings if not w.startswith("FILTER_UPDATE_REJECTED:")
    ]
    suggested = propose_reference(question, suggestion_state, plan, manifest)
    if suggested:
        # Keep the planner's original rejection evidence while using a checked reference state.
        next_state = suggested
    if not suggested and plan.raw.get('operation_validation', {}).get('status') == 'rejected':
        result, hits, metadata = run_v2_state(question, next_state, manifest, vectors, settings)
        plan.raw.update(metadata)
        plan.raw["unresolved_filters"] = plan.raw["operation_validation"].get("errors", [])
        note = _planner_disclosure(plan, plan.raw["unresolved_filters"])
        return ((note + "\n\n" if note else "") + result), next_state, plan, hits
    from temperature_accuracy_query import update_request, remove_legacy_accuracy_filters, accuracy_clear_requested, class_accuracy_request
    if next_state.category == 'temperature_sensor':
        diagnostics = []
        next_state.temperature_accuracy_request = update_request(
            question, next_state.temperature_accuracy_request,
            reset=plan.reset or state.category != next_state.category,
            operating_context=next_state.filters, diagnostics=diagnostics)
        if not next_state.temperature_accuracy_request:
            next_state.temperature_accuracy_request = class_accuracy_request(question, next_state.filter_groups)
        if diagnostics:
            next_state = deepcopy(state)
        next_state.compatibility_warnings = [w for w in next_state.compatibility_warnings if not w.startswith('INVALID_ACCURACY_PATCH:')] + diagnostics
        if accuracy_clear_requested(question):
            remove_legacy_accuracy_filters(next_state)
        if next_state.temperature_accuracy_request:
            remove_legacy_accuracy_filters(next_state)
            if re.search(r'PCB|印刷电路板|电路板', question, re.I) and not re.search(r'PCB|印刷电路板|电路板', next_state.scenario or '', re.I):
                next_state.scenario = (next_state.scenario + '；' if next_state.scenario else '') + question
    else:
        next_state.temperature_accuracy_request = None
    if identity.status == "exact" and similarity_requested:
        next_state.search_mode = "similarity"
        next_state.reference_product = plan.raw.get("reference_product")
    elif identity.status == "exact" and not removing_identity:
        next_state.search_mode = None
        next_state.reference_product = None
    elif removing_identity:
        next_state.search_mode = None
        next_state.reference_product = None
    if not next_state.category:
        return (
            "请先说明需要查询的传感器类别。",
            next_state,
            plan,
            [],
        )

    diagnostics = plan.raw.get("operation_validation", {})
    if not suggested and diagnostics.get("errors") and not (diagnostics.get("accepted_operations") or diagnostics.get("accepted_groups")):
        plan.raw.update(status="INVALID_FILTER_UPDATE", unresolved_filters=diagnostics["errors"])
        clarified_state = next_state if not state.category and next_state.category else state
        note = _planner_disclosure(plan, diagnostics["errors"])
        from answer_integrity import application_followup
        return note or application_followup(next_state.category), clarified_state, plan, []
    from answer_integrity import application_requirement
    application = application_requirement(question)
    if application and not next_state.scenario and plan.scenario_action in {"keep", "replace"}:
        next_state.scenario = application
    execution_state = _state_for_answer(next_state, plan)
    if application and not execution_state.scenario:
        execution_state = replace(execution_state, scenario=application)
    result, hits, metadata = run_v2_state(question, execution_state, manifest, vectors, settings)
    if "applied_filters" in metadata:
        next_state.filters = [FilterOperation(**item) for item in metadata["applied_filters"]]
        next_state.filter_groups = [
            FilterGroup(**{**group, "conditions": [FilterOperation(**item) for item in group["conditions"]]})
            for group in metadata["applied_filter_groups"]
        ]
    elif metadata.get("status") in {"FILTER_EXECUTION_UNAVAILABLE", "INVALID_FILTER_UPDATE"}:
        next_state = deepcopy(state)
    planner_rejections = diagnostics.get("rejected_operations", [])
    if planner_rejections:
        metadata["unresolved_filters"] = planner_rejections + metadata.get("unresolved_filters", [])
        if metadata.get("status") == "OK":
            metadata["status"] = "PARTIAL_FILTER_UPDATE"
    # Scenario evidence continues through the existing RAG route. The
    # distinct disclosure explains that it did not constrain the database.
    pending_application = application or (plan.scenario if metadata.get("applied_filters") or metadata.get("applied_filter_groups") else None)
    if pending_application:
        metadata["unexecuted_application_requirements"] = [pending_application]
        if metadata.get("status") == "OK":
            metadata["status"] = "PARTIAL_FILTER_UPDATE"
    covered = _covered_designation_rejections(question, plan, planner_rejections, metadata)
    public_rejections = [issue for index, issue in enumerate(planner_rejections) if index not in covered]
    note = _planner_disclosure(plan, [] if suggested else public_rejections)
    if re.search(r"Johnson Controls", question, re.I) and next_state.category == "temperature_sensor":
        note = "控制器曲线兼容性仍需核对。标称阻值及其参考温度用于参数初筛，不能单独确认 Johnson Controls 曲线。" + ("\n" + note if note else "")
    if note:
        result = note + "\n\n" + result
    if migration_diagnostics:
        metadata["scope_migration_rejections"] = migration_diagnostics
        result = "已切换目录范围，旧条件中有部分未能在新范围执行。\n\n" + result
    plan.raw.update(metadata)
    return result, next_state, plan, hits
