"""Hybrid question classification for the guarded sensor knowledge base.

The classifier uses deterministic whitelist/keyword matches first.  A chat model
may supplement ambiguous questions, but its output is always normalized and
checked against the local whitelist before it is returned.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from kb import Settings
from product_catalog import available_categories, load_family_documents, product_source_paths


QUESTION_TYPES = {
    "knowledge",
    "product_identity",
    "parameter",
    "application",
    "installation",
    "usage",
    "selection",
    "comparison",
    "troubleshooting",
    "maintenance",
}

JSON_REQUIRED_INTENTS = {
    "product_identity",
    "parameter",
    "selection",
    "comparison",
}

PDF_REQUIRED_INTENTS = {
    "knowledge",
    "application",
    "installation",
    "usage",
    "comparison",
    "troubleshooting",
    "maintenance",
}


def _validate_data_sources(
    question_types: list[str],
    proposed_sources: list[str],
) -> list[str]:
    """Enforce the declared responsibilities of JSON and PDF data sources."""
    sources = {
        source
        for source in proposed_sources
        if source in {"json", "pdf"}
    }
    intents = set(question_types)
    if intents & JSON_REQUIRED_INTENTS:
        sources.add("json")
    if intents & PDF_REQUIRED_INTENTS:
        sources.add("pdf")
    return [source for source in ("json", "pdf") if source in sources]


@dataclass(frozen=True)
class QuestionClassification:
    question_types: list[str]
    sensor_type: str | None
    product_name: str | None
    model: str | None
    order_code: str | None
    parameter_names: list[str]
    data_sources: list[str]
    retrieval_queries: list[str]
    confidence: float
    needs_clarification: bool
    clarification_question: str | None
    classification_method: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class SensorCategoryClassification:
    sensor_type: str | None
    product_name: str | None
    model: str | None
    order_code: str | None
    confidence: float
    needs_clarification: bool
    clarification_question: str | None
    classification_method: str
    category_action: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _whitelist_entities(manifest: dict) -> list[dict]:
    return [
        item
        for item in manifest.get("chunks", [])
        if item.get("record_type") in {
            "model",
            "variant",
            "unclassified_product",
        }
    ]


def _match_whitelist_entity(question: str, manifest: dict) -> dict[str, Any]:
    normalized = question.casefold()
    candidates: list[tuple[int, dict, str]] = []
    for item in _whitelist_entities(manifest):
        for field in ("product_name", "model_name", "order_code", "aliases"):
            raw_values = item.get(field, [])
            values = raw_values if isinstance(raw_values, list) else [raw_values]
            for raw_value in values:
                value = str(raw_value).strip()
                if value and value.casefold() in normalized:
                    candidates.append((len(value), item, field))
    if not candidates:
        return {}
    _, item, field = max(candidates, key=lambda candidate: candidate[0])
    return {
        "sensor_type": item.get("category") or None,
        "product_name": (
            str(item.get("product_name")).strip()
            if field == "product_name"
            and item.get("record_type") in {"variant", "unclassified_product"}
            else None
        ),
        "model": str(item.get("model_name", "")).strip() or None,
        "order_code": (
            str(item.get("order_code", "")).strip()
            if field == "order_code"
            else None
        ),
    }


def _explicit_sensor_type(
    question: str,
    history: list[dict] | None = None,
) -> str | None:
    """Preserve an explicitly named knowledge-base category across follow-ups."""
    current = question.casefold()
    if "流量传感器" in current or "flow sensor" in current:
        return "flow_sensor"
    if "电导率传感器" in current or "conductivity sensor" in current:
        return "conductivity_sensor"
    if "温度传感器" in current or "temperature sensor" in current:
        return "temperature_sensor"
    for message in reversed(history or []):
        if message.get("role") != "user":
            continue
        content = str(message.get("content", "")).casefold()
        if "流量传感器" in content or "flow sensor" in content:
            return "flow_sensor"
        if "电导率传感器" in content or "conductivity sensor" in content:
            return "conductivity_sensor"
        if "温度传感器" in content or "temperature sensor" in content:
            return "temperature_sensor"
    return None


def classify_sensor_category(
    question: str,
    manifest: dict,
    settings: Settings,
    history: list[dict] | None = None,
    current_category: str | None = None,
) -> SensorCategoryClassification:
    """Classify the sensor family; preserve it across parameter-only follow-ups."""
    entity = _match_whitelist_entity(question, manifest)
    explicitly_named = entity.get("sensor_type") or _explicit_sensor_type(question)
    sensor_type = explicitly_named or current_category or _explicit_sensor_type(
        question, history
    )
    category_action = (
        "replace"
        if current_category and explicitly_named and explicitly_named != current_category
        else None
    )
    confidence = 1.0 if sensor_type else 0.0
    method = "local_entity" if entity.get("sensor_type") else "rules"

    if not explicitly_named and (sensor_type is None or current_category is not None):
        categories = available_categories(manifest)
        messages = [
            {
                "role": "system",
                "content": (
                    "只判断用户询问的产品类别，不回答问题。"
                    f"sensor_type只能从{categories}中选择或为null，confidence为0到1。"
                    "category_action仅在用户本轮明确要求改查另一产品类别时为replace，"
                    "否则为null。产品的工作温度、量程或其他参数要求不是更换类别。"
                    "已有类别时，省略类别的后续要求必须沿用current_category。"
                    "输出JSON对象，包含sensor_type、category_action、confidence。"
                ),
            }
        ]
        if history:
            messages.extend(history)
        messages.append({
            "role": "user",
            "content": f"current_category={current_category}; user_input={question}",
        })
        try:
            response = settings.client().chat.completions.create(
                model=settings.classifier_model,
                temperature=0,
                response_format={"type": "json_object"},
                messages=messages,
            )
            result = _extract_json_object(response.choices[0].message.content or "")
            proposed = result.get("sensor_type")
            if current_category is not None:
                if (
                    result.get("category_action") == "replace"
                    and proposed in categories
                    and proposed != current_category
                ):
                    category_action = "replace"
                    sensor_type = proposed
                else:
                    sensor_type = current_category
            elif proposed in categories:
                sensor_type = proposed
            confidence = max(
                0.0,
                min(1.0, float(result.get("confidence", 0.0))),
            )
            method = "llm"
        except Exception:
            method = "llm_failed"

    needs_clarification = sensor_type is None
    return SensorCategoryClassification(
        sensor_type=sensor_type,
        product_name=entity.get("product_name"),
        model=entity.get("model"),
        order_code=entity.get("order_code"),
        confidence=min(confidence, 0.55) if needs_clarification else confidence,
        needs_clarification=needs_clarification,
        clarification_question=(
            "请确认你询问的是电导率、流量还是温度传感器。"
            if needs_clarification
            else None
        ),
        classification_method=method,
        category_action=category_action,
    )


def _extract_json_object(text: str) -> dict:
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    candidate = fenced.group(1) if fenced else None
    if candidate is None:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            candidate = text[start : end + 1]
    if candidate is None:
        raise ValueError("分类模型没有返回 JSON 对象。")
    value = json.loads(candidate)
    if not isinstance(value, dict):
        raise ValueError("分类模型返回的结果不是 JSON 对象。")
    return value


def _available_parameter_names(
    manifest: dict,
    model_name: str | None,
    product_name: str | None = None,
    sensor_type: str | None = None,
) -> list[str]:
    """Return real JSON field names; no translated keyword aliases are used."""
    names: set[str] = set()
    target_model = (model_name or "").casefold()
    target_product = (product_name or "").casefold()
    for path in product_source_paths(manifest):
        for document in load_family_documents(path):
            if sensor_type and (document.get("family") or {}).get("category") != sensor_type:
                continue
            for model in document.get("models") or []:
                if (
                    target_model
                    and str(model.get("model_name", "")).casefold() != target_model
                ):
                    continue
                items = list(model.get("model_specifications") or [])
                items.extend(model.get("model_dimensions") or [])
                for variant in model.get("variants") or []:
                    if (
                        target_product
                        and str(variant.get("product_name", "")).casefold()
                        != target_product
                    ):
                        continue
                    items.extend(variant.get("variant_specifications") or [])
                    items.extend(variant.get("variant_dimensions") or [])
                for item in items:
                    name = (
                        item.get("parameter")
                        or item.get("canonical_parameter")
                    )
                    if name:
                        names.add(str(name))
    return sorted(names, key=str.casefold)


def _llm_classify(
    question: str,
    manifest: dict,
    settings: Settings,
    history: list[dict] | None,
    matched_model: str | None = None,
    matched_product: str | None = None,
    sensor_type: str | None = None,
) -> dict:
    allowed_models = sorted(
        {
            str(item.get("model_name"))
            for item in _whitelist_entities(manifest)
            if item.get("model_name")
        },
        key=str.casefold,
    )
    allowed_parameters = _available_parameter_names(
        manifest,
        matched_model,
        matched_product,
        sensor_type,
    )
    messages = [
        {
            "role": "system",
            "content": (
                "你是传感器问答路由分类器，只做分类，不回答问题。"
                "输出一个 JSON 对象，不要输出其他内容。"
                f"question_types 只能从 {sorted(QUESTION_TYPES)} 中选择，可多选；"
                "product_identity 只用于询问某一个已明确型号或产品的所属类别，"
                "使用该类型时 model 必须非空；"
                "询问有哪些产品、产品列表、旗下型号或整体产品介绍时使用 selection，"
                "不得使用 product_identity；"
                "knowledge 只用于概念和原理，不用于产品目录或型号列表；"
                "sensor_type 只能是 conductivity_sensor、flow_sensor、"
                "temperature_sensor 或 null；"
                "模型只能从给定白名单中原样选择，无法确认则为 null；"
                "parameter_names 必须从给定参数字段列表中原样选择，不得翻译、"
                "改写或创造字段；"
                "data_sources 只能从 json、pdf 中选择，可多选；"
                "retrieval_queries 应提供用于检索的简短查询，可多条；"
                "confidence 必须是 0 到 1。"
                "JSON 字段：question_types、sensor_type、model、"
                "parameter_names、data_sources、retrieval_queries、confidence、"
                "needs_clarification、clarification_question。"
                f"\n允许的型号白名单：{allowed_models}"
                f"\n当前可选参数字段：{allowed_parameters}"
            ),
        }
    ]
    if history:
        messages.extend(history)
    messages.append({"role": "user", "content": question})
    response = settings.client().chat.completions.create(
        model=settings.classifier_model,
        temperature=0,
        messages=messages,
    )
    return _extract_json_object(response.choices[0].message.content or "")


def classify_question(
    question: str,
    manifest: dict,
    settings: Settings | None = None,
    history: list[dict] | None = None,
    use_llm_for_ambiguous: bool = True,
) -> QuestionClassification:
    """Classify a question without changing retrieval or answer behavior."""
    question = question.strip()
    if not question:
        return QuestionClassification(
            question_types=[],
            sensor_type=None,
            product_name=None,
            model=None,
            order_code=None,
            parameter_names=[],
            data_sources=[],
            retrieval_queries=[],
            confidence=0.0,
            needs_clarification=True,
            clarification_question="请描述你想了解的传感器问题。",
            classification_method="rules",
        )

    entity = _match_whitelist_entity(question, manifest)
    sensor_type = entity.get("sensor_type") or _explicit_sensor_type(
        question,
        history,
    )
    question_types: list[str] = []
    parameter_names: list[str] = []
    data_sources: list[str] = []
    retrieval_queries: list[str] = []
    method = "llm_unavailable"
    llm_needs_clarification = False
    llm_clarification_question: str | None = None
    llm_confidence = 0.0

    if settings is not None and use_llm_for_ambiguous:
        try:
            model_result = _llm_classify(
                question,
                manifest,
                settings,
                history,
                matched_model=entity.get("model"),
                matched_product=entity.get("product_name"),
                sensor_type=sensor_type,
            )
            proposed_types = model_result.get("question_types") or []
            if isinstance(proposed_types, str):
                proposed_types = [proposed_types]
            normalized_types = []
            for value in proposed_types:
                normalized = str(value)
                if normalized in QUESTION_TYPES and normalized not in normalized_types:
                    normalized_types.append(normalized)
            if normalized_types:
                question_types = normalized_types

            proposed_sensor = model_result.get("sensor_type")
            if sensor_type is None and proposed_sensor in {
                "conductivity_sensor",
                "flow_sensor",
                "temperature_sensor",
            }:
                sensor_type = proposed_sensor

            proposed_model = str(model_result.get("model") or "").strip()
            allowed_models = {
                str(item.get("model_name", "")).casefold(): str(item.get("model_name"))
                for item in _whitelist_entities(manifest)
                if item.get("model_name")
            }
            if not entity.get("model") and proposed_model.casefold() in allowed_models:
                entity["model"] = allowed_models[proposed_model.casefold()]

            if (
                "product_identity" in question_types
                and not (
                    entity.get("model")
                    or entity.get("product_name")
                    or entity.get("order_code")
                )
            ):
                question_types = [
                    item
                    for item in question_types
                    if item != "product_identity"
                ]

            proposed_parameters = model_result.get("parameter_names") or []
            if isinstance(proposed_parameters, list):
                allowed_parameters = {
                    value.casefold(): value
                    for value in _available_parameter_names(
                        manifest,
                        entity.get("model"),
                        entity.get("product_name"),
                        sensor_type,
                    )
                }
                validated_parameters = [
                    allowed_parameters[str(value).casefold()]
                    for value in proposed_parameters
                    if str(value).casefold() in allowed_parameters
                ]
                if validated_parameters:
                    parameter_names = list(dict.fromkeys(validated_parameters))
            proposed_sources = model_result.get("data_sources") or []
            if isinstance(proposed_sources, str):
                proposed_sources = [proposed_sources]
            data_sources = _validate_data_sources(
                question_types,
                [str(source) for source in proposed_sources],
            )
            proposed_queries = model_result.get("retrieval_queries") or []
            if isinstance(proposed_queries, str):
                proposed_queries = [proposed_queries]
            retrieval_queries = [
                str(value).strip()
                for value in proposed_queries
                if str(value).strip()
            ][:5]
            llm_needs_clarification = bool(
                model_result.get("needs_clarification", False)
            )
            llm_clarification_question = (
                str(model_result.get("clarification_question") or "").strip()
                or None
            )
            if (
                sensor_type is not None
                and llm_needs_clarification
                and llm_clarification_question
                and (
                    "传感器类别" in llm_clarification_question
                    or (
                        "电导率传感器" in llm_clarification_question
                        and "流量传感器" in llm_clarification_question
                    )
                )
            ):
                llm_needs_clarification = False
                llm_clarification_question = None
            # A known-category recommendation may be provisional, but it is
            # still answerable by comparing the available whitelist variants.
            # Missing ideal preferences must not prevent retrieval altogether.
            if sensor_type is not None and "selection" in question_types:
                llm_needs_clarification = False
                llm_clarification_question = None
            try:
                llm_confidence = max(
                    0.0,
                    min(1.0, float(model_result.get("confidence", 0.0))),
                )
            except (TypeError, ValueError):
                llm_confidence = 0.0
            method = "llm"
        except Exception:
            method = "llm_failed"

    needs_clarification = (
        llm_needs_clarification or not question_types or not data_sources
    )
    clarification_question = llm_clarification_question
    if not question_types or not data_sources:
        clarification_question = "暂时无法完成问题分类，请重试或补充更明确的问题信息。"

    if sensor_type is None and not entity.get("model"):
        needs_clarification = True
        clarification_question = "请确认你询问的是电导率、流量还是温度传感器。"

    confidence = llm_confidence if method == "llm" else 0.0
    if needs_clarification:
        confidence = min(confidence, 0.55)

    return QuestionClassification(
        question_types=question_types,
        sensor_type=sensor_type,
        product_name=entity.get("product_name"),
        model=entity.get("model"),
        order_code=entity.get("order_code"),
        parameter_names=parameter_names,
        data_sources=data_sources,
        retrieval_queries=retrieval_queries,
        confidence=confidence,
        needs_clarification=needs_clarification,
        clarification_question=clarification_question,
        classification_method=method,
    )
