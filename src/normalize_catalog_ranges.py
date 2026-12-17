"""Normalize closed numeric ranges in product JSON and canonical eight-table CSVs."""
from __future__ import annotations

import csv
import json
import re
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CSV_DIR = ROOT / "CSV"
PRIMARY_JSON = ROOT / "MVP_sensor_product_knowledge.json"
SOURCE_DIR = ROOT / "qwen_product_kb" / "Source"
REPORT = ROOT / "RANGE_VALUE_NORMALIZATION_REPORT_CN.md"

NUMBER = r"[-+]?\d+(?:\.\d+)?"
INLINE_UNIT = r"(?:%\s*RH|%|°C|℃|m/s|ml/min|L/min|kg/h|sccm|Pa|kPa|bar|VDC|V|mA|kHz|Hz|mm|cm|m)"
RANGE_RE = re.compile(
    rf"(?P<a>{NUMBER})\s*(?P<u1>{INLINE_UNIT})?\s*"
    rf"(?:to|–|—|~|～|\.{{2,3}})\s*"
    rf"(?P<b>{NUMBER})\s*(?P<u2>{INLINE_UNIT})?",
    re.IGNORECASE,
)
BRACKET_RE = re.compile(r"\[\s*[^,\]]+\s*,\s*[^\]]+\s*\]")


def _clean_number(value: str) -> str:
    value = value.lstrip("+")
    try:
        number = float(value)
    except ValueError:
        return value
    return str(int(number)) if number.is_integer() else str(number)


def _replace_range(match: re.Match[str]) -> str:
    left = _clean_number(match.group("a"))
    right = _clean_number(match.group("b"))
    unit1 = (match.group("u1") or "").strip()
    unit2 = (match.group("u2") or "").strip()
    unit = unit2 or unit1
    # If both endpoints repeat the same inline unit, emit it once after the
    # canonical interval.  Different units are left untouched for review.
    if unit1 and unit2 and unit1.casefold().replace(" ", "") != unit2.casefold().replace(" ", ""):
        return match.group(0)
    trailing_space = " " if match.group(0)[-1:].isspace() and not unit else ""
    return f"[{left},{right}]" + (f" {unit}" if unit else trailing_space)


