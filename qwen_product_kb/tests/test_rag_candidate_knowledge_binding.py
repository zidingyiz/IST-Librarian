"""Offline regressions for strict knowledge-to-candidate ID binding."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from answer_v2 import answer_v2
from product_filter_v2 import filter_products
from query_schema_v2 import QueryState
from retrieval_router import bind_knowledge_to_candidates, retrieve_balanced_context


ROOT = Path(__file__).parents[1]
MANIFEST_PATH = ROOT / "data" / "conductivity_index" / "manifest.json"


def _load_manifest() -> dict:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def _chunk(manifest: dict, chunk_id: str) -> dict:
    return next(item for item in manifest["chunks"] if item.get("chunk_id") == chunk_id)


def _variant(manifest: dict, variant_id: str) -> dict:
    return next(
        item for item in manifest["chunks"]
        if item.get("record_type") == "variant" and item.get("variant_id") == variant_id
    )


def test_fs7_and_fs2_chunks_bind_only_to_their_exact_models():
    manifest = _load_manifest()
    fs2 = _variant(manifest, "VF001")
    fs7 = _variant(manifest, "VF003")
    fs74w = _variant(manifest, "VF004")

    fs2_bound, _ = bind_knowledge_to_candidates(_chunk(manifest, "FLOW-PDF-009"), [fs2, fs7, fs74w])
    fs7_bound, _ = bind_knowledge_to_candidates(_chunk(manifest, "FLOW-PDF-011"), [fs2, fs7, fs74w])
    comparison, _ = bind_knowledge_to_candidates(_chunk(manifest, "FLOW-PDF-012"), [fs2, fs7, fs74w])

    assert fs2_bound["applicable_candidate_ids"] == ["VF001"]
    assert fs7_bound["applicable_candidate_ids"] == ["VF003"]
    assert comparison["applicable_candidate_ids"] == ["VF003", "VF004"]


def test_variant_scope_does_not_expand_to_sibling_variant():
    manifest = _load_manifest()
    vh003 = _variant(manifest, "VH003")
    vh005 = _variant(manifest, "VH005")
    bound, reason = bind_knowledge_to_candidates(
        _chunk(manifest, "HUM-TEXT-007"), [vh003, vh005]
    )
    assert reason == "eligible"
    assert bound["applicable_candidate_ids"] == ["VH003"]


def test_unrelated_model_is_not_admitted_and_multi_model_is_intersected():
    manifest = _load_manifest()
    v015 = _variant(manifest, "V015")  # M007
    v008 = _variant(manifest, "V008")  # M003
    v009 = _variant(manifest, "V009")  # M004, unrelated
    bound, _ = bind_knowledge_to_candidates(
        _chunk(manifest, "COND-PDF-002"), [v015, v008, v009]
    )
    assert bound["applicable_candidate_ids"] == ["V015", "V008"]


def test_category_and_structural_group_are_explanatory_while_unresolved_is_isolated():
    manifest = _load_manifest()
    candidate = _variant(manifest, "V015")
    category, category_reason = bind_knowledge_to_candidates(
        _chunk(manifest, "COND-PDF-003"), [candidate]
    )
    unresolved, unresolved_reason = bind_knowledge_to_candidates(
        _chunk(manifest, "COND-PDF-013"), [candidate]
    )
    structural, structural_reason = bind_knowledge_to_candidates(
        _chunk(manifest, "COND-PDF-001"), [candidate]
    )
    assert category_reason == "eligible_category_general"
    assert category["applicable_candidate_ids"] == []
    assert category["binding_basis"] == "category_general_only"
    assert unresolved is None and unresolved_reason == "scope_unresolved"
    assert structural_reason == "eligible_structural_group_explanatory"
    assert structural["applicable_candidate_ids"] == []
    assert structural["binding_basis"] == "structural_group_explanatory_only"


def test_missing_or_unknown_ids_fail_closed_without_name_matching():
    candidate = {
        "model_name": "Looks Like Model X",
        "product_name": "Looks Like Variant X",
    }
    missing_variant, reason = bind_knowledge_to_candidates(
        {"record_type": "knowledge", "scope": "variant", "variant_ids": []}, [candidate]
    )
    assert missing_variant is None and reason == "missing_variant_ids"
    missing_model, reason = bind_knowledge_to_candidates(
        {"record_type": "knowledge", "scope": "model", "model_ids": []}, [candidate]
    )
    assert missing_model is None and reason == "missing_model_ids"
    named_only, reason = bind_knowledge_to_candidates(
        {
            "record_type": "knowledge",
            "scope": "model",
            "model_ids": ["MISSING"],
            "model_names": ["Looks Like Model X"],
        },
        [candidate],
    )
    assert named_only is None and reason == "no_candidate_id_intersection"


def test_retrieval_filters_before_top_k_and_recomputes_for_changed_candidates():
    chunks = [
        {"id": 0, "record_type": "model", "category": "flow_sensor", "model_id": "MF001", "model_name": "FS2"},
        {"id": 1, "record_type": "knowledge", "category": "flow_sensor", "chunk_id": "FS2", "scope": "model", "model_ids": ["MF001"], "text": "FS2 only"},
        {"id": 2, "record_type": "knowledge", "category": "flow_sensor", "chunk_id": "FS7", "scope": "model", "model_ids": ["MF002"], "text": "FS7 only"},
        {"id": 3, "record_type": "knowledge", "category": "flow_sensor", "chunk_id": "GENERAL", "scope": "category", "model_ids": [], "text": "general"},
        {"id": 4, "record_type": "knowledge", "category": "flow_sensor", "chunk_id": "STRUCT", "scope": "structural_group", "model_ids": [], "text": "structural"},
    ]
    manifest = {"embedding_model": "offline", "chunks": chunks}
    vectors = np.asarray([[0.0], [0.8], [1.0], [0.2], [2.0]])
    settings = SimpleNamespace(top_k=10, client=lambda: None)
    fs2 = {"model_id": "MF001", "variant_id": "VF001", "model_name": "FS2", "product_name": "FS2 product"}
    fs7 = {"model_id": "MF002", "variant_id": "VF003", "model_name": "FS7", "product_name": "FS7 product"}

    _, first_hits = retrieve_balanced_context(
        "q", "flow_sensor", manifest, vectors, settings,
        candidates=[fs2, fs7], query_vector=np.asarray([1.0]), limit_per_source=10,
    )
    assert [item["chunk_id"] for item in first_hits] == ["STRUCT", "FS7", "FS2", "GENERAL"]
    assert next(item for item in first_hits if item["chunk_id"] == "FS2")["applicable_candidate_ids"] == ["VF001"]
    assert next(item for item in first_hits if item["chunk_id"] == "FS7")["applicable_candidate_ids"] == ["VF003"]

    _, next_hits = retrieve_balanced_context(
        "q", "flow_sensor", manifest, vectors, settings,
        candidates=[fs7], query_vector=np.asarray([1.0]), limit_per_source=10,
    )
    assert [item["chunk_id"] for item in next_hits] == ["STRUCT", "FS7", "GENERAL"]


def test_answer_context_contains_explicit_binding_and_category_warning():
    captured = {}

    class Completions:
        def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="已核对。"))]
            )

    settings = SimpleNamespace(
        chat_model="offline",
        client=lambda: SimpleNamespace(chat=SimpleNamespace(completions=Completions())),
    )
    products = [
        {"model_id": "MF001", "variant_id": "VF001", "model_name": "FS2", "product_name": "FS2 product", "order_code": "1", "category": "flow_sensor", "facts": []},
        {"model_id": "MF002", "variant_id": "VF003", "model_name": "FS7", "product_name": "FS7 product", "order_code": "2", "category": "flow_sensor", "facts": []},
    ]
    knowledge = [
        {
            "scope": "model", "binding_basis": "exact_model_id_intersection",
            "applicable_candidate_ids": ["VF001"],
            "applicable_candidates": [{"candidate_id": "VF001", "model_id": "MF001", "variant_id": "VF001", "product_name": "FS2 product"}],
            "source": "flow.pdf", "page": 3, "text": "FS2 fact",
        },
        {
            "scope": "category", "binding_basis": "category_general_only",
            "applicable_candidate_ids": [], "applicable_candidates": [],
            "source": "flow.pdf", "page": 1, "text": "general fact",
        },
        {
            "scope": "structural_group", "binding_basis": "structural_group_explanatory_only",
            "applicable_candidate_ids": [], "applicable_candidates": [],
            "source": "flow.pdf", "page": 2, "text": "structural explanation",
        },
        {
            "scope": "model", "binding_basis": "exact_model_id_intersection",
            "applicable_candidate_ids": ["VF999"],
            "applicable_candidates": [{"candidate_id": "VF999", "model_id": "MF999", "variant_id": "VF999", "product_name": "stale"}],
            "source": "flow.pdf", "page": 4, "text": "FS7 fact from stale turn",
        },
    ]
    answer_v2(
        "比较场景", QueryState(category="flow_sensor", scenario="比较场景"),
        products, knowledge, settings, {"chunks": []},
    )
    prompt = captured["messages"][1]["content"]
    assert "候选ID=VF001，Model ID=MF001，Variant ID=VF001，产品名=FS2 product" in prompt
    assert "仅类别通用；不得作为任何具体候选的专属特性" in prompt
    assert "仅用于结构、原理或应用解释；不得据此认定任何具体候选具备该特性" in prompt
    assert "structural explanation" in prompt
    assert "FS2 fact" in prompt and "FS7 fact" not in prompt


def test_product_filter_results_are_unchanged_by_binding_calls():
    manifest = _load_manifest()
    state = QueryState(category="flow_sensor")
    before = [item.get("variant_id") for item in filter_products(manifest, state)]
    bind_knowledge_to_candidates(_chunk(manifest, "FLOW-PDF-009"), before and [_variant(manifest, before[0])] or [])
    after = [item.get("variant_id") for item in filter_products(manifest, state)]
    assert after == before
