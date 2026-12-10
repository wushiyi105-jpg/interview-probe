"""Build a gate-passing synthetic question sheet from deterministic facts."""
from __future__ import annotations

from typing import Any

from interview_probe.domain.spec import DIMENSIONS

QUESTION_TEMPLATES = {
    "SITUATION": "在「{title}」这件事上，你接手时面对的具体背景和约束是什么？",
    "TASK": "在「{title}」里，你给自己定的目标和衡量口径具体是什么？",
    "ACTION": "在「{title}」里，哪一步是你本人动手做的，能按顺序讲一遍吗？",
    "RESULT": "「{title}」最后的结果是多少，和开始时的基线怎么对比？",
    "JUDGEMENT": "在「{title}」里，你当时放弃了哪些方案，取舍依据是什么？",
    "REQUIREMENT": "岗位要求「{text}」，你最近一次实际做它是什么场景，能具体讲讲吗？",
}


def valid_output(facts: dict[str, Any]) -> dict[str, Any]:
    job = facts["job"]
    counts = facts["counts"]
    stance = facts["stance"]
    evidence_map = {item["evidence_id"]: item for item in facts["evidences"]}
    requirement_map = {row["req_id"]: row for row in facts["coverage"]["rows"]}

    questions = []
    for index, target in enumerate(facts["targets"], start=1):
        dimension = target["dimension"]
        if dimension == "REQUIREMENT":
            requirement = requirement_map[target["target_id"]]
            question = QUESTION_TEMPLATES["REQUIREMENT"].format(text=requirement["text"])
            anchor = ""
            purpose = (
                f"确认岗位要求 {target['target_id']} 是否具备，先问有无再问怎么做，"
                "避免用其他经历替代。"
            )
        else:
            evidence = evidence_map[target["evidence_id"]]
            question = QUESTION_TEMPLATES[dimension].format(title=evidence["title"])
            anchor = evidence["text"][:14]
            purpose = (
                f"补齐 {target['evidence_id']} 的{DIMENSIONS[dimension]}，"
                "把这段经历落到可核对的动作与数字上。"
            )
        questions.append(
            {
                "question_id": f"Q{index}",
                "target_id": target["target_id"],
                "evidence_id": target["evidence_id"],
                "dimension": dimension,
                "level": target["level"],
                "question": question,
                "anchor": anchor,
                "purpose": purpose,
                "listen_for": (
                    "关注能否说出具体时间、协作对象与个人产出，例如数字口径与边界。"
                ),
            }
        )

    gaps = []
    for problem in facts["problems"]:
        gaps.append(
            f"{problem['token']}（{problem['code']}）：{problem['require']}，"
            f"对应 {problem['evidence_id']}。"
        )

    checks = [
        "面试前核对候选人授权材料与经历时间线，确认 E01 与 E04 的项目区间不重叠。",
        "与用人经理确认 R5 数据可视化是否为硬性要求，再决定现场题的权重。",
        "确认面试时长足够覆盖全部必答题，必要时合并同一经历的相邻层级问题。",
    ]

    risks = [
        "E02 只写了参与与配合，若追问后仍说不清本人动作，这段经历不能作为能力证据。",
        "E04 距今超过 540 天，做法可能已随系统迭代失效，需确认现在是否仍成立。",
        "岗位要求 R5 未在经历中出现，现场题只能验证有无，不能替代项目证据。",
    ]

    tokens = "、".join(problem["token"] for problem in facts["problems"])
    summary = (
        f"本次为{job['title']}（{job['level']}）准备面试追问题单："
        f"经历 {counts['evidences']} 条，岗位要求覆盖 "
        f"{counts['covered_requirements']}/{counts['requirements']} 项，"
        f"追问 {counts['targets']} 个，缺口 {counts['problems']} 条，"
        f"结论：{stance['label']}。"
        f"程序提示：{tokens}。"
        "题单按 STAR 从背景、行动到结果分层推进：先补齐交代不足的维度与个人贡献边界，"
        "再用数字验证结果，最后对未覆盖的岗位要求做现场确认。"
        "所有问题只用于取证与核对，不构成对候选人的评价，也不作为录用依据。"
    )
    return {
        "summary": summary,
        "questions": questions,
        "gap_notes": gaps,
        "checks": checks,
        "risks": risks,
    }
