"""Route guarded retrieval to JSON product records and/or PDF text records."""

from __future__ import annotations

import numpy as np

from kb import Settings, embed_texts
from question_classifier import QuestionClassification


SOURCE_RECORD_TYPES = {
    "json": {"model", "variant", "unclassified_product"},
    "pdf": {"knowledge"},
}


def _top_hits(
    scores: np.ndarray,
    manifest: dict,
    candidate_ids: list[int],
    limit: int,
) -> list[dict]:
    if not candidate_ids or limit <= 0:
        return []
    ids = np.asarray(candidate_ids, dtype=int)
    selected = ids[np.argsort(scores[ids])[::-1][: min(limit, len(ids))]]
    return [
        {**manifest["chunks"][int(index)], "score": float(scores[int(index)])}
        for index in selected
    ]


def _classified_model_id(
    classification: QuestionClassification,
    manifest: dict,
) -> str | None:
    """Resolve the classifier's canonical model name to its whitelist model ID."""
    if not classification.model:
        return None
    target = classification.model.casefold()
    for item in manifest.get("chunks", []):
        if (
            item.get("record_type") == "model"
            and item.get("category") == classification.sensor_type
            and str(item.get("model_name", "")).casefold() == target
        ):
            return str(item.get("model_id", "")).strip() or None
    return None


def _knowledge_applies_to_model(item: dict, model_id: str | None) -> bool:
    """Legacy single-model guard; never broaden product facts without an ID."""
    if item.get("record_type") != "knowledge":
        return True
    scope = item.get("scope")
    if scope == "unresolved":
        return False
    if scope in {"category", "structural_group"} or item.get("knowledge_type") == "category_general":
        return True
    if model_id is None:
        return False
    linked_models = {
        str(value).strip() for value in item.get("model_ids", []) if value
    }
    return scope in {"model", "multi_model"} and model_id in linked_models


def _candidate_identity(candidate: dict, position: int) -> dict:
    """Return stable catalog identities; names are labels, never match keys."""
    model_id = str(candidate.get("model_id") or "").strip()
    variant_id = str(candidate.get("variant_id") or "").strip()
    if variant_id:
        entity_type = "variant"
        candidate_id = variant_id
    elif model_id:
        entity_type = "model"
        candidate_id = model_id
    else:
        entity_type = "UNKNOWN"
        candidate_id = f"UNKNOWN:{position}"
    return {
        "candidate_id": candidate_id,
        "entity_type": entity_type,
        "model_id": model_id or "UNKNOWN",
        "variant_id": variant_id or "UNKNOWN",
        "model_name": str(candidate.get("model_name") or "").strip(),
        "product_name": str(candidate.get("product_name") or "").strip(),
    }


def bind_knowledge_to_candidates(
    item: dict,
    candidates: list[dict],
) -> tuple[dict | None, str]:
    """Bind one knowledge chunk to exact candidate IDs before ranking."""
    if item.get("record_type") != "knowledge":
        return dict(item), "not_knowledge"

    scope = str(item.get("scope") or "").strip()
    identities = [_candidate_identity(candidate, index) for index, candidate in enumerate(candidates)]
    if scope == "unresolved":
        return None, "scope_unresolved"
    if scope == "structural_group":
        bound = dict(item)
        bound.update({
            "applicable_candidate_ids": [],
            "applicable_candidates": [],
            "binding_basis": "structural_group_explanatory_only",
        })
        return bound, "eligible_structural_group_explanatory"
    if scope == "category" or item.get("knowledge_type") == "category_general":
        bound = dict(item)
        bound.update({
            "applicable_candidate_ids": [],
            "applicable_candidates": [],
            "binding_basis": "category_general_only",
        })
        return bound, "eligible_category_general"

    linked_models = {
        str(value).strip() for value in item.get("model_ids", []) if str(value).strip()
    }
    linked_variants = {
        str(value).strip() for value in item.get("variant_ids", []) if str(value).strip()
    }
    if scope == "variant":
        if not linked_variants:
            return None, "missing_variant_ids"
        applicable = [
            identity
            for identity in identities
            if identity["entity_type"] == "variant"
            and identity["variant_id"] in linked_variants
            and (not linked_models or identity["model_id"] in linked_models)
        ]
        basis = "exact_variant_id_intersection"
    elif scope in {"model", "multi_model"}:
        if not linked_models:
            return None, "missing_model_ids"
        applicable = [
            identity
            for identity in identities
            if identity["model_id"] != "UNKNOWN"
            and identity["model_id"] in linked_models
        ]
        basis = "exact_model_id_intersection"
    else:
        return None, "unsupported_scope"

    if not applicable:
        return None, "no_candidate_id_intersection"
    bound = dict(item)
    bound.update({
        "applicable_candidate_ids": [entry["candidate_id"] for entry in applicable],
        "applicable_candidates": applicable,
        "binding_basis": basis,
    })
    return bound, "eligible"


