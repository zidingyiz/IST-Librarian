"""Refresh source metadata only after byte-identical reconstructed chunk proof.

Embeddings are not rebuilt or edited. This is valid only if all product chunks
including text, identity, order and position match the existing manifest.
"""
import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'qwen_product_kb'))
from kb import extract_sensor_json_families


def stage(manifest_path, json_path, output):
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    _, chunks = extract_sensor_json_families(json_path)
    existing = [c for c in manifest['chunks'] if c.get('record_type') in {'model','variant','unclassified_product'}]
    assert len(existing) == len(chunks)
    for before, after in zip(existing, chunks):
        for key in after:
            if key == 'id':
                continue
            if before.get(key) != after[key]:
                raise ValueError(f'CHUNK_CHANGED_REEMBED_REQUIRED: {after.get("variant_id")} {key}')
    result = copy.deepcopy(manifest)
    for source in result['sources']:
        if source.get('source_type') == 'product_json':
            source.update(source_sha256=hashlib.sha256(json_path.read_bytes()).hexdigest(),
                          source_path=str(json_path.resolve()), source_file=json_path.name,
                          source_relative_path='../' + json_path.name)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(dict(product_chunks_checked=len(chunks), changed_product_chunks=0,
                          vector_changes=0, staged_manifest=str(output))))


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    stage(ROOT/'qwen_product_kb/data/conductivity_index/manifest.json', ROOT/'MVP_sensor_product_knowledge.json',args.output)
