"""Offline build of four-class temperature accuracy data; no embeddings or API."""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'qwen_product_kb'))
from temperature_accuracy_canonical import CLASSES, material_scope, normalize_accuracy
from temperature_accuracy_lookup import INPUTS, LOOKUP_PATH, input_hashes, source_fingerprint


def interval(value: object) -> tuple[Decimal, Decimal] | None:
    """Only canonical closed interval syntax is accepted, never guess numbers."""
    match = re.fullmatch(r'\[\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)\s*\]', str(value or ''))
    if not match:
        return None
    lo, hi = map(Decimal, match.groups())
    return (lo, hi) if lo <= hi else None


def error_bounds(lo: Decimal, hi: Decimal, a: Decimal, b: Decimal) -> tuple[float, float]:
    """Build-time only. Minimum of |T| is zero when interval crosses zero."""
    nearest = Decimal(0) if lo <= 0 <= hi else min(abs(lo), abs(hi))
    farthest = max(abs(lo), abs(hi))
    return float(a + b * nearest), float(a + b * farthest)


def load_rules(path: Path) -> dict:
    with path.open(encoding='utf-8-sig', newline='') as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 4 and {r['rule_code'] for r in rows} == set(CLASSES)
    for r in rows:
        assert r['rule_set_id'] == 'IST_DEFAULT_RULESET_V1'
        assert r['ist_class'] == CLASSES[r['rule_code']]
        assert r['material_scope'] == 'PLATINUM' and r['standard_namespace'] == 'IEC_60751'
        assert r['formula_kind'] == 'A_PLUS_B_ABS_T'
        assert Decimal(r['temp_min_c']) <= Decimal(r['temp_max_c'])
        assert Decimal(r['formula_a_c']) > 0 and Decimal(r['formula_b_c_per_c']) > 0
    return {r['rule_code']: r for r in rows}


