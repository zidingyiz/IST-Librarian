"""Read generated ordinary-class lookup. No formula evaluation at query time."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOOKUP_PATH = ROOT / 'qwen_product_kb/data/temperature_accuracy_lookup.generated.json'
INPUTS = (
    'CSV/Family_Model.csv', 'CSV/product_model.csv', 'CSV/Product_variant.csv',
    'CSV/Technical_Specification.csv', 'CSV/Dimension.csv', 'CSV/pin_assignment.csv',
    'CSV/Document_Metadata.csv', 'CSV/document_Variant_relationship.csv',
    'CSV/Temperature_Accuracy_Standard.csv', 'MVP_sensor_product_knowledge.json',
    'qwen_product_kb/temperature_accuracy_canonical.py',
    'src/build_temperature_accuracy_lookup.py',
)


def input_hashes(root: Path = ROOT) -> dict[str, str]:
    return {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in INPUTS}


def source_fingerprint(hashes: dict) -> str:
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()


def load_lookup(path: Path = LOOKUP_PATH, root: Path = ROOT) -> dict:
    data = json.loads(path.read_text(encoding='utf-8'))
    expected = input_hashes(root)
    if data.get('source_hashes') != expected or data.get('source_fingerprint') != source_fingerprint(expected):
        raise ValueError('STALE_TEMPERATURE_ACCURACY_LOOKUP: rebuild from canonical sources')
    if data.get('build_version') != 'IST_SIMPLE_LOOKUP_BUILD_V1':
        raise ValueError('UNSUPPORTED_TEMPERATURE_ACCURACY_LOOKUP_VERSION')
    return data


def qualifying_records(products: list[dict], threshold: float, data: dict) -> list[dict]:
    """Existential match against stored minimum error, never a point guarantee."""
    return [dict(p, temperature_accuracy_lookup=data['variants'][p['variant_id']])
            for p in products if p.get('category') == 'temperature_sensor'
            and p.get('variant_id') in data['variants']
            and data['variants'][p['variant_id']]['eligible']
            and data['variants'][p['variant_id']]['effective_min_error_c'] <= threshold]
