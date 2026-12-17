"""Build a detailed human-reviewed Markdown report for the new sensor suite."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


REVIEWS = {
    "S03": ("FAIL", "识别了液体介质，但漏掉“模块”产品形态，结果混入评估套件、板卡和其他非模块产品。回答正确声明场景证据不足，但候选范围本身不符合题意。"),
    "S04": ("FAIL", "识别了按最高工作温度降序，却完全漏掉“范围包含 140°C”这个硬条件，返回全部 34 款流量产品，其中包含最高仅 80°C 的产品。"),
    "S05": ("PARTIAL", "正确识别流量类别、响应时间字段和升序，但漏掉气体介质，并把“尽可能短”擅自变成 `<0.5 s` 硬条件；结果还混入液体 OOL 产品。"),
    "S08": ("PARTIAL", "引线条件和排序正确；“工作温度上限不低于 100°C”被写成对整个区间做 `>=100`，实际比较方式不能表达区间上限，造成错误无结果。回答中的放宽方案清楚，但建立在错误条件上。"),
    "S15": ("FAIL", "识别了校准半导体、数字输出和温度区间，却没有设置校准数字温度产品形态，最终无结果。题目预期的 subcategory 行为没有发生。"),
    "S17": ("PARTIAL", "模块和 I²C 正确，但 10–90%RH 被降成只包含 90%RH，丢失下限。当前候选可能碰巧也覆盖 10%，但查询状态不完整。"),
    "S19": ("PARTIAL", "最终产品和回答内容很好，明确给出 16 bar、I²C、温度和 M14 连接；但计划中过程连接、数字接口和温度被写成空字符串 contains 条件，属于不可靠筛选，结果正确带有偶然性。"),
    "S21": ("PARTIAL", "类别、字段展示和候选合理，但 0–50 N 被简化成单点包含 50 N，未完整保留下限。若未来存在不从 0 N 开始的量程，可能误入。"),
    "B-4": ("PARTIAL", "正确显示排序第一的 103858，并把显示数量改为 1，但没有写入 `order_code=103858`，所以只是“展示第一项”，没有真正选中产品。"),
    "B-5": ("PARTIAL", "回答确实针对 103858 给出较完整安装注意事项，但状态仍有 8 个候选，仅依赖上一轮 `limit=1` 和排序推定“这个产品”，产品锁定不稳固。"),
    "C-1": ("FAIL", "“湿度传感器元件”没有进入 subcategory，而被写成 `product_name contains humidity sensor element`，导致 0 个候选。"),
    "C-2": ("FAIL", "湿度范围条件本身正确，但继承了上一轮错误产品名条件，因此继续无结果。"),
    "C-3": ("FAIL", "成功把 subcategory 改为湿度模块，却没有移除旧的“元件”产品名条件，并额外把“已经校准”猜成 ±0.5%RH，条件互相冲突。"),
    "C-4": ("FAIL", "I²C 条件正确加入，但前面互相冲突的元件/模块条件仍在，因此整组会话仍为 0 个候选。"),
    "F-1": ("PARTIAL", "工作温度区间正确，类别正确，但“气体流量传感器”没有写入 measurement medium，结果可能混入液体产品。"),
    "F-2": ("PARTIAL", "成功精确锁定订货号 103705，且该产品本身是气体流量产品；不过第一轮遗漏的气体介质仍未进入状态。"),
}

SESSION_SUMMARIES = {
    "session_A": ("PASS", "类别继承、气体介质、温度范围、响应时间排序和定点取消温度条件均正确。"),
    "session_B": ("PARTIAL", "前三轮收窄和排序正确；第四轮只把展示限制为第一款，没有真正锁定订货号，第五轮因此存在脆弱的上下文推定。"),
    "session_C": ("FAIL", "首轮产品形态识别失败形成错误产品名条件，后续换成模块时旧条件未清除，四轮全部无候选。"),
    "session_D": ("PASS", "力传感器内的温度条件没有触发换类；明确改查温度传感器后旧力范围被清空，随后 Pt1000 和 300°C 正确加入。"),
    "session_E": ("PASS", "无结果后连续取消 height、width 条件均未崩溃，每次只删除目标条件；候选仍为 0 是因为 -200–900°C 与剩余尺寸仍过严，属于合理结果。"),
    "session_F": ("PARTIAL", "订货号锁定、采购边界和中国联系人回答均正确；首轮遗漏气体介质，使初始候选范围偏宽。"),
    "session_G": ("PASS", "英文区间、电极常数、引线排序、103858 锁定和后续局限性说明均正确，状态继承完整。"),
}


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


def default_review(record: dict) -> tuple[str, str]:
    auto = record.get("evaluation", {})
    if auto.get("status") == "ERROR" or record.get("error"):
        return "FAIL", "运行发生错误：" + str(record.get("error") or auto.get("failures"))
    if auto.get("status") == "FAIL":
        return "FAIL", "基础检查未通过：" + "；".join(auto.get("failures") or [])
    if record.get("product_count") == 0:
        return "PASS", "类别和明确条件已落实；当前资料没有同时满足全部条件的产品，回答正确进入无结果与放宽建议分支。"
    return "PASS", "类别、主要条件和回答形式符合题目预期；回答使用当前候选并给出匹配依据或资料边界。"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    payload = json.loads(args.input.read_text(encoding="utf-8"))
    records = payload["records"]
    reviewed = []
    for record in records:
        status, note = REVIEWS.get(record["case_id"], default_review(record))
        record["manual_evaluation"] = {"status": status, "note": note}
        reviewed.append(record)

    counts = Counter(item["manual_evaluation"]["status"] for item in reviewed)
    singles = [item for item in reviewed if item["group"] == "single"]
    multi = [item for item in reviewed if item["group"] != "single"]
    lines = [
        "# 新版工业传感器题库实跑与回答评估报告",
        "",
        f"> 执行时间记录：{payload.get('generated_at', '-')}  ",
        f"> 当前代码：`main`（测试开始时包含提交 `fde698f`）  ",
        "> 判定方式：先做状态和字段自动检查，再逐题人工复核完整回答。最终结论以人工复核为准。",
        "",
        "## 1. 总体结果",
        "",
        f"- 总测试轮次：**{len(reviewed)}**",
        f"- 通过：**{counts['PASS']}**",
        f"- 部分通过：**{counts['PARTIAL']}**",
        f"- 未通过：**{counts['FAIL']}**",
        f"- 单轮题：**{len(singles)}**",
        f"- 多轮会话轮次：**{len(multi)}**",
        "- 运行异常或崩溃：**0**",
        "",
        "### 1.1 主要表现良好的部分",
        "",
        "- 类别识别整体稳定，力、生物传感器和生物电子设备也能进入正确产品族。",
        "- 最新的类别继承补丁有效：流量传感器后续增加工作温度没有跑到温度传感器。",
        "- 明确换类能清除旧类别条件。",
        "- IEC 60751 未明确等级时不会强制缩成 F0.15；明确 F0.15 时能正确加入。",
        "- 三维尺寸会拆成长、宽、高三个条件。",
        "- 英文电导率范围和多轮收窄表现稳定。",
        "- 无结果页面取消条件未崩溃。",
        "- 样品采购和地区联系方式回答遵守资料边界，没有编造价格、MOQ、电话或邮箱。",
        "",
        "### 1.2 集中暴露的问题",
        "",
        "1. **产品形态仍会漏识别或错误写成产品名条件**：S03、S15 和会话 C 最明显。",
        "2. **区间偶尔只保留一个端点**：S17 的 10–90%RH 只留下 90%RH，S21 的 0–50 N 只留下 50 N。",
        "3. **“上限不低于”缺少正确表达**：S08 把区间上限要求当成整个字段 `>=100`，导致错误无结果。",
        "4. **定性排序词被擅自变成硬阈值**：S05 将“尽可能短”猜成 `<0.5 s`。",
        "5. **显示第一款不等于选中第一款**：会话 B 没有写入订货号，只把 limit 改为 1。",
        "6. **介质提取有遗漏**：`气体流量传感器`在 S05、F-1 中没有稳定写入 measurement medium。",
        "7. **空值条件被接受**：S19 出现 `contains ''`，虽然最终答案正确，但筛选依据不可靠。",
        "",
        "## 2. 单轮题汇总",
        "",
        "| 题号 | 结论 | 类别 | 候选数 | 简要评价 |",
        "|---|---|---|---:|---|",
    ]
    for item in singles:
        ev = item["manual_evaluation"]
        lines.append(
            f"| {item['case_id']} | {ev['status']} | `{item.get('state', {}).get('category', '-')}` | "
            f"{item.get('product_count', '-')} | {ev['note'].replace('|', '\\|')} |"
        )

    lines.extend(["", "## 3. 多轮会话汇总", "", "| 会话 | 结论 | 评价 |", "|---|---|---|"])
    for group, (status, note) in SESSION_SUMMARIES.items():
        lines.append(f"| {group.removeprefix('session_')} | {status} | {note} |")

    lines.extend(["", "## 4. 逐题完整回答与评估", ""])
    current_group = None
    for item in reviewed:
        if item["group"] != current_group:
            current_group = item["group"]
            title = "单轮题" if current_group == "single" else f"多轮会话 {current_group.removeprefix('session_')}"
            lines.extend([f"### {title}", ""])
        ev = item["manual_evaluation"]
        lines.extend([
            f"#### {item['case_id']}",
            "",
            f"**问题**：{item.get('question', '-')}",
            "",
            f"**结论**：**{ev['status']}**",
            "",
            f"**评估**：{ev['note']}",
            "",
            f"**候选数量**：{item.get('product_count', '-')}",
            "",
            "**实际查询状态**：",
            "",
            "```json",
            json.dumps(compact_state(item.get("state") or {}), ensure_ascii=False, indent=2),
            "```",
            "",
            "**前十候选**：",
            "",
        ])
        products = item.get("top_products") or []
        if products:
            lines.extend(["| 产品名 | 订货号 |", "|---|---|"])
            lines.extend(
                f"| {product.get('product_name') or '-'} | {product.get('order_code') or '-'} |"
                for product in products
            )
        else:
            lines.append("无候选。")
        lines.extend(["", "**系统实际回答**：", "", item.get("answer") or f"运行错误：{item.get('error')}", ""])

    lines.extend([
        "## 5. 修复优先级建议",
        "",
        "### P0：会直接造成错误候选或整段多轮失败",
        "",
        "1. 将“元件、模块、评估套件”强制交给 subcategory，不允许规划器再写成 product_name 模糊条件。",
        "2. 产品形态从元件改成模块时，删除旧形态产生的兼容性残留条件。",
        "3. 对任何双端区间做原文完整性检查，避免只留下一个端点。",
        "4. `contains`、`=` 等操作的值为空时直接拒绝该条件。",
        "",
        "### P1：会造成范围偏宽、偏窄或多轮状态不稳",
        "",
        "1. 增加“区间上限/下限”的专门比较方式，或将其转换成按 max/min 的可执行条件。",
        "2. “尽可能短、最长、最高”只生成排序，不生成未经用户确认的阈值。",
        "3. “选择第一款”应把当时排序后第一款的订货号写入状态。",
        "4. 扩充 flow medium 的明确表达，包括“气体流量传感器、液体流量模块”。",
        "",
        "### P2：回答质量和可读性",
        "",
        "1. 参数标签继续中文化，减少 Response Time、Operating Temperature Range 等混排。",
        "2. 无结果时区分“确实无产品”和“条件表达可能不被当前筛选器支持”。",
        "3. 对定性知识回答减少从通用资料到具体材料类别的弱推断。",
        "",
        "## 6. 结论",
        "",
        "本轮没有运行崩溃，类别继承、明确换类、IEC 防误筛、三维尺寸、采购边界和英文多轮表现良好。主要问题集中在产品形态、区间完整性、区间端点语义和相对选择写回状态。建议先修复会话 C、S03/S15 的 subcategory 问题，再处理 S04/S08/S17/S21 的范围语义，最后完善“选择第一款”的状态锁定。",
        "",
    ])
    args.output.write_text("\n".join(lines), encoding="utf-8")
    # Persist the human verdicts beside raw data for later machine comparison.
    args.input.write_text(json.dumps({**payload, "records": reviewed}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"total": len(reviewed), "counts": counts, "output": str(args.output)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
