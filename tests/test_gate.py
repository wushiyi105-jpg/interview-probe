"""Gate mutations: each rule must fail on its own defect."""
from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

import pytest

from interview_probe.domain.facts import build_facts
from interview_probe.domain.gate import check_output
from tests.conftest import sample_case
from tests.fixture_model import valid_output


def baseline() -> tuple[dict[str, Any], dict[str, Any]]:
    facts = build_facts(sample_case())
    return facts, valid_output(facts)


def strip_tokens(output: dict[str, Any], facts: dict[str, Any]) -> dict[str, Any]:
    tokens = [p["token"] for p in facts["problems"] if p["severity"] == "阻断"]
    output["summary"] = output["summary"]
    for token in tokens:
        output["summary"] = output["summary"].replace(token, "提示")
        output["gap_notes"] = [item.replace(token, "提示") for item in output["gap_notes"]]
        output["risks"] = [item.replace(token, "提示") for item in output["risks"]]
    return output


def with_first(output: dict[str, Any], **changes: Any) -> dict[str, Any]:
    first = {**output["questions"][0], **changes}
    return {**output, "questions": [first, *output["questions"][1:]]}


def question_of(output: dict[str, Any], target_id: str) -> dict[str, Any]:
    for item in output["questions"]:
        if item["target_id"] == target_id:
            return item
    raise AssertionError(f"target not found: {target_id}")


MUTATIONS: list[tuple[str, str, Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]]] = [
    ("G1-1", "summary 过短", lambda out, facts: {**out, "summary": "太短"}),
    (
        "G1-2",
        "问题编号重复",
        lambda out, facts: {
            **out,
            "questions": [*out["questions"], out["questions"][0]],
        },
    ),
    (
        "G1-3",
        "问题未以问号结尾",
        lambda out, facts: with_first(out, question=out["questions"][0]["question"][:-1]),
    ),
    ("G1-4", "purpose 过短", lambda out, facts: with_first(out, purpose="太短")),
    ("G1-5", "listen_for 过短", lambda out, facts: with_first(out, listen_for="太短")),
    ("G1-6", "缺口清单为空", lambda out, facts: {**out, "gap_notes": []}),
    (
        "G2-1",
        "漏掉一个追问目标",
        lambda out, facts: {**out, "questions": out["questions"][:-1]},
    ),
    ("G2-2", "阻断 token 缺失", lambda out, facts: strip_tokens(out, facts)),
    (
        "G2-3",
        "缺口题带了引文",
        lambda out, facts: {
            **out,
            "questions": [
                {**question_of(out, "R5"), "anchor": "岗位要求里的可视化经验"}
                if item["target_id"] == "R5"
                else item
                for item in out["questions"]
            ],
        },
    ),
    (
        "G2-4",
        "某条经历无问题",
        lambda out, facts: {
            **out,
            "questions": [q for q in out["questions"] if q["evidence_id"] != "E03"],
        },
    ),
    (
        "G3-1",
        "经历条数不符",
        lambda out, facts: {**out, "summary": out["summary"].replace("经历 4 条", "经历 3 条")},
    ),
    (
        "G3-2",
        "覆盖数不符",
        lambda out, facts: {
            **out,
            "summary": out["summary"].replace("岗位要求覆盖 4/5 项", "岗位要求覆盖 5/5 项"),
        },
    ),
    (
        "G3-3",
        "追问数不符",
        lambda out, facts: {**out, "summary": out["summary"].replace("追问 10 个", "追问 9 个")},
    ),
    (
        "G3-4",
        "缺口数与结论不符",
        lambda out, facts: {**out, "summary": out["summary"].replace("缺口 4 条", "缺口 3 条")},
    ),
    (
        "G4-1",
        "引文非原文",
        lambda out, facts: with_first(out, anchor="我负责了整个项目"),
    ),
    (
        "G4-2",
        "经历与目标不一致",
        lambda out, facts: {
            **out,
            "questions": [
                {**out["questions"][1], "evidence_id": "E01"},
                *out["questions"][2:],
                out["questions"][0],
            ],
        },
    ),
    (
        "G5-1",
        "观察点无提示词",
        lambda out, facts: with_first(
            out, listen_for="看候选人表现如何，" + "注意整体状态与表达流畅程度。"
        ),
    ),
    (
        "G6-1",
        "缺口说明无锚点",
        lambda out, facts: {**out, "gap_notes": ["第一条缺口说明没有任何锚点的纯文字描述。"]},
    ),
    ("G6-2", "层级被改写", lambda out, facts: with_first(out, level=4)),
    (
        "G7-1",
        "出现打分话术",
        lambda out, facts: {
            **out,
            "risks": [out["risks"][0] + "，可以给候选人打分。", *out["risks"][1:]],
        },
    ),
]


def test_baseline_passes_all_gates() -> None:
    facts, output = baseline()
    gate = check_output(output, facts)
    assert gate["passed"] is True, gate["failed"]
    assert gate["checks_count"] == 20
    assert [item["id"] for item in gate["checks"]] == [
        "G1-1",
        "G1-2",
        "G1-3",
        "G1-4",
        "G1-5",
        "G1-6",
        "G2-1",
        "G2-2",
        "G2-3",
        "G2-4",
        "G3-1",
        "G3-2",
        "G3-3",
        "G3-4",
        "G4-1",
        "G4-2",
        "G5-1",
        "G6-1",
        "G6-2",
        "G7-1",
    ]


@pytest.mark.parametrize(("expected", "label", "mutate"), MUTATIONS)
def test_each_mutation_trips_its_gate(
    expected: str, label: str, mutate: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]
) -> None:
    facts, output = baseline()
    mutated = mutate(copy.deepcopy(output), facts)
    gate = check_output(mutated, facts)
    assert gate["passed"] is False, label
    assert expected in gate["failed"], f"{label}: {gate['failed']}"


def test_gate_ids_are_unique_and_cover_twenty() -> None:
    assert len({item[0] for item in MUTATIONS}) == 20
    facts, output = baseline()
    gate = check_output(output, facts)
    ids = [item["id"] for item in gate["checks"]]
    assert len(ids) == len(set(ids)) == 20
