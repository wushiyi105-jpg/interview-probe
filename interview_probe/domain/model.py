"""Runtime LLM transport and output parsing for interview_probe."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from interview_probe.domain.spec import DIMENSIONS, FORBIDDEN_PHRASES, LIMITS, OUTPUT_KEYS

SYSTEM_PROMPT = """你是一名面试官助手，任务是为候选人写面试追问题单。这是出题+追问，不是打分：
程序已经逐条扫描经历、判定 STAR 覆盖度、核算岗位要求覆盖，并给出**必答追问目标清单**，
你只负责把每个目标写成具体问题，说明为什么问、要听什么信号。

必须只输出一个 JSON 对象，键固定为 summary、questions、gap_notes、checks、risks。

硬规则：
1. questions 必须与输入 targets 一一对应：target_id、evidence_id、dimension、level
   全部照抄，不得增删目标、不得改维度、不得升降层级。每条 question 必须包含且只包含
   question_id、target_id、evidence_id、dimension、level、question、anchor、purpose、
   listen_for 九个键；question_id 用 Q1、Q2…且不重复。
2. summary（{smin}-{smax} 字）必须写明「经历 {n} 条」「岗位要求覆盖 {c}/{t} 项」
   「追问 {q} 个」「缺口 {k} 条」「结论：{stance}」。
3. 每条问题（{qmin}-{qmax} 字）必须以「？」结尾，问的是可验证的具体动作或数字，
   不得一次问三件事，不得问「你怎么看自己」这类笼统问题。
4. anchor（{amin}-{amax} 字）必须是该条经历 text 的原文连续片段，逐字照抄；
   岗位要求缺口类问题（dimension=REQUIREMENT）anchor 必须为空字符串。
5. purpose（{pmin}-{pmax} 字）说明这道题要补齐哪个维度、为什么必须问。
6. listen_for（{lmin}-{lmax} 字）写要听的具体信号，必须含「具体/例如/数字/边界/是否/能否」
   之类的观察提示，不能写「看候选人表现」。
7. gap_notes（{gmin}-{gmax} 条，每条 {gtmin}-{gtmax} 字）逐条说明程序提示的问题，
   每条必须带经历编号、岗位要求编号或数字锚点。
8. checks {kmin}-{kmax} 条（{ktmin}-{ktmax} 字）写面试前要核实的事项；risks {wmin}-{wmax} 条
   （{wtmin}-{wtmax} 字）写提问风险，例如经历久远、口径不清、本人贡献待确认。
9. 禁止出现：{forbidden}。不得给候选人打分、不得给录用建议、不得预测通过率。