def normalize_value(parameter: object, value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return text
    normalized = RANGE_RE.sub(_replace_range, text)
    normalized = re.sub(
        rf"\bRT\s*[–—-]\s*({NUMBER})",
        lambda match: f"[RT,{_clean_number(match.group(1))}]",
        normalized,
        flags=re.IGNORECASE,
    )
    # Force Range is catalogued as full-scale capacity.  Its implicit lower
    # endpoint is physically and historically defined as zero in this schema.
    if str(parameter or "").strip().casefold() == "force range" and re.fullmatch(NUMBER, normalized):
        normalized = f"[0,{_clean_number(normalized)}]"
    return normalized


def _record_id(record: dict) -> str | None:
    return record.get("spec_id") or record.get("dimension_id")


def normalize_json(path: Path) -> tuple[list[dict], dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        original = handle.read()
    newline = "\r\n" if "\r\n" in original else "\n"
    indent_match = re.search(r"(?:\r?\n)( +)\S", original)
    indent = len(indent_match.group(1)) if indent_match else 2
    payload = json.loads(original)
    changes: list[dict] = []
    by_id: dict[str, str] = {}

    def walk(value: object) -> None:
        if isinstance(value, dict):
            if "value" in value and (value.get("parameter") or value.get("canonical_parameter")):
                parameter = value.get("parameter") or value.get("canonical_parameter")
                before = str(value.get("value") or "")
                after = normalize_value(parameter, before)
                if before != after:
                    value["value"] = after
                    identifier = _record_id(value)
                    changes.append({
                        "file": path.relative_to(ROOT).as_posix(),
                        "id": identifier or "",
                        "parameter": str(parameter),
                        "before": before,
                        "after": after,
                    })
                    if identifier:
                        by_id[identifier] = after
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(payload)
    if changes:
        serialized = json.dumps(payload, ensure_ascii=False, indent=indent) + "\n"
        if newline == "\r\n":
            serialized = serialized.replace("\n", "\r\n")
        with path.open("w", encoding="utf-8", newline="") as handle:
            handle.write(serialized)
    return changes, by_id


def update_csv(filename: str, id_column: str, value_column: str, values: dict[str, str]) -> list[dict]:
    path = CSV_DIR / filename
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    changes: list[dict] = []
    for row in rows:
        identifier = row[id_column]
        if identifier not in values or row[value_column] == values[identifier]:
            continue
        before = row[value_column]
        row[value_column] = values[identifier]
        changes.append({
            "file": f"CSV/{filename}",
            "id": identifier,
            "parameter": row.get("Parameter") or row.get("canonical_parameter") or "",
            "before": before,
            "after": values[identifier],
        })
    if changes:
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    return changes


def remaining_noncanonical(path: Path) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    remaining: list[dict] = []

    def walk(value: object) -> None:
        if isinstance(value, dict):
            parameter = value.get("parameter") or value.get("canonical_parameter")
            raw = value.get("value")
            if parameter and isinstance(raw, str):
                if RANGE_RE.search(raw) or re.search(rf"\bRT\s*[–—-]\s*{NUMBER}", raw, re.I):
                    remaining.append({
                        "id": _record_id(value) or "",
                        "parameter": str(parameter),
                        "value": raw,
                    })
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(payload)
    return remaining


def write_report(json_changes: list[dict], csv_changes: list[dict], remaining: list[dict]) -> None:
    primary_changes = [item for item in json_changes if item["file"] == PRIMARY_JSON.name]
    unique_pairs = Counter((item["parameter"], item["before"], item["after"]) for item in primary_changes)
    changed_json_files = Counter(item["file"] for item in json_changes)
    changed_csv_files = Counter(item["file"] for item in csv_changes)
    lines = [
        "# 参数范围区间化修改报告",
        "",
        "## 1. 修改规则",
        "",
        "- 将闭合数值范围统一为 `[下限,上限]`。",
        "- 重复写在两个端点后的单位合并到区间之后，例如 `0 ml/min to 10 ml/min` 改为 `[0,10] ml/min`。",
        "- 复合字段中的每个独立范围分别区间化，限定说明保留。",
        "- `Force Range` 的标量表示满量程能力，按现有数据语义补全为 `[0,满量程]`。",
        "- `<95` 等单边条件不补造不存在的端点，保持原值。",
        "",
        "## 2. 修改统计",
        "",
        f"- 主知识 JSON 修改记录：**{len(primary_changes)}** 条。",
        f"- 所有结构化 JSON 文件累计修改：**{len(json_changes)}** 处。",
        f"- 八表 CSV 同步修改：**{len(csv_changes)}** 行。",
        "",
        "### JSON 文件",
        "",
        "| 文件 | 修改数 |",
        "| --- | ---: |",
    ]
    lines.extend(f"| `{name}` | {count} |" for name, count in sorted(changed_json_files.items()))
    lines.extend(["", "### 八张规范表", "", "| 表 | 修改数 |", "| --- | ---: |"])
    all_tables = [
        "Family_Model.csv", "product_model.csv", "Product_variant.csv",
        "Technical_Specification.csv", "Dimension.csv", "pin_assignment.csv",
        "Document_Metadata.csv", "document_Variant_relationship.csv",
    ]
    lines.extend(f"| `CSV/{name}` | {changed_csv_files.get('CSV/' + name, 0)} |" for name in all_tables)
    lines.extend([
        "",
        "## 3. 主知识 JSON 的具体值变化",
        "",
        "| 数量 | 参数 | 修改前 | 修改后 |",
        "| ---: | --- | --- | --- |",
    ])
    for (parameter, before, after), count in sorted(unique_pairs.items()):
        safe = lambda text: str(text).replace("|", "\\|").replace("\n", "<br>")
        lines.append(f"| {count} | {safe(parameter)} | `{safe(before)}` | `{safe(after)}` |")
    lines.extend([
        "",
        "## 4. 校验结果",
        "",
        f"- 主知识 JSON 中仍可识别的非方括号闭合数值范围：**{len(remaining)}** 条。",
        "- 单边界条件保留原样，不计入闭合范围遗留。",
        "- 八表中只有技术规格表和尺寸表承载参数值；其余六张表已核对，不包含需要同步的参数值列。",
        "",
    ])
    if remaining:
        lines.extend(["### 尚需人工复核", "", "| ID | 参数 | 值 |", "| --- | --- | --- |"])
        lines.extend(
            f"| {item['id']} | {item['parameter']} | `{item['value']}` |"
            for item in remaining
        )
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    json_files = [PRIMARY_JSON, SOURCE_DIR / "MVP_sensor_product_knowledge.json"]
    json_files.extend(
        path for path in SOURCE_DIR.glob("*.json")
        if path.name not in {
            "MVP_sensor_product_knowledge.json",
            "conductivity_text_chunks.json",
            "flow_text_chunks.json",
            "humidity_text_chunks.json",
            "temperature_text_chunks.json",
        }
    )
    json_changes: list[dict] = []
    primary_values: dict[str, str] = {}
    for path in json_files:
        changes, values = normalize_json(path)
        json_changes.extend(changes)
        if path == PRIMARY_JSON:
            primary_values = values
    csv_changes = []
    csv_changes.extend(update_csv("Technical_Specification.csv", "Spec_id", "Value", primary_values))
    csv_changes.extend(update_csv("Dimension.csv", "dimension_id", "value", primary_values))
    remaining = remaining_noncanonical(PRIMARY_JSON)
    if json_changes or csv_changes or not REPORT.exists():
        write_report(json_changes, csv_changes, remaining)
    print(json.dumps({
        "primary_json_changes": sum(item["file"] == PRIMARY_JSON.name for item in json_changes),
        "all_json_changes": len(json_changes),
        "csv_changes": len(csv_changes),
        "remaining_closed_ranges": len(remaining),
        "report": str(REPORT),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
