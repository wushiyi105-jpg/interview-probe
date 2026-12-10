"""Deterministic STAR coverage, requirement coverage and probe-target derivation."""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from interview_probe.domain.spec import (
    COVERAGE_ENOUGH,
    DIMENSIONS,
    JUDGEMENT_MIN_STRENGTH,
    LEVEL_BY_DIM,
    LEVEL_LABELS,
    MARKERS,
    PROBLEMS,
    STALE_EVIDENCE_DAYS,
    STRONG_OWNERSHIP,
    THIN_EVIDENCE_STRENGTH,
    WEAK_OWNERSHIP,
)

STAR_DIMS = ("SITUATION", "TASK", "ACTION", "RESULT")
TARGET_DIM_ORDER = ("SITUATION", "TASK", "ACTION", "RESULT", "JUDGEMENT")
QUANTITY_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:%|％|万|倍|人|天|个月|年|项|条|个|仓)")


class FactsError(ValueError):
    """Raised when the case facts cannot produce a deterministic 題單."""


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FactsError(f"{field} must be a non-empty string")
    return value.strip()


def _number(value: Any, field: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FactsError(f"{field} must be a number")
    number = float(value)
    if not low <= number <= high:
        raise FactsError(f"{field} out of range: {number}")
    return number


def _date(value: Any, field: str) -> date:
    text = _text(value, field)
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise FactsError(f"{field} must be an ISO date") from exc


def _job(facts: dict[str, Any]) -> dict[str, Any]:
    job = facts.get("job")
    if not isinstance(job, dict):
        raise FactsError("facts.job must be an object")
    requirements = job.get("requirements")
    if not isinstance(requirements, list) or not requirements:
        raise FactsError("facts.job.requirements must be a non-empty array")
    parsed: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(requirements):
        if not isinstance(item, dict):
            raise FactsError(f"requirements[{index}] must be an object")
        req_id = _text(item.get("req_id"), f"requirements[{index}].req_id")
        if req_id in seen:
            raise FactsError(f"duplicate req_id: {req_id}")
        seen.add(req_id)
        keywords = item.get("keywords")
        if not isinstance(keywords, list) or not keywords:
            raise FactsError(f"requirements[{index}].keywords must be a non-empty array")
        cleaned = [_text(word, f"requirements[{index}].keywords") for word in keywords]
        parsed.append(
            {
                "req_id": req_id,
                "text": _text(item.get("text"), f"requirements[{index}].text"),
                "keywords": cleaned,
            }
        )
    return {
        "title": _text(job.get("title"), "facts.job.title"),
        "level": _text(job.get("level"), "facts.job.level"),
        "min_years": _number(job.get("min_years", 0), "facts.job.min_years", 0, 40),
        "requirements": parsed,
    }


def _candidate(facts: dict[str, Any]) -> dict[str, Any]:
    candidate = facts.get("candidate")
    if not isinstance(candidate, dict):
        raise FactsError("facts.candidate must be an object")
    return {
        "candidate_id": _text(candidate.get("candidate_id"), "facts.candidate.candidate_id"),
        "years": _number(candidate.get("years", 0), "facts.candidate.years", 0, 60),
        "current_role": _text(
            candidate.get("current_role", "未知"), "facts.candidate.current_role"
        ),
    }


def _evidences(facts: dict[str, Any], as_of: date) -> list[dict[str, Any]]:
    items = facts.get("evidence")
    if not isinstance(items, list) or not items:
        raise FactsError("facts.evidence must be a non-empty array")
    parsed: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise FactsError(f"evidence[{index}] must be an object")
        evidence_id = _text(item.get("evidence_id"), f"evidence[{index}].evidence_id")
        if evidence_id in seen:
            raise FactsError(f"duplicate evidence_id: {evidence_id}")
        seen.add(evidence_id)
        text = _text(item.get("text"), f"evidence[{index}].text")
        stamp = _date(item.get("as_of"), f"evidence[{index}].as_of")
        if stamp > as_of:
            raise FactsError(f"evidence[{index}].as_of is in the future")
        covered = {dim: any(marker in text for marker in MARKERS[dim]) for dim in STAR_DIMS}
        missing = [dim for dim in STAR_DIMS if not covered[dim]]
        strength = sum(1 for dim in STAR_DIMS if covered[dim])
        strong = [word for word in STRONG_OWNERSHIP if word in text]
        weak = [word for word in WEAK_OWNERSHIP if word in text]
        if strong:
            ownership = "strong"
        elif weak:
            ownership = "weak"
        else:
            ownership = "neutral"
        parsed.append(
            {
                "evidence_id": evidence_id,
                "kind": _text(item.get("kind", "项目"), f"evidence[{index}].kind"),
                "title": _text(item.get("title"), f"evidence[{index}].title"),
                "text": text,
                "duration_months": _number(
                    item.get("duration_months", 0),
                    f"evidence[{index}].duration_months",
                    0,
                    240,
                ),
                "as_of": stamp.isoformat(),
                "age_days": (as_of - stamp).days,
                "star": covered,
                "missing": missing,
                "strength": strength,
                "quantified": bool(QUANTITY_RE.search(text)),
                "ownership": ownership,
            }
        )
    return parsed


def _coverage(
    requirements: list[dict[str, Any]], evidences: list[dict[str, Any]]
) -> dict[str, Any]:
    rows = []
    covered_count = 0
    for requirement in requirements:
        hits = [
            evidence["evidence_id"]
            for evidence in evidences
            if any(word in evidence["text"] for word in requirement["keywords"])
        ]
        covered = bool(hits)
        covered_count += 1 if covered else 0
        rows.append({**requirement, "covered": covered, "evidence_ids": hits})
    total = len(rows)
    ratio = round(covered_count / total, 3) if total else 0.0
    return {
        "rows": rows,
        "covered": covered_count,
        "total": total,
        "ratio": ratio,
        "uncovered": [row["req_id"] for row in rows if not row["covered"]],
    }


def _problems(
    evidences: list[dict[str, Any]], coverage: dict[str, Any]
) -> list[dict[str, Any]]:
    problems: list[dict[str, Any]] = []
    for evidence in evidences:
        if evidence["ownership"] == "weak":
            problems.append({**PROBLEMS["B-OWNERSHIP"], "code": "B-OWNERSHIP",
                             "evidence_id": evidence["evidence_id"]})
        if evidence["strength"] <= THIN_EVIDENCE_STRENGTH:
            problems.append({**PROBLEMS["B-THIN"], "code": "B-THIN",
                             "evidence_id": evidence["evidence_id"]})
        if evidence["quantified"] and not evidence["star"]["RESULT"]:
            problems.append({**PROBLEMS["R-UNQUANTIFIED"], "code": "R-UNQUANTIFIED",
                             "evidence_id": evidence["evidence_id"]})
        if evidence["age_days"] > STALE_EVIDENCE_DAYS:
            problems.append({**PROBLEMS["R-STALE"], "code": "R-STALE",
                             "evidence_id": evidence["evidence_id"]})
    for req_id in coverage["uncovered"]:
        problems.append({**PROBLEMS["R-REQ"], "code": "R-REQ", "evidence_id": req_id})
    return problems


def _targets(
    evidences: list[dict[str, Any]], coverage: dict[str, Any]
) -> list[dict[str, Any]]:
    targets: list[dict[str, Any]] = []
    for evidence in evidences:
        needed: list[str] = list(evidence["missing"])
        if evidence["ownership"] == "weak" and "ACTION" not in needed:
            needed.append("ACTION")
        if evidence["strength"] >= JUDGEMENT_MIN_STRENGTH:
            needed.append("JUDGEMENT")
        ordered = [dim for dim in TARGET_DIM_ORDER if dim in needed]
        for dim in ordered:
            if dim in evidence["missing"]:
                reason = f"{evidence['evidence_id']} 缺少{dim}维交代"
            elif dim == "ACTION":
                reason = f"{evidence['evidence_id']} 只写了参与或协助，需确认本人动作"
            else:
                reason = f"{evidence['evidence_id']} 已交代四维，需追问判断与取舍"
            targets.append(
                {
                    "target_id": f"{evidence['evidence_id']}:{dim}",
                    "evidence_id": evidence["evidence_id"],
                    "dimension": dim,
                    "dimension_label": DIMENSIONS[dim],
                    "level": LEVEL_BY_DIM[dim],
                    "level_label": LEVEL_LABELS[LEVEL_BY_DIM[dim]],
                    "reason": reason,
                }
            )
    for req_id in coverage["uncovered"]:
        targets.append(
            {
                "target_id": req_id,
                "evidence_id": "",
                "dimension": "REQUIREMENT",
                "dimension_label": DIMENSIONS["REQUIREMENT"],
                "level": LEVEL_BY_DIM["REQUIREMENT"],
                "level_label": LEVEL_LABELS[LEVEL_BY_DIM["REQUIREMENT"]],
                "reason": f"岗位要求 {req_id} 未在经历中出现，需现场确认",
            }
        )
    return targets


def _stance(blocking: int, ratio: float) -> dict[str, Any]:
    if blocking == 0 and ratio >= COVERAGE_ENOUGH:
        return {"label": "可直接推进", "tone": "ok"}
    if blocking <= 2:
        return {"label": "需重点追问", "tone": "warn"}
    return {"label": "材料不足需补充", "tone": "blocked"}


def build_facts(case: dict[str, Any]) -> dict[str, Any]:
    facts = case.get("facts")
    if not isinstance(facts, dict):
        raise FactsError("facts must be an object")
    as_of = _date(facts.get("as_of"), "facts.as_of")
    job = _job(facts)
    candidate = _candidate(facts)
    evidences = _evidences(facts, as_of)
    coverage = _coverage(job["requirements"], evidences)
    problems = _problems(evidences, coverage)
    targets = _targets(evidences, coverage)
    if not targets:
        raise FactsError("no probe target derived from evidence")
    blocking = sum(1 for problem in problems if problem["severity"] == "阻断")
    reminders = len(problems) - blocking
    target_map = {target["target_id"]: target for target in targets}
    for evidence in evidences:
        evidence["required_targets"] = [
            target["target_id"] for target in targets
            if target["evidence_id"] == evidence["evidence_id"]
        ]
    return {
        "as_of": as_of.isoformat(),
        "job": job,
        "candidate": candidate,
        "evidences": evidences,
        "coverage": coverage,
        "targets": targets,
        "target_map": target_map,
        "problems": problems,
        "stance": _stance(blocking, coverage["ratio"]),
        "counts": {
            "evidences": len(evidences),
            "requirements": coverage["total"],
            "covered_requirements": coverage["covered"],
            "uncovered_requirements": len(coverage["uncovered"]),
            "targets": len(targets),
            "problems": len(problems),
            "blocking": blocking,
            "reminders": reminders,
        },
    }
