"""Markdown rendering for the interview question sheet."""
from __future__ import annotations

from typing import Any

from interview_probe.domain.spec import ARTIFACT_KIND, DIMENSIONS, LEVEL_LABELS


def _cell(value: Any) -> str:
    text = str(value).replace("|", "/").replace("\n", " ").strip()
    return text or "-"


def _star(flag: bool) -> str:
    return "有" if flag else "缺"


def render_sheet(
    case: dict[str, Any],
    facts: dict[str, Any],
    output: dict[str, Any],
    gate: dict[str, Any],
    digests: dict[str, str],
    *,
    stage: str = "base",
    edited: bool = False,
    edit_log: list[dict[str, Any]] | None = None,
) -> str:
    job = facts["job"]
    candidate = facts["candidate"]
    counts = facts["counts"]
    coverage = facts["coverage"]
    lines: list[str] = []
    lines.append(f"# {case['title']} · {ARTIFACT_KIND}")
    lines.append("")
    lines.append(f"- 题单编号：`{digests['review_id']}`")
    lines.append(
        f"- 岗位：{job['title']}（{job['level']}，要求年限 {job['min_years']:.0f} 年）"
    )
    lines.append(
        f"- 候选人：{candidate['candidate_id']}（{candidate['years']:.0f} 年经验，"
        f"当前 {candidate['current_role']}）"
    )
    lines.append(
        f"- 经历 {counts['evidences']} 条，岗位要求覆盖 "
        f"{counts['covered_requirements']}/{counts['requirements']} 项，"
        f"必答追问 {counts['targets']} 个，缺口 {counts['problems']} 条，"
        f"结论：{facts['stance']['label']}"
    )
    lines.append(f"- 阶段：{stage}；是否人工编辑：{'是' if edited else '否'}")

    lines.append("")
    lines.append("## 1. 岗位与候选人概览")
    lines.append("")
    lines.append("| 项 | 取值 |")
    lines.append("| --- | --- |")
    lines.append(f"| 岗位 | {_cell(job['title'])} |")
    lines.append(f"| 岗位层级 | {_cell(job['level'])} |")
    lines.append(f"| 要求年限 | {job['min_years']:.0f} 年 |")
    lines.append(f"| 候选人编号 | {_cell(candidate['candidate_id'])} |")
    lines.append(f"| 候选人年限 | {candidate['years']:.0f} 年 |")
    lines.append(f"| 当前岗位 | {_cell(candidate['current_role'])} |")
    lines.append(f"| 评估日期 | {facts['as_of']} |")

    lines.append("")
    lines.append("## 2. 岗位能力要求与覆盖")
    lines.append("")
    lines.append("| 要求 | 内容 | 关键词 | 是否在经历中出现 | 对应经历 |")
    lines.append("| --- | --- | --- | --- | --- |")
    for row in coverage["rows"]:
        lines.append(
            f"| {_cell(row['req_id'])} | {_cell(row['text'])} | "
            f"{_cell('、'.join(row['keywords']))} | {'是' if row['covered'] else '否'} | "
            f"{_cell('、'.join(row['evidence_ids']) or '-')} |"
        )
    lines.append("")
    lines.append(
        f"覆盖率 {coverage['covered']}/{coverage['total']}（{coverage['ratio']:.1%}）；"
        f"未覆盖：{_cell('、'.join(coverage['uncovered']) or '无')}"
    )

    lines.append("")
    lines.append("## 3. 经历 STAR 覆盖诊断")
    lines.append("")
    lines.append("| 经历 | 类型 | 标题 | 距今天数 | 背景 | 任务 | 行动 | 结果 | 厚度 | 归属 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for evidence in facts["evidences"]:
        star = evidence["star"]
        lines.append(
            f"| {_cell(evidence['evidence_id'])} | {_cell(evidence['kind'])} | "
            f"{_cell(evidence['title'])} | {evidence['age_days']} | "
            f"{_star(star['SITUATION'])} | {_star(star['TASK'])} | "
            f"{_star(star['ACTION'])} | {_star(star['RESULT'])} | "
            f"{evidence['strength']}/4 | {_cell(evidence['ownership'])} |"
        )

    lines.append("")
    lines.append("## 4. 必答追问目标（程序给定）")
    lines.append("")
    lines.append("| 目标 | 经历/要求 | 维度 | 层级 | 为什么必须问 |")
    lines.append("| --- | --- | --- | --- | --- |")
    for target in facts["targets"]:
        lines.append(
            f"| {_cell(target['target_id'])} | {_cell(target['evidence_id'] or '-')} | "
            f"{_cell(DIMENSIONS[target['dimension']])} | "
            f"{_cell(LEVEL_LABELS[target['level']])} | {_cell(target['reason'])} |"
        )

    lines.append("")
    lines.append("## 5. 面试追问题单")
    lines.append("")
    lines.append(output["summary"])
    lines.append("")
    lines.append("| 编号 | 目标 | 维度 | 层级 | 问题 | 依据原文 | 追问目的 | 要听什么 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for item in output["questions"]:
        lines.append(
            f"| {_cell(item['question_id'])} | {_cell(item['target_id'])} | "
            f"{_cell(DIMENSIONS.get(item['dimension'], item['dimension']))} | "
            f"{_cell(LEVEL_LABELS.get(item['level'], item['level']))} | "
            f"{_cell(item['question'])} | {_cell(item['anchor'] or '-')} | "
            f"{_cell(item['purpose'])} | {_cell(item['listen_for'])} |"
        )

    lines.append("")
    lines.append("## 6. 缺口与程序提示")
    lines.append("")
    for item in output["gap_notes"]:
        lines.append(f"- {item}")

    lines.append("")
    lines.append("## 7. 面试前待确认与提问风险")
    lines.append("")
    lines.append("待确认：")
    lines.append("")
    for item in output["checks"]:
        lines.append(f"- [ ] {item}")
    lines.append("")
    lines.append("风险：")
    lines.append("")
    for item in output["risks"]:
        lines.append(f"- {item}")

    lines.append("")
    lines.append("## 8. 来源与摘要")
    lines.append("")
    lines.append(
        f"门禁 {gate['checks_count']} 项，通过 {gate['checks_count'] - len(gate['failed'])} 项，"
        f"失败 {len(gate['failed'])} 项。"
    )
    if gate["failed"]:
        lines.append("未通过：" + "、".join(gate["failed"]))
    lines.append("")
    for source in case.get("sources", []):
        lines.append(f"- {source.get('name')}（{source.get('version')}）")
    lines.append("")
    lines.append(f"- 输入摘要：`{digests['input_sha256']}`")
    lines.append(f"- 事实摘要：`{digests['facts_sha256']}`")
    lines.append(f"- 原模型稿摘要：`{digests.get('original_output_sha256', '')}`")
    lines.append(f"- 模型稿摘要：`{digests.get('model_output_sha256', '')}`")
    lines.append(f"- 成稿摘要：`{digests['final_sha256']}`")
    lines.append(f"- 题单编号：`{digests['review_id']}`")
    if edited:
        lines.append("")
        lines.append("## 9. 人工编辑记录")
        lines.append("")
        for index, entry in enumerate(edit_log or [], start=1):
            fields = "、".join(entry.get("fields", []))
            lines.append(
                f"{index}. {entry.get('at', '')} 修改 {fields}；"
                f"前稿 `{entry.get('before_sha256', '')}`，后稿 `{entry.get('after_sha256', '')}`。"
            )
    lines.append("")
    lines.append("> STAR 覆盖、岗位要求覆盖、追问目标与层级由程序确定性判定；")
    lines.append("> 模型只负责把目标写成问题并说明要听的信号，不得打分或给录用建议。")
    return "\n".join(lines) + "\n"