def retrieve_by_classification(
    question: str,
    classification: QuestionClassification,
    manifest: dict,
    vectors: np.ndarray,
    settings: Settings,
    query_vector: np.ndarray | None = None,
) -> list[dict]:
    """Retrieve a balanced Top-K from only the data sources selected by routing."""
    routed_sources = [
        source
        for source in classification.data_sources
        if source in SOURCE_RECORD_TYPES
    ]
    if not routed_sources or classification.needs_clarification:
        return []

    question_types = set(classification.question_types)
    if (
        routed_sources == ["json"]
        and classification.model
        and question_types <= {"product_identity", "parameter"}
    ):
        return [
            {
                **item,
                "score": None,
                "routed_source": "json",
                "selection_source": "structured_json",
            }
            for item in manifest.get("chunks", [])
            if item.get("record_type") in SOURCE_RECORD_TYPES["json"]
            and item.get("category") == classification.sensor_type
            and str(item.get("model_name", "")).casefold()
            == classification.model.casefold()
        ][: settings.top_k]

    if query_vector is None:
        planned_query = "\n".join(classification.retrieval_queries) or question
        query_vector = embed_texts(
            settings.client(),
            manifest["embedding_model"],
            [planned_query],
        )[0]
    scores = vectors @ query_vector
    target_model_id = _classified_model_id(classification, manifest)

    hits: list[dict] = []
    for source in routed_sources:
        allowed_types = SOURCE_RECORD_TYPES[source]
        candidate_ids = [
            index
            for index, item in enumerate(manifest.get("chunks", []))
            if item.get("record_type") in allowed_types
            and _knowledge_applies_to_model(item, target_model_id)
            and (
                classification.sensor_type is None
                or item.get("category") == classification.sensor_type
            )
            and (
                classification.model is None
                or not item.get("model_name")
                or str(item.get("model_name", "")).casefold()
                == classification.model.casefold()
            )
        ]
        # Comparison queries need a wider candidate pool because sibling
        # variants of one base model often have nearly identical embeddings
        # and can otherwise occupy every Top-K slot before model diversity is
        # applied by select_answer_hits().
        source_limit = (
            settings.top_k * 4
            if source == "json" and "comparison" in question_types
            else settings.top_k
        )
        source_hits = _top_hits(scores, manifest, candidate_ids, source_limit)
        for item in source_hits:
            item["routed_source"] = source
        hits.extend(source_hits)

    # Mixed questions receive up to Top-K JSON and Top-K PDF results.  Keep a
    # stable score order while preserving the source label for observability.
    return sorted(hits, key=lambda item: item["score"], reverse=True)


def retrieve_balanced_context(
    question: str,
    category: str,
    manifest: dict,
    vectors: np.ndarray,
    settings: Settings,
    *,
    model: str | None = None,
    candidates: list[dict] | None = None,
    query_vector: np.ndarray | None = None,
    limit_per_source: int = 5,
) -> tuple[list[dict], list[dict]]:
    """Return balanced product and annotated-knowledge evidence."""
    if query_vector is None:
        query_vector = embed_texts(
            settings.client(),
            manifest["embedding_model"],
            [question],
        )[0]
    scores = vectors @ query_vector

    product_ids = [
        index
        for index, item in enumerate(manifest.get("chunks", []))
        if item.get("category") == category
        and item.get("record_type")
        in {"model", "variant", "unclassified_product"}
        and (
            model is None
            or str(item.get("model_name", "")).casefold() == model.casefold()
        )
    ]
    ranked_products = _top_hits(
        scores,
        manifest,
        product_ids,
        max(limit_per_source * 4, limit_per_source),
    )
    product_hits = []
    seen_models: set[str] = set()
    duplicates = []
    for item in ranked_products:
        model_key = str(
            item.get("model_id") or item.get("model_name") or item.get("id")
        ).casefold()
        if model is None and model_key in seen_models:
            duplicates.append(item)
            continue
        seen_models.add(model_key)
        product_hits.append(item)
    product_hits = (product_hits + duplicates)[:limit_per_source]
    for item in product_hits:
        item["routed_source"] = "product_json"

    candidate_scope = list(candidates or [])
    if candidates is None and model:
        model_record = next(
            (
                item for item in manifest.get("chunks", [])
                if item.get("record_type") == "model"
                and item.get("category") == category
                and str(item.get("model_name", "")).casefold() == model.casefold()
            ),
            None,
        )
        if model_record:
            candidate_scope = [model_record]

    bound_by_index: dict[int, dict] = {}
    for index, item in enumerate(manifest.get("chunks", [])):
        if item.get("category") != category or item.get("record_type") != "knowledge":
            continue
        bound, _reason = bind_knowledge_to_candidates(item, candidate_scope)
        if bound is not None:
            bound_by_index[index] = bound
    knowledge_ids = list(bound_by_index)
    knowledge_hits = _top_hits(
        scores,
        manifest,
        knowledge_ids,
        limit_per_source,
    )
    for item in knowledge_hits:
        bound = bound_by_index[int(item["id"])]
        item.update({
            "applicable_candidate_ids": bound["applicable_candidate_ids"],
            "applicable_candidates": bound["applicable_candidates"],
            "binding_basis": bound["binding_basis"],
        })
        item["routed_source"] = "knowledge_json"
    return product_hits, knowledge_hits
