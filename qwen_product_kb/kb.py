"""PDF 产品知识库核心：解析、切片、Qwen Embedding、检索和问答。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import numpy as np
from dotenv import load_dotenv
from openai import OpenAI
from pypdf import PdfReader
from product_catalog import load_family_documents


ROOT = Path(__file__).resolve().parent
SOURCE_DIR = ROOT / "Source"
DEFAULT_PDF = ROOT.parent / "tempsensor.pdf"
DEFAULT_INDEX_DIR = ROOT / "data" / "index"
# Structured queries and index builds share the repository-level MVP source of truth.
# The older Source/MVP_sensor_product_knowledge.json remains only as a historical snapshot.
DEFAULT_PRODUCT_JSON = ROOT.parent / "MVP_sensor_product_knowledge.json"
#DEFAULT_CONDUCTIVITY_PDF = ROOT.parent / "conductivity_text.pdf"
DEFAULT_CONDUCTIVITY_CHUNKS = SOURCE_DIR / "conductivity_text_chunks.json"
DEFAULT_TEMP_CHUNKS = SOURCE_DIR / "temperature_text_chunks.json"
#DEFAULT_FLOW_PDF = ROOT.parent / "Flow_text.pdf"
DEFAULT_FLOW_CHUNKS = SOURCE_DIR / "flow_text_chunks.json"
DEFAULT_HUMIDITY_CHUNKS = SOURCE_DIR / "humidity_text_chunks.json"
CONDUCTIVITY_INDEX_DIR = ROOT / "data" / "conductivity_index"


@dataclass(frozen=True)
class Settings:
    api_key: str
    base_url: str
    chat_model: str
    embedding_model: str
    top_k: int
    chunk_size: int
    chunk_overlap: int
    classifier_model: str = "qwen3.7-flash"
    scope_model: str = "qwen3.7-flash"
    planner_model: str = "qwen3.7-flash"
    answer_model: str = "qwen-plus"
    planner_thinking: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv(ROOT / ".env")
        settings = cls(
            api_key=os.getenv("DASHSCOPE_API_KEY", "").strip(),
            base_url=os.getenv(
                "DASHSCOPE_BASE_URL",
                "https://dashscope.aliyuncs.com/compatible-mode/v1",
            ).rstrip("/"),
            chat_model=os.getenv("QWEN_CHAT_MODEL", "qwen-plus"),
            embedding_model=os.getenv("QWEN_EMBEDDING_MODEL", "text-embedding-v4"),
            top_k=int(os.getenv("TOP_K", "5")),
            chunk_size=int(os.getenv("CHUNK_SIZE", "800")),
            chunk_overlap=int(os.getenv("CHUNK_OVERLAP", "120")),
            classifier_model=os.getenv(
                "QWEN_CLASSIFIER_MODEL",
                "qwen3.7-flash",
            ).strip(),
            scope_model=os.getenv("QWEN_SCOPE_MODEL", "qwen3.7-flash").strip(),
            planner_model=os.getenv("QWEN_PLANNER_MODEL", "qwen3.7-flash").strip(),
            answer_model=os.getenv("QWEN_ANSWER_MODEL", "qwen-plus").strip(),
            planner_thinking=os.getenv("QWEN_PLANNER_THINKING", "false").strip().casefold() == "true",
        )
        settings.log_runtime_models()
        return settings

    def model_runtime_trace(self) -> dict[str, str]:
        """Return the resolved role-to-model mapping without credentials."""
        return {
            "scope_model": self.scope_model,
            "classifier_model": self.classifier_model,
            "planner_model": self.planner_model,
            "answer_model": self.answer_model,
        }

    def log_runtime_models(self) -> None:
        print("MODEL_RUNTIME " + json.dumps(self.model_runtime_trace(), ensure_ascii=False))

    def client(self) -> OpenAI:
        if not self.api_key or self.api_key == "sk-your-key-here":
            raise RuntimeError("未配置 DASHSCOPE_API_KEY，请先复制 .env.example 为 .env 并填写密钥。")
        return OpenAI(api_key=self.api_key, base_url=self.base_url)


def _clean_text(text: str) -> str:
    text = text.replace("\x00", " ").replace("\u00ad", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_pdf(pdf_path: Path) -> list[dict]:
    """逐页提取文本，保留页码，便于答案标注来源。"""
    reader = PdfReader(str(pdf_path))
    pages = []
    for page_no, page in enumerate(reader.pages, start=1):
        text = _clean_text(page.extract_text() or "")
        if text:
            pages.append({"page": page_no, "text": text})
    if not pages:
        raise ValueError("PDF 未提取到文本；若它是扫描件，需要先增加 OCR。")
    return pages


def _split_one(text: str, size: int, overlap: int) -> Iterable[str]:
    if not 0 <= overlap < size:
        raise ValueError("CHUNK_OVERLAP 必须大于等于 0 且小于 CHUNK_SIZE")
    start = 0
    while start < len(text):
        hard_end = min(start + size, len(text))
        end = hard_end
        if hard_end < len(text):
            candidates = [text.rfind(mark, start + size // 2, hard_end) for mark in ("\n", "。", ". ", "; ", "；")]
            best = max(candidates)
            if best > start:
                end = best + 1
        chunk = text[start:end].strip()
        if chunk:
            yield chunk
        if end >= len(text):
            break
        start = max(start + 1, end - overlap)


def make_chunks(pages: list[dict], size: int, overlap: int, source: str) -> list[dict]:
    chunks = []
    for page in pages:
        for text in _split_one(page["text"], size, overlap):
            chunks.append(
                {
                    "id": len(chunks),
                    "source": source,
                    "page": page["page"],
                    "text": text,
                }
            )
    return chunks


def _batches(items: list[str], batch_size: int = 10) -> Iterable[list[str]]:
    for i in range(0, len(items), batch_size):
        yield items[i : i + batch_size]


def embed_texts(client: OpenAI, model: str, texts: list[str]) -> np.ndarray:
    def embed_batch(batch: list[str]) -> list[list[float]]:
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                response = client.embeddings.create(model=model, input=batch)
                return [
                    item.embedding
                    for item in sorted(response.data, key=lambda value: value.index)
                ]
            except Exception as exc:
                last_error = exc
                if attempt < 2:
                    time.sleep(1 + attempt)
        if len(batch) > 1:
            midpoint = len(batch) // 2
            return embed_batch(batch[:midpoint]) + embed_batch(batch[midpoint:])
        assert last_error is not None
        raise last_error

    vectors: list[list[float]] = []
    for batch in _batches(texts):
        vectors.extend(embed_batch(batch))
    matrix = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.maximum(norms, 1e-12)


def build_index(pdf_path: Path, index_dir: Path, settings: Settings) -> dict:
    pdf_path = pdf_path.resolve()
    pages = extract_pdf(pdf_path)
    chunks = make_chunks(pages, settings.chunk_size, settings.chunk_overlap, pdf_path.name)
    vectors = embed_texts(settings.client(), settings.embedding_model, [x["text"] for x in chunks])

    index_dir.mkdir(parents=True, exist_ok=True)
    np.save(index_dir / "vectors.npy", vectors)
    manifest = {
        "pdf_path": str(pdf_path),
        "pdf_sha256": hashlib.sha256(pdf_path.read_bytes()).hexdigest(),
        "embedding_model": settings.embedding_model,
        "chunk_size": settings.chunk_size,
        "chunk_overlap": settings.chunk_overlap,
        "pages_with_text": len(pages),
        "chunks": chunks,
    }
    (index_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return manifest


def _format_parameter(item: dict) -> str:
    """Convert a specification or dimension object to searchable text."""
    name = item.get("parameter") or item.get("canonical_parameter") or "Parameter"
    if item.get("sub_parameter"):
        name = f"{name} - {item['sub_parameter']}"
    value = item.get("value", "")
    unit = item.get("unit") or ""
    suffix = f" {unit}" if unit else ""
    if item.get("tolerance"):
        suffix += f", tolerance {item['tolerance']}"
    if item.get("condition"):
        suffix += f", condition {item['condition']}"
    return f"{name}: {value}{suffix}"


def _extract_sensor_family(document: dict, json_path: Path) -> tuple[dict, list[dict]]:
    """Create searchable chunks from one normalized family document."""
    family = document.get("family") or {}
    models = document.get("models")
    if not isinstance(models, list) or not models:
        raise ValueError("JSON 中缺少非空的 models 数组。")

    chunks: list[dict] = []
    for model in models:
        model_id = str(model.get("model_id", ""))
        model_name = str(model.get("model_name", ""))
        aliases = [
            str(value).strip()
            for value in model.get("aliases", [])
            if str(value).strip()
        ]
        specifications = [_format_parameter(x) for x in model.get("model_specifications", [])]
        dimensions = [_format_parameter(x) for x in model.get("model_dimensions", [])]
        pins = [
            f"Pin {x.get('pin_number')}: {x.get('function', '')} - {x.get('description', '')}"
            for x in model.get("pin_assignment", [])
        ]
        variants = model.get("variants", [])
        variant_names = [
            f"{x.get('product_name', '')} (order code {x.get('order_code', '')})"
            for x in variants
        ]
        overview = "\n\n".join(
            [
                f"Product family: {family.get('name', '')}",
                f"Category: {family.get('category', '')}",
                f"Model name: {model_name}",
                "Aliases: " + ", ".join(aliases),
                f"Model ID: {model_id}",
                "Model specifications:\n" + "\n".join(specifications),
                "Model dimensions:\n" + "\n".join(dimensions),
                "Pin assignment:\n" + "\n".join(pins),
                "Available variants:\n" + "\n".join(variant_names),
            ]
        )
        chunks.append(
            {
                "id": len(chunks),
                "record_type": "model",
                "family_id": family.get("family_id", ""),
                "family_name": family.get("name", ""),
                "category": family.get("category", ""),
                "model_id": model_id,
                "model_name": model_name,
                "aliases": aliases,
                "variant_id": "",
                "order_code": "",
                "product_name": model_name,
                "source": json_path.name,
                "text": _clean_text(overview),
            }
        )

        for variant in variants:
            variant_aliases = [
                str(value).strip()
                for value in variant.get("aliases", [])
                if str(value).strip()
            ]
            all_aliases = list(dict.fromkeys(aliases + variant_aliases))
            variant_specs = [_format_parameter(x) for x in variant.get("variant_specifications", [])]
            variant_dimensions = [_format_parameter(x) for x in variant.get("variant_dimensions", [])]
            variant_text = "\n\n".join(
                [
                    f"Product family: {family.get('name', '')}",
                    f"Base model: {model_name}",
                    f"Product name: {variant.get('product_name', '')}",
                    "Aliases: " + ", ".join(all_aliases),
                    f"Variant ID: {variant.get('variant_id', '')}",
                    f"Order code: {variant.get('order_code', '')}",
                    "Common model specifications:\n" + "\n".join(specifications),
                    "Variant specifications:\n" + "\n".join(variant_specs),
                    "Dimensions:\n" + "\n".join(variant_dimensions or dimensions),
                    "Pin assignment:\n" + "\n".join(pins),
                ]
            )
            chunks.append(
                {
                    "id": len(chunks),
                    "record_type": "variant",
                    "family_id": family.get("family_id", ""),
                    "family_name": family.get("name", ""),
                    "category": family.get("category", ""),
                    "model_id": model_id,
                    "model_name": model_name,
                    "aliases": all_aliases,
                    "variant_id": str(variant.get("variant_id", "")),
                    "order_code": str(variant.get("order_code", "")),
                    "product_name": str(variant.get("product_name", "")),
                    "source": json_path.name,
                    "text": _clean_text(variant_text),
                }
            )

    # Keep products that intentionally have no approved parent model searchable
    # without inventing a model relationship or inheriting model-level facts.
    for product in document.get("unclassified_products") or []:
        specifications = [
            _format_parameter(x)
            for x in product.get("technical_specifications", [])
        ]
        dimensions = [
            _format_parameter(x) for x in product.get("dimensions", [])
        ]
        pins = [
            f"Pin {x.get('pin_number')}: {x.get('function', '')} - "
            f"{x.get('description', '')}"
            for x in product.get("pin_assignment", [])
        ]
        aliases = [
            str(value).strip()
            for value in (
                product.get("original_post_name"),
                product.get("secondary_reference"),
            )
            if str(value or "").strip()
        ]
        product_text = "\n\n".join(
            [
                f"Product family: {family.get('name', '')}",
                f"Category: {family.get('category', '')}",
                "Classification status: unclassified",
                f"Product name: {product.get('product_name', '')}",
                "Aliases: " + ", ".join(aliases),
                f"Variant ID: {product.get('variant_id', '')}",
                f"Order code: {product.get('order_code', '')}",
                "Technical specifications:\n" + "\n".join(specifications),
                "Dimensions:\n" + "\n".join(dimensions),
                "Pin assignment:\n" + "\n".join(pins),
                f"Reason: {product.get('reason', '')}",
                f"Reference: {product.get('reference', '')}",
            ]
        )
        chunks.append(
            {
                "id": len(chunks),
                "record_type": "unclassified_product",
                "classification_status": "unclassified",
                "classification_confidence": str(
                    product.get("classification_confidence", "")
                ),
                "family_id": family.get("family_id", ""),
                "family_name": family.get("name", ""),
                "category": family.get("category", ""),
                "model_id": "",
                "model_name": "",
                "aliases": aliases,
                "variant_id": str(product.get("variant_id", "")),
                "order_code": str(product.get("order_code", "")),
                "product_name": str(product.get("product_name", "")),
                "source": json_path.name,
                "text": _clean_text(product_text),
            }
        )
    return family, chunks


def extract_sensor_json_families(json_path: Path) -> tuple[list[dict], list[dict]]:
    """Extract all families from a single- or multi-family product JSON."""
    families, chunks = [], []
    for document in load_family_documents(json_path):
        family, family_chunks = _extract_sensor_family(document, json_path)
        families.append(family)
        chunks.extend(family_chunks)
    return families, chunks


def extract_sensor_json(json_path: Path) -> tuple[dict, list[dict]]:
    """Backward-compatible extractor for a single-family product JSON."""
    families, chunks = extract_sensor_json_families(json_path)
    if len(families) != 1:
        raise ValueError(
            f"{json_path.name} 包含 {len(families)} 个产品家族；"
            "请使用 extract_sensor_json_families()。"
        )
    return families[0], chunks


def extract_conductivity_json(json_path: Path) -> tuple[dict, list[dict]]:
    """Backward-compatible alias for the original conductivity JSON extractor."""
    return extract_sensor_json(json_path)


def extract_sensor_pdf(
    pdf_path: Path,
    size: int,
    overlap: int,
    category: str,
) -> list[dict]:
    """Convert a PDF into category-level knowledge chunks."""
    pages = extract_pdf(pdf_path)
    chunks: list[dict] = []
    for page in pages:
        for text in _split_one(page["text"], size, overlap):
            chunks.append(
                {
                    "id": len(chunks),
                    "record_type": "knowledge",
                    "knowledge_type": "category_general",
                    "family_id": "",
                    "family_name": "",
                    "category": category,
                    "model_id": "",
                    "model_name": "",
                    "variant_id": "",
                    "order_code": "",
                    "product_name": "",
                    "scope": "category",
                    "source": pdf_path.name,
                    "page": page["page"],
                    "text": text,
                }
            )
    return chunks


def extract_conductivity_pdf(
    pdf_path: Path,
    size: int,
    overlap: int,
) -> list[dict]:
    """Backward-compatible conductivity PDF extractor."""
    return extract_sensor_pdf(pdf_path, size, overlap, "conductivity_sensor")


def extract_sensor_knowledge_json(
    json_path: Path,
    expected_category: str | None = None,
) -> tuple[str, list[dict]]:
    """Load manually curated knowledge chunks with product-level applicability."""
    document = json.loads(json_path.read_text(encoding="utf-8-sig"))
    category = str(document.get("category", "")).strip()
    if not category:
        raise ValueError(f"{json_path.name} 缺少 category。")
    if expected_category and category != expected_category:
        raise ValueError(
            f"{json_path.name} 的 category 为 {category}，"
            f"但调用方要求 {expected_category}。"
        )
    raw_chunks = document.get("chunks")
    if not isinstance(raw_chunks, list) or not raw_chunks:
        raise ValueError(f"{json_path.name} 缺少非空的 chunks 数组。")

    chunks: list[dict] = []
    seen_chunk_ids: set[str] = set()
    source_document = str(document.get("source_document") or json_path.name)
    for raw in raw_chunks:
        chunk_id = str(raw.get("chunk_id", "")).strip()
        text = _clean_text(str(raw.get("text", "")))
        scope = str(raw.get("scope", "")).strip()
        if not chunk_id or not text or not scope:
            raise ValueError(
                f"{json_path.name} 中每个切片都必须包含 chunk_id、scope 和 text。"
            )
        if chunk_id in seen_chunk_ids:
            raise ValueError(f"{json_path.name} 中 chunk_id 重复：{chunk_id}")
        seen_chunk_ids.add(chunk_id)
        model_ids = [
            str(value).strip()
            for value in raw.get("model_ids", [])
            if str(value).strip()
        ]
        variant_ids = [
            str(value).strip()
            for value in raw.get("variant_ids", [])
            if str(value).strip()
        ]
        page_start = raw.get("page_start")
        page_end = raw.get("page_end", page_start)
        chunks.append(
            {
                "id": len(chunks),
                "chunk_id": chunk_id,
                "record_type": "knowledge",
                "knowledge_type": "annotated",
                "family_id": "",
                "family_name": "",
                "category": category,
                "model_id": "",
                "model_name": "",
                "model_ids": model_ids,
                "variant_id": "",
                "variant_ids": variant_ids,
                "order_code": "",
                "product_name": "",
                "scope": scope,
                "section_title": str(raw.get("section_title", "")).strip(),
                "applicability_conditions": list(
                    raw.get("applicability_conditions", [])
                ),
                "content_types": list(raw.get("content_types", [])),
                "source_product_names": list(raw.get("source_product_names", [])),
                "source": source_document,
                "annotation_source": json_path.name,
                "page": page_start,
                "page_start": page_start,
                "page_end": page_end,
                "text": text,
            }
        )
    return category, chunks


def build_sensor_index(
    json_paths: list[Path],
    knowledge_sources: list[tuple[Path, str]],
    index_dir: Path,
    settings: Settings,
) -> dict:
    """Build one index from product JSON and annotated knowledge JSON/PDF sources."""
    if not json_paths:
        raise ValueError("至少需要一个产品 JSON 数据源。")

    families: list[dict] = []
    product_chunks: list[dict] = []
    knowledge_chunks: list[dict] = []
    sources: list[dict] = []

    for source_path in json_paths:
        source_path = source_path.resolve()
        source_families, chunks = extract_sensor_json_families(source_path)
        families.extend(source_families)
        product_chunks.extend(chunks)
        sources.append(
            {
                "source_type": "product_json",
                "category": source_families[0].get("category", "") if len(source_families) == 1 else "",
                "categories": [family.get("category", "") for family in source_families],
                "source_path": str(source_path),
                "source_file": source_path.name,
                "source_relative_path": os.path.relpath(source_path, ROOT),
                "source_sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
            }
        )

    for source_path, category in knowledge_sources:
        source_path = source_path.resolve()
        if source_path.suffix.casefold() == ".json":
            actual_category, chunks = extract_sensor_knowledge_json(
                source_path,
                expected_category=category,
            )
            source_type = "annotated_knowledge_json"
        elif source_path.suffix.casefold() == ".pdf":
            actual_category = category
            chunks = extract_sensor_pdf(
                source_path,
                settings.chunk_size,
                settings.chunk_overlap,
                category,
            )
            source_type = "category_pdf"
        else:
            raise ValueError(
                f"不支持的知识资料格式：{source_path.name}；仅支持 .json 或 .pdf。"
            )
        knowledge_chunks.extend(chunks)
        sources.append(
            {
                "source_type": source_type,
                "category": actual_category,
                "source_path": str(source_path),
                "source_sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
            }
        )

    model_names_by_id = {
        str(item.get("model_id")): str(item.get("model_name"))
        for item in product_chunks
        if item.get("record_type") == "model" and item.get("model_id")
    }
    variant_names_by_id = {
        str(item.get("variant_id")): str(item.get("product_name"))
        for item in product_chunks
        if item.get("record_type") == "variant" and item.get("variant_id")
    }
    for item in knowledge_chunks:
        item["model_names"] = [
            model_names_by_id[model_id]
            for model_id in item.get("model_ids", [])
            if model_id in model_names_by_id
        ]
        item["product_names"] = [
            variant_names_by_id[variant_id]
            for variant_id in item.get("variant_ids", [])
            if variant_id in variant_names_by_id
        ]

    chunks = product_chunks + knowledge_chunks
    for chunk_id, chunk in enumerate(chunks):
        chunk["id"] = chunk_id

    vectors = embed_texts(settings.client(), settings.embedding_model, [x["text"] for x in chunks])
    index_dir.mkdir(parents=True, exist_ok=True)
    np.save(index_dir / "vectors.npy", vectors)
    manifest = {
        "source_type": "multi_sensor_combined",
        "built_at": datetime.now(timezone.utc).isoformat(),
        "embedding_dimension": int(vectors.shape[1]),
        "vector_count": int(len(vectors)),
        "sources": sources,
        "embedding_model": settings.embedding_model,
        "families": families,
        "family": families[0],  # Kept for compatibility with older consumers.
        "family_count": len(families),
        "model_count": len(
            {
                (x.get("category", ""), x["model_id"])
                for x in product_chunks
                if x.get("record_type") == "model" and x.get("model_id")
            }
        ),
        "variant_count": sum(x["record_type"] == "variant" for x in product_chunks),
        "unclassified_product_count": sum(
            x["record_type"] == "unclassified_product" for x in product_chunks
        ),
        "product_chunk_count": len(product_chunks),
        "knowledge_chunk_count": len(knowledge_chunks),
        "chunks": chunks,
    }
    (index_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return manifest


def build_conductivity_index(
    json_path: Path,
    index_dir: Path,
    settings: Settings,
    pdf_path: Path | None = None,
) -> dict:
    """Backward-compatible builder for the original single-family index."""
    knowledge_sources = (
        [(pdf_path, "conductivity_sensor")] if pdf_path is not None else []
    )
    return build_sensor_index(
        [json_path],
        knowledge_sources,
        index_dir,
        settings,
    )


def load_index(index_dir: Path) -> tuple[dict, np.ndarray]:
    manifest_path = index_dir / "manifest.json"
    vectors_path = index_dir / "vectors.npy"
    if not manifest_path.exists() or not vectors_path.exists():
        raise FileNotFoundError("知识库索引不存在，请先运行 ingest.py。")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    vectors = np.load(vectors_path)
    if len(manifest["chunks"]) != len(vectors):
        raise ValueError("索引元数据与向量数量不一致，请重新构建索引。")
    return manifest, vectors


def retrieve(
    question: str,
    manifest: dict,
    vectors: np.ndarray,
    settings: Settings,
    category: str | None = None,
) -> list[dict]:
    query = embed_texts(settings.client(), manifest["embedding_model"], [question])[0]
    scores = vectors @ query
    candidate_ids = np.arange(len(scores))
    if category:
        candidate_ids = np.array(
            [
                index
                for index, item in enumerate(manifest["chunks"])
                if item.get("category") == category
            ],
            dtype=int,
        )
    top_k = min(settings.top_k, len(candidate_ids))
    ids = candidate_ids[np.argsort(scores[candidate_ids])[::-1][:top_k]]
    return [{**manifest["chunks"][int(i)], "score": float(scores[int(i)])} for i in ids]


def answer(question: str, hits: list[dict], settings: Settings) -> str:
    context = "\n\n".join(
        f"[资料{i} | {x['source']} | 第{x['page']}页]\n{x['text']}"
        for i, x in enumerate(hits, start=1)
    )
    response = settings.client().chat.completions.create(
        model=settings.answer_model,
        temperature=0.1,
        messages=[
            {
                "role": "system",
                "content": (
                    "你是严谨的产品技术支持。只能依据给定资料回答；资料不足时明确说“资料中未找到”。"
                    "不要编造规格、型号或结论。回答使用中文，并在相关陈述末尾标注[资料N]。"
                ),
            },
            {"role": "user", "content": f"问题：{question}\n\n检索资料：\n{context}"},
        ],
    )
    return response.choices[0].message.content or "模型未返回文本。"