可用维度：{dims}。层级由程序给定，不要自行调整。"""


class ModelConfigError(RuntimeError):
    """Raised when the model endpoint is not configured."""


class ModelTimeout(RuntimeError):
    """Raised when the upstream model call exceeds its deadline."""


class ModelHTTPError(RuntimeError):
    """Raised when the upstream model returns a non-2xx response."""


class ModelOutputError(RuntimeError):
    """Raised when the model output cannot be parsed into the required schema."""


@dataclass(frozen=True)
class ModelConfig:
    base_url: str
    model: str
    api_key: str
    timeout_seconds: float = 30.0


def build_messages(facts: dict[str, Any]) -> list[dict[str, str]]:
    """Build a single-shot prompt that carries the deterministic targets."""
    system = SYSTEM_PROMPT.format(
        smin=LIMITS["summary_min"],
        smax=LIMITS["summary_max"],
        n=facts["counts"]["evidences"],
        c=facts["counts"]["covered_requirements"],
        t=facts["counts"]["requirements"],
        q=facts["counts"]["targets"],
        k=facts["counts"]["problems"],
        stance=facts["stance"]["label"],
        qmin=LIMITS["question_min"],
        qmax=LIMITS["question_max"],
        amin=LIMITS["anchor_min"],
        amax=LIMITS["anchor_max"],
        pmin=LIMITS["purpose_min"],
        pmax=LIMITS["purpose_max"],
        lmin=LIMITS["listen_min"],
        lmax=LIMITS["listen_max"],
        gmin=LIMITS["gap_min"],
        gmax=LIMITS["gap_max"],
        gtmin=LIMITS["gap_text_min"],
        gtmax=LIMITS["gap_text_max"],
        kmin=LIMITS["check_min"],
        kmax=LIMITS["check_max"],
        ktmin=LIMITS["check_text_min"],
        ktmax=LIMITS["check_text_max"],
        wmin=LIMITS["risk_min"],
        wmax=LIMITS["risk_max"],
        wtmin=LIMITS["risk_text_min"],
        wtmax=LIMITS["risk_text_max"],
        forbidden="、".join(FORBIDDEN_PHRASES),
        dims="、".join(f"{key}={value}" for key, value in DIMENSIONS.items()),
    )
    payload = {
        "as_of": facts["as_of"],
        "job": facts["job"],
        "candidate": facts["candidate"],
        "evidences": [
            {
                "evidence_id": evidence["evidence_id"],
                "kind": evidence["kind"],
                "title": evidence["title"],
                "text": evidence["text"],
                "star": evidence["star"],
                "missing": evidence["missing"],
                "strength": evidence["strength"],
                "ownership": evidence["ownership"],
                "age_days": evidence["age_days"],
            }
            for evidence in facts["evidences"]
        ],
        "coverage": {
            "covered": facts["coverage"]["covered"],
            "total": facts["coverage"]["total"],
            "uncovered": facts["coverage"]["uncovered"],
            "rows": facts["coverage"]["rows"],
        },
        "targets": facts["targets"],
        "problems": facts["problems"],
        "stance": facts["stance"],
        "counts": facts["counts"],
    }
    user = (
        "以下是程序判定好的 STAR 覆盖、岗位要求覆盖与必答追问目标，"
        "请据此输出面试追问题单 JSON。target 与层级必须照抄，引文必须逐字。\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def build_agent_messages(facts: dict[str, Any]) -> list[dict[str, str]]:
    """Build the minimal initial context for tool-or-final agent mode.

    Unlike the single-shot prompt, this payload deliberately withholds evidence
    text, requirement text and coverage rows. The model must choose read-only
    tools to fetch the material it needs before writing anchors or gap notes.
    """
    system = build_messages(facts)[0]["content"]
    payload = {
        "as_of": facts["as_of"],
        "job": {
            "title": facts["job"]["title"],
            "level": facts["job"]["level"],
            "min_years": facts["job"]["min_years"],
        },
        "candidate": facts["candidate"],
        "counts": facts["counts"],
        "coverage": {
            "covered": facts["coverage"]["covered"],
            "total": facts["coverage"]["total"],
            "ratio": facts["coverage"]["ratio"],
            "uncovered": facts["coverage"]["uncovered"],
        },
        "targets": facts["targets"],
        "problems": facts["problems"],
    }
    user = (
        "这是 agent 取证模式。初始上下文只提供程序硬事实、追问目标与问题码，"
        "不提供经历原文、岗位要求明细和覆盖明细。\n"
        "你必须自己选择只读工具取证：写 anchor 前必须调用 evidence_detail 读取对应 "
        "evidence_id 的原文并逐字引用；写岗位缺口说明前必须调用 gap_detail 或 "
        "job_detail 读取要求原文。工具参数见工具清单的 args_schema，不得臆造未读取的原文。\n"
        "gap_notes 中必须逐字包含 problems 里每个阻断项的 token（如“个人贡献边界不清”"
        "“经历描述过薄”），不要用同义词替换，否则 G2-2 会失败。\n"
        "至少成功读取两个不同工具后才能提交终稿；每一步只输出一个 JSON 决策对象，"
        "不得把多个 tool 决策拼在一条消息里；要读多个对象就分多步，"
        "且不要重复读取已成功读取的同一对象。\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


class HttpTransport:
    """One-shot chat-completions client with explicit failure modes."""

    def __init__(self, config: ModelConfig) -> None:
        self.config = config
        self.requests = 0

    def complete(self, messages: list[dict[str, str]]) -> dict[str, Any]:
        body = json.dumps(
            {"model": self.config.model, "messages": messages, "temperature": 0},
            ensure_ascii=False,
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        api_key = (self.config.api_key or "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        request = urllib.request.Request(
            f"{self.config.base_url}/chat/completions",
            data=body,
            method="POST",
            headers=headers,
        )
        self.requests += 1
        try:
            with urllib.request.urlopen(request, timeout=self.config.timeout_seconds) as response:
                raw = response.read()
        except TimeoutError as exc:
            raise ModelTimeout("model call timed out") from exc
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:200]
            raise ModelHTTPError(f"model returned HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                raise ModelTimeout("model call timed out") from exc
            raise ModelHTTPError(f"model endpoint unreachable: {exc.reason}") from exc
        try:
            envelope = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ModelOutputError("model response is not JSON") from exc
        return parse_envelope(envelope)


def resolve_config() -> ModelConfig:
    """Resolve the effective configuration at call time, never from cached env."""
    from interview_probe.domain.ai_settings import effective_config

    return effective_config()


def probe_model(config: ModelConfig | None = None) -> dict[str, Any]:
    """Send the smallest possible chat call to prove the saved key works."""
    config = config or resolve_config()
    transport = HttpTransport(config)
    raw = transport.complete([{"role": "user", "content": 'Return JSON {"ok": true} only.'}])
    return {"status": "ok", "requests": transport.requests, "reply_keys": sorted(raw)}


def _parse_decision_text(text: str) -> dict[str, Any]:
    """Parse one JSON object, tolerating an explanation or duplicate fence.

    A real model may append a short explanation after the decision object, or
    repeat the same decision in a ```json fence.  Accept those, but reject two
    different JSON objects so a decision is never silently truncated.
    """
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as first:
        decoder = json.JSONDecoder()
        try:
            parsed, end = decoder.raw_decode(text)
        except json.JSONDecodeError:
            raise ModelOutputError(f"model content is not JSON: {first}") from first
        trailing = text[end:].strip()
        if trailing:
            body = trailing
            if body.startswith("```"):
                body = body[3:].lstrip()
                if body.startswith("json"):
                    body = body[4:].lstrip()
                if body.endswith("```"):
                    body = body[:-3].rstrip()
            if body.startswith("{"):
                try:
                    second = json.loads(body)
                except json.JSONDecodeError as exc:
                    raise ModelOutputError(
                        "model content has trailing invalid JSON"
                    ) from exc
                if second != parsed:
                    raise ModelOutputError(
                        "model content has multiple different JSON objects"
                    ) from first
            for extra in _iter_json_objects(body):
                if extra != parsed:
                    raise ModelOutputError(
                        "model content has multiple different JSON objects"
                    ) from first
    if not isinstance(parsed, dict):
        raise ModelOutputError("model content must be a JSON object")
    return parsed


