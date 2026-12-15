"""Seven families of gates that verify the model question sheet against program facts."""
from __future__ import annotations

from typing import Any

from interview_probe.domain.spec import (
    CUE_WORDS,
    FORBIDDEN_PHRASES,
    LIMITS,
    QUESTION_KEYS,
)


def _texts(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _check(checks: list[dict[str, Any]], cid: str, name: str, ok: bool, detail: str = "") -> None:
    checks.append({"id": cid, "name": name, "ok": bool(ok), "detail": detail})


def _list(output: dict[str, Any], key: str) -> list[Any]:
    value = output.get(key)
    return value if isinstance(value, list) else []


def _all_str(items: list[Any], low: int, high: int) -> bool:
    return all(
        isinstance(item, str) and low <= len(item.strip()) <= high for item in items
    )


def check_output(output: dict[str, Any], facts: dict[str, Any]) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    counts = facts["counts"]
    stance = facts["stance"]
    summary = _texts(output.get("summary")).strip()
    questions = _list(output, "questions")
    gaps = _list(output, "gap_notes")
    confirm_rows = _list(output, "checks")
    risks = _list(output, "risks")
    target_map = facts["target_map"]
    evidence_map = {item["evidence_id"]: item for item in facts["evidences"]}

    # G1 structure
    _check(
        checks,
        "G1-1",
        "summary 长度",
        LIMITS["summary_min"] <= len(summary) <= LIMITS["summary_max"],
        f"len={len(summary)}",
    )
    qids = [_texts(item.get("question_id")).strip() for item in questions]
    struct_ok = LIMITS["questions_min"] <= len(questions) <= LIMITS["questions_max"]
    struct_detail = f"items={len(questions)}"
    for item in questions:
        if not isinstance(item, dict) or set(item) != set(QUESTION_KEYS):
            struct_ok = False
            struct_detail = "bad question keys"
            break
    if struct_ok and (len(set(qids)) != len(qids) or any(not qid for qid in qids)):
        struct_ok = False
        struct_detail = "duplicate or empty question_id"
    _check(checks, "G1-2", "questions 结构与编号", struct_ok, struct_detail)

    text_ok = True
    text_detail = ""
    for item in questions:
        text = _texts(item.get("question")).strip() if isinstance(item, dict) else ""
        if not (LIMITS["question_min"] <= len(text) <= LIMITS["question_max"]):
            text_ok = False
            text_detail = f"question len={len(text)}"
            break
        if not text.endswith("？"):
            text_ok = False
            text_detail = "question must end with ？"
            break
    _check(checks, "G1-3", "问题长度与问句", text_ok, text_detail)

    _check(
        checks,
        "G1-4",
        "purpose 结构",
        all(
            LIMITS["purpose_min"] <= len(_texts(item.get("purpose")).strip())
            <= LIMITS["purpose_max"]
            for item in questions
            if isinstance(item, dict)
        ),
        f"items={len(questions)}",
    )
    _check(
        checks,
        "G1-5",
        "listen_for 结构",
        all(
            LIMITS["listen_min"] <= len(_texts(item.get("listen_for")).strip())
            <= LIMITS["listen_max"]
            for item in questions
            if isinstance(item, dict)
        ),
        f"items={len(questions)}",
    )
    aux_ok = (
        LIMITS["gap_min"] <= len(gaps) <= LIMITS["gap_max"]
        and _all_str(gaps, LIMITS["gap_text_min"], LIMITS["gap_text_max"])
        and LIMITS["check_min"] <= len(confirm_rows) <= LIMITS["check_max"]
        and _all_str(confirm_rows, LIMITS["check_text_min"], LIMITS["check_text_max"])
        and LIMITS["risk_min"] <= len(risks) <= LIMITS["risk_max"]
        and _all_str(risks, LIMITS["risk_text_min"], LIMITS["risk_text_max"])
    )
    _check(
        checks,
        "G1-6",
        "gap_notes/checks/risks 结构",
        aux_ok,
        f"gaps={len(gaps)} checks={len(confirm_rows)} risks={len(risks)}",
    )

    # G2 coverage
    submitted = [_texts(item.get("target_id")).strip() for item in questions]
    required = list(target_map)
    missing = sorted(set(required) - set(submitted))
    extra = sorted(set(submitted) - set(required))
    duplicated = sorted({tid for tid in submitted if submitted.count(tid) > 1})
    _check(
        checks,
        "G2-1",
        "追问目标不重不漏",
        not missing and not extra and not duplicated,
        f"missing={missing} extra={extra} dup={duplicated}",
    )
    blob = " ".join([summary, *[_texts(item) for item in gaps], *[_texts(item) for item in risks]])
    missing_blocking = [
        problem["code"]
        for problem in facts["problems"]
        if problem["severity"] == "阻断" and problem["token"] not in blob
    ]
    _check(checks, "G2-2", "阻断问题全覆盖", not missing_blocking, ",".join(missing_blocking))
    req_missing = []
    for question in questions:
        if not isinstance(question, dict):
            continue
        target = target_map.get(_texts(question.get("target_id")).strip())
        if target is None or target["dimension"] != "REQUIREMENT":
            continue
        if _texts(question.get("anchor")).strip():
            req_missing.append(target["target_id"] + ":anchor")
    uncovered = facts["coverage"]["uncovered"]
    req_ids = {
        _texts(item.get("target_id")).strip()
        for item in questions
        if isinstance(item, dict)
    }
    req_missing.extend([req_id for req_id in uncovered if req_id not in req_ids])
    _check(checks, "G2-3", "未覆盖要求须现场确认", not req_missing, ",".join(req_missing))
    asked_evidence = {
        _texts(item.get("evidence_id")).strip()
        for item in questions
        if isinstance(item, dict)
    }
    never_asked = sorted(set(evidence_map) - asked_evidence)
    _check(checks, "G2-4", "每条经历至少一问", not never_asked, ",".join(never_asked))

    # G3 numbers
    _check(
        checks,
        "G3-1",
        "summary 经历条数",
        f"经历 {counts['evidences']} 条" in summary
        or f"{counts['evidences']} 条经历" in summary,
        f"expect 经历 {counts['evidences']} 条",
    )
    cover_text = f"岗位要求覆盖 {counts['covered_requirements']}/{counts['requirements']} 项"
    _check(checks, "G3-2", "summary 岗位要求覆盖", cover_text in summary, f"expect {cover_text}")
    _check(
        checks,
        "G3-3",
        "summary 追问数量",
        f"追问 {counts['targets']} 个" in summary
        or f"{counts['targets']} 个追问" in summary,
        f"expect 追问 {counts['targets']} 个",
    )
    gap_text = f"缺口 {counts['problems']} 条"
    stance_text = f"结论：{stance['label']}"
    _check(
        checks,
        "G3-4",
        "summary 缺口与结论",
        gap_text in summary and stance_text in summary,
        f"expect {gap_text} / {stance_text}",
    )

    # G4 traceability
    bad_anchor = []
    for item in questions:
        if not isinstance(item, dict):
            continue
        target = target_map.get(_texts(item.get("target_id")).strip())
        if target is None or target["dimension"] == "REQUIREMENT":
            continue
        evidence = evidence_map.get(target["evidence_id"])
        anchor = _texts(item.get("anchor")).strip()
        if evidence is None or not anchor or anchor not in evidence["text"]:
            bad_anchor.append(target["target_id"])
    _check(checks, "G4-1", "引文须为经历原文", not bad_anchor, ",".join(bad_anchor))
    mismatch = []
    for item in questions:
        if not isinstance(item, dict):
            continue
        target = target_map.get(_texts(item.get("target_id")).strip())
        if target is None:
            continue
        if _texts(item.get("evidence_id")).strip() != target["evidence_id"]:
            mismatch.append(target["target_id"])
        if _texts(item.get("dimension")).strip() != target["dimension"]:
            mismatch.append(target["target_id"] + ":dim")
    _check(checks, "G4-2", "经历与维度须与目标一致", not mismatch, ",".join(mismatch))

    # G5 actionable
    weak_listen = [
        _texts(item.get("question_id")).strip() or str(index + 1)
        for index, item in enumerate(questions)
        if isinstance(item, dict)
        and not any(word in _texts(item.get("listen_for")) for word in CUE_WORDS)
    ]
    _check(checks, "G5-1", "观察点须含可观察提示", not weak_listen, ",".join(weak_listen))

    # G6 anchoring and level
    no_anchor = [
        str(index + 1)
        for index, item in enumerate(gaps)
        if isinstance(item, str)
        and not any(
            token in item
            for token in (
                *evidence_map,
                *facts["coverage"]["uncovered"],
                "%",
                "％",
                " 天",
                " 条",
                " 项",
            )
        )
    ]
    _check(checks, "G6-1", "缺口说明须有事实锚点", not no_anchor, ",".join(no_anchor))
    level_bad = []
    for item in questions:
        if not isinstance(item, dict):
            continue
        target = target_map.get(_texts(item.get("target_id")).strip())
        if target is None:
            continue
        level = item.get("level")
        if isinstance(level, bool) or not isinstance(level, int) or level != target["level"]:
            level_bad.append(target["target_id"])
    _check(checks, "G6-2", "层级须与目标一致", not level_bad, ",".join(level_bad))

    # G7 forbidden
    parts: list[str] = [summary, *gaps, *risks, *confirm_rows]
    for item in questions:
        if isinstance(item, dict):
            parts.extend(
                _texts(item.get(key)) for key in ("question", "purpose", "listen_for")
            )
    forbid_blob = " ".join(parts)
    hits_forbidden = [phrase for phrase in FORBIDDEN_PHRASES if phrase in forbid_blob]
    _check(checks, "G7-1", "禁用话术", not hits_forbidden, ",".join(hits_forbidden))

    failed = [item["id"] for item in checks if not item["ok"]]
    return {
        "passed": not failed,
        "checks": checks,
        "checks_count": len(checks),
        "failed": failed,
        "counts": {
            "questions": len(questions),
            "gap_notes": len(gaps),
            "checks": len(confirm_rows),
            "risks": len(risks),
            "blocking": counts["blocking"],
            "reminders": counts["reminders"],
        },
    }
