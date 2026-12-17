"""Validate variant identity across canonical CSV, product JSON, and index.

Both model-classified variants and intentionally unclassified products are
catalog products.  The gate compares their union so that products without an
approved model or technical parameters are not mistaken for missing data.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CSV = ROOT / "CSV" / "Product_variant.csv"
DEFAULT_JSON = ROOT / "MVP_sensor_product_knowledge.json"
DEFAULT_MANIFEST = ROOT / "qwen_product_kb" / "data" / "conductivity_index" / "manifest.json"


def _required_id(value: object, source: str) -> str:
    variant_id = str(value or "").strip()
    if not variant_id:
        raise ValueError(f"{source} contains an empty variant ID")
    return variant_id


def csv_variant_ids(path: Path) -> set[str]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if "variant" not in (reader.fieldnames or []):
            raise ValueError(f"{path} is missing the 'variant' column")
        ids = [_required_id(row.get("variant"), str(path)) for row in reader]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path} contains duplicate variant IDs")
    return set(ids)


def json_variant_ids(path: Path) -> set[str]:
    document = json.loads(path.read_text(encoding="utf-8-sig"))
    ids: list[str] = []
    for family in document.get("families") or []:
        for model in family.get("models") or []:
            ids.extend(
                _required_id(item.get("variant_id"), str(path))
                for item in model.get("variants") or []
            )
        ids.extend(
            _required_id(item.get("variant_id"), str(path))
            for item in family.get("unclassified_products") or []
        )
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path} contains duplicate product variant IDs")
    return set(ids)


def index_variant_ids(path: Path) -> set[str]:
    manifest = json.loads(path.read_text(encoding="utf-8-sig"))
    product_types = {"variant", "unclassified_product"}
    ids = [
        _required_id(item.get("variant_id"), str(path))
        for item in manifest.get("chunks") or []
        if item.get("record_type") in product_types
    ]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path} contains duplicate product variant IDs")
    return set(ids)


def recorded_product_source_hash(path: Path) -> str:
    manifest = json.loads(path.read_text(encoding="utf-8-sig"))
    for source in manifest.get("sources") or []:
        if source.get("source_type") == "product_json":
            return str(source.get("source_sha256") or "").strip().lower()
    return ""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def validate(csv_path: Path, json_path: Path, manifest_path: Path) -> dict:
    csv_ids = csv_variant_ids(csv_path)
    json_ids = json_variant_ids(json_path)
    index_ids = index_variant_ids(manifest_path)
    recorded_hash = recorded_product_source_hash(manifest_path)
    actual_hash = sha256(json_path)
    result = {
        "csv_count": len(csv_ids),
        "json_count": len(json_ids),
        "index_count": len(index_ids),
        "missing_in_json": sorted(csv_ids - json_ids),
        "extra_in_json": sorted(json_ids - csv_ids),
        "missing_in_index": sorted(csv_ids - index_ids),
        "extra_in_index": sorted(index_ids - csv_ids),
        "manifest_source_sha256": recorded_hash,
        "json_sha256": actual_hash,
        "source_hash_matches": bool(recorded_hash) and recorded_hash == actual_hash,
    }
    result["pass"] = not any(
        result[key]
        for key in (
            "missing_in_json",
            "extra_in_json",
            "missing_in_index",
            "extra_in_index",
        )
    ) and result["source_hash_matches"]
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    args = parser.parse_args()
    result = validate(args.csv, args.json, args.manifest)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
