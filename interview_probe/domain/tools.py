"""Read-only evidence tools for interview-probe."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any

TOOL_VERSION = "1.1"
TOOL_STEP_LIMIT = 10

TOOL_ARG_SCHEMAS: dict[str, dict[str, str]] = {
    "probe_overview": {},
    "job_detail": {},
    "candidate_detail": {},
    "evidence_detail": {"evidence_id": "E01"},
    "target_detail": {"target_id": "E01:JUDGEMENT"},
    "gap_detail": {},
    "source_lookup": {"source_id": "S1"},
}


class ToolError(ValueError):
    """Unknown tool, bad arguments or unavailable object."""


class ToolNotFoundError(ToolError):
    """The requested tool is not registered."""


class ToolArgumentError(ToolError):
    """Arguments do not match the tool contract."""


def _sha(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _require_str(args: dict[str, Any], key: str) -> str:
    if key not in args:
        raise ToolArgumentError(f"missing argument: {key}")
    value = args[key]
    if not isinstance(value, str) or not value.strip():
        raise ToolArgumentError(f"argument {key} must be a non-empty string")
    return value.strip()


def _only(args: dict[str, Any], keys: tuple[str, ...]) -> None:
    extra = [key for key in args if key not in keys]
    if extra:
        raise ToolArgumentError(f"unexpected arguments: {sorted(extra)}")


class ToolRegistry:
    """Deterministic read-only view over interview facts."""

    def __init__(self, facts: dict[str, Any], source_refs: list[dict[str, Any]]) -> None:
        self.facts = facts
        self.source_refs = source_refs
        self._evidences = {row["evidence_id"]: row for row in facts["evidences"]}
        self._targets = {row["target_id"]: row for row in facts["targets"]}
        self._tools: dict[str, tuple[str, Callable[[dict[str, Any]], dict[str, Any]]]] = {
            "probe_overview": (
                "总览：岗位、候选人、经历/要求/目标计数、覆盖度、结论与问题码",
                self._probe_overview,
            ),
            "job_detail": (
                "读取岗位标题、职级、最低年限与全部岗位要求",
                self._job_detail,
            ),
            "candidate_detail": (
                "读取候选人编号、年限与当前岗位",
                self._candidate_detail,
            ),
            "evidence_detail": (
                "按经历编号读取原文、STAR 覆盖、缺失维度、贡献强度与量化情况",
                self._evidence_detail,
            ),
            "target_detail": (
                "按追问目标读取维度、层级、原因与所属经历",
                self._target_detail,
            ),
            "gap_detail": (
                "读取岗位要求覆盖缺口、未覆盖清单与程序提示的问题",
                self._gap_detail,
            ),
            "source_lookup": (
                "按 S 序号读取来源名称与版本，或在经历原文中检索片段",
                self._source_lookup,
            ),
        }

    def describe(self) -> list[dict[str, Any]]:
        return [
            {
                "name": name,
                "description": desc,
                "args_schema": TOOL_ARG_SCHEMAS.get(name, {}),
            }
            for name, (desc, _) in sorted(self._tools.items())
        ]

    def call(self, name: Any, args: Any) -> dict[str, Any]:
        if not isinstance(name, str) or name not in self._tools:
            raise ToolNotFoundError(f"unknown tool: {name!r}")
        if not isinstance(args, dict):
            raise ToolArgumentError("arguments must be an object")
        _, handler = self._tools[name]
        observation = handler(args)
        return {
            "tool": name,
            "args": args,
            "observation": observation,
            "observation_sha256": _sha(observation),
        }

    def _probe_overview(self, args: dict[str, Any]) -> dict[str, Any]:
        _only(args, ())
        facts = self.facts
        return {
            "as_of": facts["as_of"],
            "job": {
                "title": facts["job"]["title"],
                "level": facts["job"]["level"],
                "min_years": facts["job"]["min_years"],
            },
            "candidate": dict(facts["candidate"]),
            "counts": facts["counts"],
            "coverage": {
                "covered": facts["coverage"]["covered"],
                "total": facts["coverage"]["total"],
                "ratio": facts["coverage"]["ratio"],
                "uncovered": facts["coverage"]["uncovered"],
            },
            "stance": facts["stance"],
            "problem_codes": [row["code"] for row in facts["problems"]],
        }

    def _job_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        _only(args, ())
        return dict(self.facts["job"])

    def _candidate_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        _only(args, ())
        return dict(self.facts["candidate"])

    def _evidence_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        evidence_id = _require_str(args, "evidence_id")
        _only(args, ("evidence_id",))
        row = self._evidences.get(evidence_id)
        if row is None:
            raise ToolArgumentError(f"unknown evidence_id: {evidence_id}")
        return dict(row)

    def _target_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        target_id = _require_str(args, "target_id")
        _only(args, ("target_id",))
        row = self._targets.get(target_id)
        if row is None:
            raise ToolArgumentError(f"unknown target_id: {target_id}")
        return dict(row)

    def _gap_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        _only(args, ())
        facts = self.facts
        return {
            "rows": [dict(row) for row in facts["coverage"]["rows"]],
            "uncovered": list(facts["coverage"]["uncovered"]),
            "problems": [dict(row) for row in facts["problems"]],
        }

    def _source_lookup(self, args: dict[str, Any]) -> dict[str, Any]:
        source_id = _require_str(args, "source_id")
        _only(args, ("source_id",))
        if not source_id.startswith("S") or not source_id[1:].isdigit():
            raise ToolArgumentError("source_id must look like S1")
        position = int(source_id[1:]) - 1
        if position < 0 or position >= len(self.source_refs):
            raise ToolArgumentError(f"unknown source: {source_id}")
        return {"source_id": source_id, **self.source_refs[position]}