def _iter_json_objects(text: str):
    """Yield every decodable JSON object in text, ignoring prose between them."""
    decoder = json.JSONDecoder()
    index = 0
    while index < len(text):
        start = text.find("{", index)
        if start < 0:
            return
        try:
            value, end = decoder.raw_decode(text[start:])
        except json.JSONDecodeError:
            index = start + 1
            continue
        if isinstance(value, dict):
            yield value
        index = start + max(end, 1)


def parse_envelope(envelope: Any) -> dict[str, Any]:
    if not isinstance(envelope, dict):
        raise ModelOutputError("envelope must be an object")
    choices = envelope.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ModelOutputError("envelope.choices must be a non-empty array")
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str) or not content.strip():
        raise ModelOutputError("message content must be a non-empty string")
    text = content.strip()
    if text.startswith("```"):
        text = text[3:].lstrip()
        if text.startswith("json"):
            text = text[4:].lstrip()
        if text.endswith("```"):
            text = text[:-3].rstrip()
    return _parse_decision_text(text)


def parse_output(payload: Any) -> dict[str, Any]:
    """Validate the top-level key set; deeper checks live in the gate."""
    if not isinstance(payload, dict):
        raise ModelOutputError("model output must be an object")
    keys = set(payload)
    missing = [key for key in OUTPUT_KEYS if key not in keys]
    extra = sorted(keys - set(OUTPUT_KEYS))
    if missing:
        raise ModelOutputError(f"model output missing keys: {missing}")
    if extra:
        raise ModelOutputError(f"model output has unexpected keys: {extra}")
    for key in ("questions", "gap_notes", "checks", "risks"):
        if not isinstance(payload[key], list) or not payload[key]:
            raise ModelOutputError(f"{key} must be a non-empty array")
    if not all(isinstance(item, dict) for item in payload["questions"]):
        raise ModelOutputError("questions items must be objects")
    for key in ("gap_notes", "checks", "risks"):
        if not all(isinstance(item, str) for item in payload[key]):
            raise ModelOutputError(f"{key} items must be strings")
    if not isinstance(payload["summary"], str) or not payload["summary"].strip():
        raise ModelOutputError("summary must be a non-empty string")
    return payload
