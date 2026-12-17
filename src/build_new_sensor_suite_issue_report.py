"""Extract non-passing cases from the new sensor query suite report data."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path


def compact_state(state: dict) -> dict:
    return {
        "category": state.get("category"),
        "structured_facets": state.get("structured_facets") or {},
        "filters": state.get("filters") or [],
        "filter_groups": state.get("filter_groups") or [],
        "select_fields": state.get("select_fields") or [],
        "sort": state.get("sort") or [],
        "scenario": state.get("scenario"),
        "limit": state.get("limit"),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    payload = json.loads(args.input.read_text(encoding="utf-8"))
    problems = [
        record
        for record in payload["records"]
        if record.get("manual_evaluation", {}).get("status") in {"PARTIAL", "FAIL"}
    ]
    counts = Counter(record["manual_evaluation"]["status"] for record in problems)

    lines = [
        "# 新版工业传感器题库问题项报告",
        "",
        f"> 来源：`{args.input.as_posix()}`  ",
        f"> 测试执行时间：{payload.get('generated_at', '-')}  ",
        "> 收录范围：人工复核为 PARTIAL 或 FAIL 的问答；PASS 项不在本报告重复列出。",
        "",
        "## 1. 问题概况",
        "",
        f"- 问题项总数：**{len(problems)}**",
        f"- 未通过：**{counts['FAIL']}**",
        f"- 部分通过：**{counts['PARTIAL']}**",
        "- 运行崩溃：**0**",
        "",
        "### 1.1 按原因归类",
        "",
        "| 原因 | 涉及题目 | 影响 |",
        "|---|---|---|",
        "| 产品形态 subcategory 漏识别或残留冲突 | S03、S15、C-1～C-4 | 候选混入错误形态，或整段会话无结果 |",
        "| 区间只保留一个端点 | S17、S21 | 当前数据可能碰巧正确，但条件不完整 |",
        "| 区间上限语义执行错误 | S08 | 合理条件被判成无结果 |",
        "| 明确数值条件完全遗漏 | S04 | 返回整个类别，混入明显不合格产品 |",
        "| 定性排序被猜成硬阈值 | S05 | 候选被无依据地缩窄 |",
        "| 相对选择未写回产品身份 | B-4、B-5 | 后续“这个产品”依赖排序和 limit，状态不稳 |",
        "| 测量介质遗漏 | S05、F-1、F-2 | 初始候选范围偏宽 |",
        "| 空字符串筛选条件 | S19 | 结果正确带有偶然性，条件不可审计 |",
        "",
        "## 2. 问题项索引",
        "",
        "| 题号 | 结论 | 类别 | 候选数 | 评估摘要 |",
        "|---|---|---|---:|---|",
    ]
    for record in problems:
        review = record["manual_evaluation"]
        note = review["note"].replace("|", "\\|").replace("\n", " ")
        lines.append(
            f"| {record['case_id']} | {review['status']} | "
            f"`{record.get('state', {}).get('category', '-')}` | "
            f"{record.get('product_count', '-')} | {note} |"
        )

    lines.extend(["", "## 3. 各问题完整记录", ""])
    for record in problems:
        review = record["manual_evaluation"]
        lines.extend(
            [
                f"### {record['case_id']} · {review['status']}",
                "",
                f"**所属测试组**：`{record.get('group', '-')}`，第 {record.get('turn', '-')} 轮",
                "",
                f"**用户问题**：{record.get('question', '-')}",
                "",
                f"**问题说明**：{review['note']}",
                "",
                f"**候选数量**：{record.get('product_count', '-')}",
                "",
                "**实际查询状态**：",
                "",
                "```json",
                json.dumps(compact_state(record.get("state") or {}), ensure_ascii=False, indent=2),
                "```",
                "",
                "**前十候选**：",
                "",
            ]
        )
        products = record.get("top_products") or []
        if products:
            lines.extend(["| 产品名 | 订货号 |", "|---|---|"])
            lines.extend(
                f"| {p.get('product_name') or '-'} | {p.get('order_code') or '-'} |"
                for p in products
            )
        else:
            lines.append("无候选。")
        lines.extend(
            [
                "",
                "**系统实际回答**：",
                "",
                record.get("answer") or f"运行错误：{record.get('error')}",
                "",
            ]
        )

    lines.extend(
        [
            "## 4. 建议处理顺序",
            "",
            "1. **先修产品形态**：保证元件、模块、评估套件稳定进入 subcategory，切换形态时清除旧形态条件。",
            "2. **再修数值完整性**：保留范围两端，并支持“上限不低于”“范围包含某点”等明确语义。",
            "3. **修正状态写回**：选择排序第一款时写入该产品订货号，后续指代才能稳定。",
            "4. **收紧条件质量**：拒绝空字符串条件；定性最高、最低、最快只排序，不擅自添加阈值。",
            "5. **补全介质表达**：覆盖“气体流量传感器”“液体流量模块”等组合说法。",
            "",
        ]
    )
    args.output.write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"problems": len(problems), "counts": counts, "output": str(args.output)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
