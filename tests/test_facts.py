"""Deterministic facts: STAR coverage, requirement coverage, targets and problems."""
from __future__ import annotations

import copy
from typing import Any

import pytest

from interview_probe.domain.facts import FactsError, build_facts
from tests.conftest import sample_case


def facts_of() -> dict[str, Any]:
    return build_facts(sample_case())


def test_counts_and_stance() -> None:
    facts = facts_of()
    counts = facts["counts"]
    assert counts["evidences"] == 4
    assert counts["requirements"] == 5
    assert counts["covered_requirements"] == 4
    assert counts["uncovered_requirements"] == 1
    assert counts["targets"] == 10
    assert counts["problems"] == 4
    assert counts["blocking"] == 2
    assert counts["reminders"] == 2
    assert facts["stance"]["label"] == "需重点追问"


def test_star_flags_per_evidence() -> None:
    facts = facts_of()
    by_id = {item["evidence_id"]: item for item in facts["evidences"]}
    assert by_id["E01"]["star"] == {
        "SITUATION": True,
        "TASK": True,
        "ACTION": True,
        "RESULT": True,
    }
    assert by_id["E01"]["strength"] == 4
    assert by_id["E02"]["missing"] == ["SITUATION", "TASK"]
    assert by_id["E03"]["missing"] == ["SITUATION", "TASK", "RESULT"]
    assert by_id["E04"]["missing"] == ["SITUATION"]


def test_ownership_and_quantification() -> None:
    facts = facts_of()
    by_id = {item["evidence_id"]: item for item in facts["evidences"]}
    assert by_id["E01"]["ownership"] == "strong"
    assert by_id["E02"]["ownership"] == "weak"
    assert by_id["E03"]["ownership"] == "strong"
    assert by_id["E04"]["ownership"] == "neutral"
    assert by_id["E01"]["quantified"] is True
    assert by_id["E02"]["quantified"] is False


def test_age_days_and_stale_boundary() -> None:
    facts = facts_of()
    by_id = {item["evidence_id"]: item for item in facts["evidences"]}
    assert by_id["E01"]["age_days"] == 529
    assert by_id["E04"]["age_days"] == 985
    stale = [p for p in facts["problems"] if p["code"] == "R-STALE"]
    assert [p["evidence_id"] for p in stale] == ["E04"]


def test_requirement_coverage_rows() -> None:
    facts = facts_of()
    rows = {row["req_id"]: row for row in facts["coverage"]["rows"]}
    assert rows["R1"]["covered"] is True
    assert rows["R1"]["evidence_ids"] == ["E01"]
    assert rows["R2"]["evidence_ids"] == ["E01"]
    assert rows["R3"]["evidence_ids"] == ["E04"]
    assert rows["R5"]["covered"] is False
    assert rows["R5"]["evidence_ids"] == []
    assert facts["coverage"]["uncovered"] == ["R5"]
    assert facts["coverage"]["ratio"] == 0.8


def test_problems_order_and_severity() -> None:
    facts = facts_of()
    assert [(p["code"], p["evidence_id"]) for p in facts["problems"]] == [
        ("B-OWNERSHIP", "E02"),
        ("B-THIN", "E03"),
        ("R-STALE", "E04"),
        ("R-REQ", "R5"),
    ]
    severities = {p["code"]: p["severity"] for p in facts["problems"]}
    assert severities["B-OWNERSHIP"] == "阻断"
    assert severities["B-THIN"] == "阻断"
    assert severities["R-STALE"] == "提醒"
    assert severities["R-REQ"] == "提醒"


def test_targets_cover_missing_dims_and_reasons() -> None:
    facts = facts_of()
    targets = {target["target_id"]: target for target in facts["targets"]}
    assert list(targets) == [
        "E01:JUDGEMENT",
        "E02:SITUATION",
        "E02:TASK",
        "E02:ACTION",
        "E03:SITUATION",
        "E03:TASK",
        "E03:RESULT",
        "E04:SITUATION",
        "E04:JUDGEMENT",
        "R5",
    ]
    assert targets["E02:ACTION"]["reason"] == "E02 只写了参与或协助，需确认本人动作"
    assert targets["E03:RESULT"]["level"] == 4
    assert targets["E01:JUDGEMENT"]["level"] == 3
    assert targets["R5"]["evidence_id"] == ""
    assert "未在经历中出现" in targets["R5"]["reason"]


def test_level_matches_dimension() -> None:
    facts = facts_of()
    expected = {"SITUATION": 1, "TASK": 2, "ACTION": 2, "RESULT": 4, "JUDGEMENT": 3}
    for target in facts["targets"]:
        if target["dimension"] == "REQUIREMENT":
            assert target["level"] == 1
        else:
            assert target["level"] == expected[target["dimension"]]


def test_strong_evidence_requires_judgement_probe() -> None:
    facts = facts_of()
    judgement = [t for t in facts["targets"] if t["dimension"] == "JUDGEMENT"]
    assert {t["evidence_id"] for t in judgement} == {"E01", "E04"}


def test_thin_evidence_probe_starts_at_background() -> None:
    facts = facts_of()
    e03 = [t for t in facts["targets"] if t["evidence_id"] == "E03"]
    assert e03[0]["dimension"] == "SITUATION"
    assert e03[0]["level"] == 1


def test_evidence_required_targets_are_registered() -> None:
    facts = facts_of()
    by_id = {item["evidence_id"]: item for item in facts["evidences"]}
    assert by_id["E02"]["required_targets"] == [
        "E02:SITUATION",
        "E02:TASK",
        "E02:ACTION",
    ]
    assert by_id["E03"]["required_targets"] == [
        "E03:SITUATION",
        "E03:TASK",
        "E03:RESULT",
    ]


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda case: case["facts"].pop("as_of"), "as_of"),
        (
            lambda case: case["facts"]["evidence"].append(
                copy.deepcopy(case["facts"]["evidence"][0])
            ),
            "duplicate evidence_id",
        ),
        (
            lambda case: case["facts"]["job"]["requirements"][0].update(keywords=[]),
            "keywords",
        ),
        (
            lambda case: case["facts"]["evidence"][0].update(as_of="2027-01-01"),
            "future",
        ),
        (lambda case: case["facts"].update(evidence=[]), "evidence"),
        (
            lambda case: case["facts"].update(candidate={"candidate_id": "", "years": 3}),
            "candidate_id",
        ),
        (
            lambda case: case["facts"]["job"]["requirements"].append(
                copy.deepcopy(case["facts"]["job"]["requirements"][0])
            ),
            "duplicate req_id",
        ),
        (
            lambda case: case["facts"]["evidence"][0].update(duration_months=400),
            "duration_months",
        ),
    ],
)
def test_invalid_case_is_rejected(mutate: Any, message: str) -> None:
    case = sample_case()
    mutate(case)
    with pytest.raises(FactsError) as excinfo:
        build_facts(case)
    assert message in str(excinfo.value)


def test_stance_turns_green_without_blockers() -> None:
    case = sample_case()
    for item in case["facts"]["evidence"]:
        if item["evidence_id"] == "E02":
            item["text"] = item["text"].replace("参与", "主导").replace("配合", "负责")
        if item["evidence_id"] == "E03":
            item["text"] = (
                "接手周报需求时团队没有统一口径，我独立整理每周经营数据并输出周报，"
                "覆盖 3 个业务团队，阅读率从 40% 提升到 75%。"
            )
    facts = build_facts(case)
    assert facts["counts"]["blocking"] == 0
    assert facts["stance"]["label"] == "可直接推进"