def build_variant(model: dict, variant: dict, rules: dict) -> dict:
    ms = model.get('model_specifications') or []
    vs = variant.get('variant_specifications') or variant.get('technical_specifications') or []
    material = material_scope(ms, vs)
    classes = [s for s in vs if str(s.get('parameter') or '').casefold() == 'tolerance class']
    canonical = [normalize_accuracy(s.get('value') or '', material) for s in classes]
    record = dict(variant_id=variant['variant_id'], model_id=model.get('model_id'),
                  order_code=variant.get('order_code'), eligible=False, excluded_reason=None,
                  material_scope=material, canonical_accuracy=canonical,
                  source_spec_ids=sorted({s['spec_id'] for s in classes}),
                  source_document_ids=sorted({s['source_document_id'] for s in classes if s.get('source_document_id')}))

    def excluded(reason):
        record['excluded_reason'] = reason
        return record

    if any(c.get('excluded_reason') == 'BLOCKED_NAMESPACE_CONFLICT' for c in canonical):
        return excluded('BLOCKED_NAMESPACE_CONFLICT')
    if material != 'PLATINUM':
        return excluded('MATERIAL_NOT_PLATINUM')
    # Explicit curve namespaces at either grain block accidental joins.
    if any(re.search(r'\bGOST\b', str(s.get('value') or ''), re.I)
           for s in ms + vs if str(s.get('parameter') or '').casefold() in
           {'characteristics curve', 'tolerance class', 'tolerance class availability', 'temperature coefficient'}):
        return excluded('OTHER_STANDARD_GOST')
    if not canonical:
        return excluded('NO_DIRECT_VARIANT_CLASS')
    if any(c['accuracy_kind'] != 'STANDARD_CLASS' or c['excluded_reason'] for c in canonical):
        return excluded(next((c['excluded_reason'] for c in canonical if c['excluded_reason']), 'AMBIGUOUS_CLASS'))
    codes = {c['iec_rule_code'] for c in canonical}
    editions = {c['standard_edition'] for c in canonical} - {'UNSPECIFIED'}
    if len(codes) != 1 or len(editions) > 1:
        return excluded('MULTIPLE_CLASSES_OR_EDITIONS')
    # Any fixed/class mixed segment or conditional class is outside this MVP.
    if any(s.get('parameter', '').casefold() in {'accuracy', 'accuracy class'} for s in vs):
        return excluded('MIXED_ACCURACY_SYSTEM')
    if any(re.search(r'\d\s*°\s*C\s+to|\[|upon|config|conditional', str(s.get('sub_parameter') or ''), re.I) for s in classes):
        return excluded('CONDITIONAL_OR_MULTI_SEGMENT_CLASS')
    code = next(iter(codes)); rule = rules[code]
    record.update(iec_rule_code=code, ist_class=rule['ist_class'], standard_namespace='IEC_60751',
                  standard_edition=next(iter(editions), 'UNSPECIFIED'), rule_set_id=rule['rule_set_id'])
    operating = [s for s in vs if s.get('parameter', '').casefold() == 'operating temperature range']
    if not operating:
        operating = [s for s in ms if s.get('parameter', '').casefold() == 'operating temperature range']
    ranges = {interval(s.get('value')) for s in operating}
    if len(ranges) != 1 or None in ranges or not ranges:
        return excluded('MISSING_OR_CONFLICTING_OPERATING_RANGE')
    op_lo, op_hi = next(iter(ranges))
    validity = [s for s in vs if s.get('parameter', '').casefold() in {'accuracy validity range', 'tolerance validity range'}]
    # Model validity cannot silently become a per-variant guarantee.
    if not validity and any(s.get('parameter', '').casefold() in {'accuracy validity range', 'tolerance validity range'} for s in ms):
        return excluded('MODEL_VALIDITY_BINDING_REQUIRES_REVIEW')
    if len(validity) > 1:
        return excluded('MULTIPLE_VALIDITY_SEGMENTS')
    base_lo, base_hi = Decimal(rule['temp_min_c']), Decimal(rule['temp_max_c'])
    if validity:
        valid_range = interval(validity[0].get('value'))
        if valid_range is None:
            return excluded('INVALID_MANUFACTURER_VALIDITY_RANGE')
        base_lo, base_hi = max(base_lo, valid_range[0]), min(base_hi, valid_range[1])
    lo, hi = max(base_lo, op_lo), min(base_hi, op_hi)
    if lo > hi:
        return excluded('EMPTY_EFFECTIVE_RANGE')
    min_error, max_error = error_bounds(lo, hi, Decimal(rule['formula_a_c']), Decimal(rule['formula_b_c_per_c']))
    sources = classes + operating + validity
    record.update(eligible=True, operating_temp_min_c=float(op_lo), operating_temp_max_c=float(op_hi),
                  effective_temp_min_c=float(lo), effective_temp_max_c=float(hi),
                  standard_temp_min_c=float(rule['temp_min_c']), standard_temp_max_c=float(rule['temp_max_c']),
                  effective_min_error_c=min_error, effective_max_error_c=max_error,
                  formula_display=rule['formula_display'], rule_revision=rule['rule_revision'],
                  range_basis='MANUFACTURER_EXPLICIT' if validity else 'STANDARD_DEFAULT',
                  accuracy_basis='STANDARD_CLASS_LOOKUP',
                  source_spec_ids=sorted({s['spec_id'] for s in sources}),
                  source_document_ids=sorted({s['source_document_id'] for s in sources if s.get('source_document_id')}))
    return record


def build(root: Path = ROOT) -> dict:
    rules = load_rules(root / 'CSV/Temperature_Accuracy_Standard.csv')
    document = json.loads((root / 'MVP_sensor_product_knowledge.json').read_text(encoding='utf-8-sig'))
    records = []
    for family in document['families']:
        if family.get('category') != 'temperature_sensor':
            continue
        for model in family['models']:
            records.extend(build_variant(model, variant, rules) for variant in model['variants'])
        records.extend(build_variant({}, v, rules) for v in family.get('unclassified_products', []))
    assert len(records) == len({r['variant_id'] for r in records})
    hashes = input_hashes(root)
    return dict(build_version='IST_SIMPLE_LOOKUP_BUILD_V1', rule_set_id='IST_DEFAULT_RULESET_V1',
                source_hashes=hashes, source_fingerprint=source_fingerprint(hashes),
                rules=rules, variants={r['variant_id']: r for r in sorted(records, key=lambda x: x['variant_id'])})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=LOOKUP_PATH)
    args = parser.parse_args()
    data = build()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    print(json.dumps(dict(variants=len(data['variants']), eligible=sum(r['eligible'] for r in data['variants'].values()), source_fingerprint=data['source_fingerprint'])))


if __name__ == '__main__':
    main()
