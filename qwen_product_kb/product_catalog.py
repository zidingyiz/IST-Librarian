"""Shared readers for single-family and multi-family product JSON catalogs."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent


@dataclass
class IdentityResolution:
    status: str = "none"
    query: str | None = None
    entity_type: str | None = None
    category: str | None = None
    value: str | None = None
    matches: list[dict] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)


def normalize_identity(value: object) -> str:
    """Normalize identity punctuation without changing the stored catalog value."""
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(value or "").casefold())


def _short_product_name(value: object) -> str:
    return re.split(r"\s+[–—-]\s+", str(value or "").strip(), maxsplit=1)[0]


def build_identity_catalog(manifest: dict) -> list[dict]:
    """Build product/model/order-code aliases directly from the complete JSON."""
    entries: list[dict] = []
    for path in product_source_paths(manifest):
        for document in load_family_documents(path):
            family = document.get("family") or {}
            category = family.get("category")
            for model in document.get("models") or []:
                model_name = str(model.get("model_name") or "").strip()
                variants = list(model.get("variants") or [])
                if model_name:
                    entries.append(
                        {
                            "entity_type": "model_name",
                            "category": category,
                            "value": model_name,
                            "model_name": model_name,
                            "aliases": [model_name],
                            "products": [
                                str(item.get("product_name") or "").strip()
                                for item in variants
                                if item.get("product_name")
                            ],
                        }
                    )
                for variant in variants:
                    product_name = str(variant.get("product_name") or "").strip()
                    order_code = str(variant.get("order_code") or "").strip()
                    if product_name:
                        aliases = [product_name, _short_product_name(product_name)]
                        entries.append(
                            {
                                "entity_type": "product_name",
                                "category": category,
                                "value": product_name,
                                "model_name": model_name,
                                "aliases": list(dict.fromkeys(x for x in aliases if x)),
                                "products": [product_name],
                            }
                        )
                    if order_code:
                        entries.append(
                            {
                                "entity_type": "order_code",
                                "category": category,
                                "value": order_code,
                                "model_name": model_name,
                                "aliases": [order_code],
                                "products": [product_name] if product_name else [],
                            }
                        )
            for product in document.get("unclassified_products") or []:
                product_name = str(product.get("product_name") or "").strip()
                order_code = str(product.get("order_code") or "").strip()
                if product_name:
                    aliases = [product_name, _short_product_name(product_name)]
                    entries.append(
                        {
                            "entity_type": "product_name",
                            "category": category,
                            "value": product_name,
                            "model_name": "",
                            "aliases": list(dict.fromkeys(x for x in aliases if x)),
                            "products": [product_name],
                        }
                    )
                if order_code:
                    entries.append(
                        {
                            "entity_type": "order_code",
                            "category": category,
                            "value": order_code,
                            "model_name": "",
                            "aliases": [order_code],
                            "products": [product_name] if product_name else [],
                        }
                    )
    return entries


def _identity_tokens(question: str, catalog: list[dict]) -> list[str]:
    """Find only identities that are already present in the product catalog."""
    normalized_question = normalize_identity(question)
    found: list[str] = []
    known_aliases = sorted(
        {
            alias
            for entry in catalog
            for alias in entry["aliases"]
            if len(normalize_identity(alias)) >= 4
        },
        key=lambda value: len(normalize_identity(value)),
        reverse=True,
    )
    for alias in known_aliases:
        if normalize_identity(alias) in normalized_question:
            found.append(alias)
            break
    if found:
        return found
    # Short catalog identifiers such as K5 or IV4 are valid, but require an
    # explicit product-query context and ASCII token boundaries to avoid
    # matching ordinary text or a substring of a longer identifier.
    if re.search(
        r"型号|产品|传感器|订货|参数|规格|优势|优点|卖点|亮点|特点|特色|强项|咨询|了解",
        question,
        re.I,
    ):
        short_aliases = sorted(
            {
                alias
                for entry in catalog
                for alias in entry["aliases"]
                if 2 <= len(normalize_identity(alias)) < 4
            },
            key=lambda value: len(value),
            reverse=True,
        )
        for alias in short_aliases:
            if re.search(
                rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])",
                question,
                re.I,
            ):
                return [alias]
    return []


def resolve_product_identity(question: str, manifest: dict) -> IdentityResolution:
    catalog = build_identity_catalog(manifest)
    tokens = _identity_tokens(question, catalog)
    if not tokens:
        return IdentityResolution()
    token = tokens[0]
    normalized = normalize_identity(token)
    matches = [
        entry
        for entry in catalog
        if any(normalize_identity(alias) == normalized for alias in entry["aliases"])
    ]
    if matches:
        # A product with the same name as its model is the most specific identity.
        product_matches = [item for item in matches if item["entity_type"] == "product_name"]
        chosen = product_matches or matches
        # Prefer an identity whose stored value is the user's exact token over
        # another record that matched only through a generated short alias.
        exact_values = [
            item for item in chosen if normalize_identity(item["value"]) == normalized
        ]
        if exact_values:
            chosen = exact_values
        unique = {
            (item["entity_type"], item["category"], item["value"]): item
            for item in chosen
        }
        chosen = list(unique.values())
        if len(chosen) == 1:
            item = chosen[0]
            return IdentityResolution(
                status="exact",
                query=token,
                entity_type=item["entity_type"],
                category=item["category"],
                value=item["value"],
                matches=chosen,
            )
        return IdentityResolution(status="ambiguous", query=token, matches=chosen)

    return IdentityResolution()


def _unconsumed_identity_candidates(
    question: str,
    consumed_evidence: list[str] | None = None,
) -> list[str]:
    """Return product-shaped text that was not used by parameter parsing."""
    candidates = re.findall(
        r"(?<![A-Za-z0-9])(?:"
        r"[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+){2,}"
        r"|(?=[A-Za-z0-9]*[A-Za-z])(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{4,}"
        r")(?![A-Za-z0-9])",
        question,
    )
    consumed = [normalize_identity(item) for item in consumed_evidence or [] if item]
    return list(
        dict.fromkeys(
            candidate
            for candidate in candidates
            if not any(
                normalize_identity(candidate) in evidence
                for evidence in consumed
            )
        )
    )


def resolve_similar_product_identity(
    question: str,
    manifest: dict,
    consumed_evidence: list[str] | None = None,
) -> IdentityResolution:
    """Suggest catalog identities only after parameter evidence has been consumed."""
    catalog = build_identity_catalog(manifest)
    candidates = _unconsumed_identity_candidates(question, consumed_evidence)
    if not candidates:
        return IdentityResolution()

    best_token = None
    best_suggestions: list[str] = []
    best_score = 0.0
    for token in candidates:
        normalized = normalize_identity(token)
        scored: dict[str, float] = {}
        token_best = 0.0
        for entry in catalog:
            for alias in entry["aliases"]:
                candidate = normalize_identity(alias)
                if not candidate or candidate.isdigit():
                    continue
                score = SequenceMatcher(None, normalized, candidate).ratio()
                label = _short_product_name(alias)
                scored[label] = max(scored.get(label, 0.0), score)
                token_best = max(token_best, score)
        suggestions = [
            label
            for label, score in sorted(
                scored.items(), key=lambda item: item[1], reverse=True
            )
            if score >= 0.6
        ][:3]
        if suggestions and token_best > best_score:
            best_token = token
            best_suggestions = suggestions
            best_score = token_best

    if best_token is None:
        return IdentityResolution()
    return IdentityResolution(
        status="similar",
        query=best_token,
        suggestions=best_suggestions,
    )


def iter_family_documents(document: dict) -> Iterator[dict]:
    raw_families = document.get("families")
    if isinstance(raw_families, list):
        for raw in raw_families:
            if not isinstance(raw, dict):
                continue
            yield {
                "family": {
                    key: value
                    for key, value in raw.items()
                    if key not in {"models", "unclassified_products"}
                },
                "models": list(raw.get("models") or []),
                "unclassified_products": list(raw.get("unclassified_products") or []),
            }
        return
    yield {
        "family": document.get("family") or {},
        "models": list(document.get("models") or []),
        "unclassified_products": list(document.get("unclassified_products") or []),
    }


def load_family_documents(path: Path, expected_sha256: str | None = None) -> list[dict]:
    contents = path.read_bytes()
    if expected_sha256 and hashlib.sha256(contents).hexdigest() != expected_sha256:
        raise ValueError(f"Catalog source fingerprint differs: {path.name}")
    families = list(iter_family_documents(json.loads(contents.decode("utf-8-sig"))))
    if not families:
        raise ValueError(f"{path.name} 中没有可用的产品家族。")
    return families


def product_source_paths(manifest: dict) -> list[Path]:
    paths, seen = [], set()
    for source in manifest.get("sources", []):
        if source.get("source_type") != "product_json":
            continue
        recorded = Path(str(source.get("source_path") or ""))
        filename = str(source.get("source_file") or recorded.name).strip()
        relative = str(source.get("source_relative_path") or "").strip()
        candidates = [PROJECT_ROOT / relative] if relative else []
        candidates.append(recorded)
        if filename:
            candidates.append(PROJECT_ROOT / "Source" / filename)
        path = next((candidate for candidate in candidates if candidate.is_file()), None)
        if path is None:
            continue
        path = path.resolve()
        key = str(path).casefold()
        if key not in seen:
            seen.add(key)
            paths.append(path)
    return paths


def available_categories(manifest: dict) -> list[str]:
    return sorted(
        {
            str(family.get("category"))
            for family in manifest.get("families", [])
            if family.get("category")
        }
    )
