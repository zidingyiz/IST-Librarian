"""Build the combined multi-category sensor knowledge index."""

import argparse
from pathlib import Path

from kb import (
    CONDUCTIVITY_INDEX_DIR,
    DEFAULT_CONDUCTIVITY_CHUNKS,
    DEFAULT_FLOW_CHUNKS,
    DEFAULT_HUMIDITY_CHUNKS,
    DEFAULT_PRODUCT_JSON,
    DEFAULT_TEMP_CHUNKS,
    Settings,
    build_sensor_index,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="构建多类别传感器综合知识库")
    parser.add_argument(
        "--product-json",
        "--json",
        dest="product_json",
        type=Path,
        default=DEFAULT_PRODUCT_JSON,
        help="包含一个或多个产品 family 的统一产品目录 JSON",
    )
    parser.add_argument(
        "--conductivity-chunks",
        dest="conductivity_chunks",
        type=Path,
        default=DEFAULT_CONDUCTIVITY_CHUNKS,
    )
    parser.add_argument(
        "--temp-chunks",
        type=Path,
        default=DEFAULT_TEMP_CHUNKS,
    )
    parser.add_argument(
        "--flow-chunks",
        type=Path,
        default=DEFAULT_FLOW_CHUNKS,
    )
    parser.add_argument(
        "--humidity-chunks",
        type=Path,
        default=DEFAULT_HUMIDITY_CHUNKS,
    )
    parser.add_argument("--index-dir", type=Path, default=CONDUCTIVITY_INDEX_DIR)
    args = parser.parse_args()
    manifest = build_sensor_index(
        [args.product_json],
        [
            (args.conductivity_chunks, "conductivity_sensor"),
            (args.flow_chunks, "flow_sensor"),
            (args.temp_chunks, "temperature_sensor"),
            (args.humidity_chunks, "humidity_sensor"),
        ],
        args.index_dir,
        Settings.from_env(),
    )
    print(
        f"完成：{manifest['family_count']} 个产品族，"
        f"{manifest['model_count']} 个型号，"
        f"{manifest['variant_count']} 个产品变体，"
        f"{manifest['unclassified_product_count']} 个未分类产品，"
        f"{manifest['product_chunk_count']} 个产品知识块，"
        f"{manifest['knowledge_chunk_count']} 个人工知识块"
    )
    print(f"索引目录：{args.index_dir.resolve()}")


if __name__ == "__main__":
    main()
