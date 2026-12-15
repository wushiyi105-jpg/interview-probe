"""Agent tool-or-final, replay, BYOK and multi-page UI tests."""

from __future__ import annotations

import copy
import json

import pytest
from fastapi.testclient import TestClient

from interview_probe.domain.ai_settings import (
    apply_env,
    effective_config,
    save_settings,
    seal,
    settings_view,
    unseal,
)
from interview_probe.domain.engine import TamperError, confirm_sheet, run_agent_sheet
from interview_probe.domain.facts import FactsError
from interview_probe.domain.model import (
    HttpTransport,
    ModelConfig,
    ModelOutputError,
    build_agent_messages,
    parse_envelope,
)
from interview_probe.domain.plan import PlanError
from interview_probe.domain.plan import run_agent_plan as plan_steps
from interview_probe.domain.store import Store
from interview_probe.domain.tools import ToolArgumentError, ToolRegistry
from interview_probe.iface.web import app
from tests.conftest import sample_case


def _config(base: str) -> ModelConfig:
    return ModelConfig(base_url=base, model="synthetic", api_key="synthetic-key")


def _case():
    return sample_case()


def _refs(case):
    return [
        {"name": item["name"].strip(), "version": item["version"].strip()}
        for item in case["sources"]
    ]


def test_agent_prompt_withholds_raw_evidence_but_lists_targets():
    from interview_probe.domain.facts import build_facts

    case = _case()
    facts = build_facts(case)
    messages = build_agent_messages(facts)
    user = messages[1]["content"]
    assert "2024 年接手供应链库存看板" not in user
    assert "E01:JUDGEMENT" in user
    assert "岗位要求明细" in user
    assert len(messages) == 2


def test_final_gate_rejection_retries_with_feedback():
    from interview_probe.domain.facts import build_facts
    from tests.fixture_model import valid_output

    case = _case()
    facts = build_facts(case)
    good = valid_output(facts)
    bad = copy.deepcopy(good)
    bad["questions"][0]["level"] = 99
    seen_feedback: list[str] = []

    def decide(state, trace):
        seen_feedback.append(state["feedback"])
        call = len(seen_feedback)
        if call == 1:
            return {"action": "tool", "tool": "probe_overview", "args": {}, "reason": "总览"}
        if call == 2:
            return {
                "action": "tool",
                "tool": "evidence_detail",
                "args": {"evidence_id": "E01"},
                "reason": "取原文",
            }
        if call == 3:
            return {"action": "final", "output": bad, "reason": "错误终稿"}
        return {"action": "final", "output": good, "reason": "修正终稿"}

    output, trace = plan_steps(facts, _refs(case), decide)
    assert output == good
    assert [item["step"] for item in trace] == [1, 2, 3]
    assert trace[-1]["action"] == "final"
    assert "G6-2" in seen_feedback[3]
    assert seen_feedback[0] == ""


def test_json_fence_is_accepted():
    envelope = {
        "choices": [
            {
                "message": {
                    "content": '```json\n{"action": "final", "output": {"ok": true}}\n```'
                }
            }
        ]
    }
    assert parse_envelope(envelope)["output"] == {"ok": True}


def test_trailing_second_json_is_rejected_even_after_prose():
    envelope = {
        "choices": [
            {
                "message": {
                    "content": (
                        '{"action":"tool","tool":"evidence_detail",'
                        '"args":{"evidence_id":"E01"},"reason":"first"}\n\n'
                        'assistant{"action":"tool","tool":"job_detail",'
                        '"args":{},"reason":"second"}'
                    )
                }
            }
        ]
    }
    with pytest.raises(ModelOutputError, match="multiple different JSON objects"):
        parse_envelope(envelope)


def test_invalid_facts_do_not_create_store(tmp_path, monkeypatch):
    monkeypatch.setenv("INTERVIEW_PROBE_DB", str(tmp_path / "t3.sqlite3"))
    case = _case()
    del case["facts"]["job"]
    with pytest.raises(FactsError):
        run_agent_sheet(case)
    assert not (tmp_path / "t3.sqlite3").exists()


def test_tools_are_disjoint_and_reject_unknown():
    from interview_probe.domain.facts import build_facts

    case = _case()
    reg = ToolRegistry(build_facts(case), _refs(case))
    assert len(reg.describe()) == 7
    with pytest.raises(ToolArgumentError):
        reg.call("evidence_detail", {"evidence_id": "E-99"})
    with pytest.raises(ToolArgumentError):
        reg.call("source_lookup", {"source_id": "S9"})
    with pytest.raises(ToolArgumentError):
        reg.call("probe_overview", {"extra": 1})


def test_unknown_tool_aborts_plan():
    case = _case()
    from interview_probe.domain.facts import build_facts

    def decide(state, trace):
        return {"action": "tool", "tool": "drop_table", "args": {}, "reason": "probe"}

    with pytest.raises(PlanError):
        plan_steps(build_facts(case), _refs(case), decide)


def test_final_before_any_tool_aborts_plan():
    from interview_probe.domain.facts import build_facts
    from tests.fixture_model import valid_output

    case = _case()
    facts = build_facts(case)
    output = valid_output(facts)

    def decide(state, trace):
        return {"action": "final", "output": output, "reason": "直接给答案"}

    with pytest.raises(PlanError):
        plan_steps(facts, _refs(case), decide)


def test_agent_requires_two_distinct_tools():
    from interview_probe.domain.facts import build_facts
    from tests.fixture_model import valid_output

    case = _case()
    facts = build_facts(case)
    output = valid_output(facts)
    calls = {"n": 0}

    def decide(state, trace):
        calls["n"] += 1
        if calls["n"] <= 2:
            return {"action": "tool", "tool": "probe_overview", "args": {}, "reason": "总览"}
        return {"action": "final", "output": output, "reason": "结论"}

    with pytest.raises(PlanError):
        run_agent_sheet(case, decide=decide, store=Store(":memory:"))


def test_agent_http_happy_path_and_plan_digest(model_state, model_server, tmp_path):
    from interview_probe.domain.facts import build_facts
    from tests.fixture_model import valid_output

    case = _case()
    output = valid_output(build_facts(case))
    model_state.enqueue(
        {"action": "tool", "tool": "probe_overview", "args": {}, "reason": "先看总览"}
    )
    model_state.enqueue(
        {
            "action": "tool",
            "tool": "evidence_detail",
            "args": {"evidence_id": "E01"},
            "reason": "看经历",
        }
    )
    model_state.enqueue({"action": "final", "output": output, "reason": "组织题单"})
    db = tmp_path / "agent.sqlite3"
    result = run_agent_sheet(case, transport=HttpTransport(_config(model_server)), store=Store(db))
    plan = result["record"]["payload"]["plan"]
    assert plan["tool_calls"] == 2
    assert plan["step_count"] == 3
    assert plan["tools"] == ["probe_overview", "evidence_detail"]
    assert result["digests"]["plan_sha256"]
    assert result["http_requests"] == 3
    confirmed = confirm_sheet(result["digests"]["review_id"], store=Store(db))
    assert confirmed["status"] == "confirmed"


def test_confirm_replays_tools_and_rejects_tamper(model_state, model_server, tmp_path):
    from interview_probe.domain.facts import build_facts
    from tests.fixture_model import valid_output

    case = _case()
    output = valid_output(build_facts(case))
    model_state.enqueue(
        {"action": "tool", "tool": "gap_detail", "args": {}, "reason": "看缺口"}
    )
    model_state.enqueue(
        {
            "action": "tool",
            "tool": "evidence_detail",
            "args": {"evidence_id": "E02"},
            "reason": "看经历",
        }
    )
    model_state.enqueue({"action": "final", "output": output, "reason": "成稿"})
    db = tmp_path / "tamper.sqlite3"
    result = run_agent_sheet(case, transport=HttpTransport(_config(model_server)), store=Store(db))
    record = Store(db).get(result["digests"]["review_id"])
    assert record is not None
    record["payload"]["plan"]["trace"][0]["observation_sha256"] = "0" * 64
    Store(db).upsert(record, record["markdown"], record["edits"])
    with pytest.raises(TamperError):
        confirm_sheet(result["digests"]["review_id"], store=Store(db))


def test_byok_seal_save_and_apply_env(tmp_path, monkeypatch):
    monkeypatch.setenv("INTERVIEW_PROBE_DB", str(tmp_path / "settings.sqlite3"))
    monkeypatch.setenv("INTERVIEW_PROBE_SETTINGS_SECRET", "unit-test-secret")
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    token = seal("sk-unit-12345678")
    assert unseal(token) == "sk-unit-12345678"
    view = save_settings("https://api.example.com/v1", "glm-4.6", "sk-unit-12345678")
    assert view["key_masked"].endswith("5678")
    assert "sk-unit" not in view["key_masked"]
    stored = settings_view()
    assert "sk-unit" not in json.dumps(stored, ensure_ascii=False)
    apply_env()
    import os

    assert "LLM_API_KEY" not in os.environ
    config = effective_config()
    assert config.api_key == "sk-unit-12345678"
    assert stored["fields"]["api_key"]["source"] == "database"


def test_seven_pages_and_static(tmp_path, monkeypatch):
    monkeypatch.setenv("INTERVIEW_PROBE_DB", str(tmp_path / "web.sqlite3"))
    client = TestClient(app)
    for path in ("/", "/workbench", "/method", "/assistant", "/settings", "/about"):
        response = client.get(path)
        assert response.status_code == 200, path
    assert client.get("/static/app.css").status_code == 200
    assert client.get("/healthz").json()["status"] == "ok"


def test_agent_endpoint_maps_model_errors(tmp_path, monkeypatch):
    monkeypatch.setenv("INTERVIEW_PROBE_DB", str(tmp_path / "web2.sqlite3"))
    client = TestClient(app)
    response = client.post("/agent/reports", json=_case())
    assert response.status_code in (409, 503)
    assert "detail" in response.json()


def test_detail_and_confirm_routes(model_state, model_server, tmp_path, monkeypatch):
    from interview_probe.domain.facts import build_facts
    from tests.fixture_model import valid_output

    monkeypatch.setenv("INTERVIEW_PROBE_DB", str(tmp_path / "web3.sqlite3"))
    case = _case()
    output = valid_output(build_facts(case))
    model_state.enqueue({"action": "tool", "tool": "job_detail", "args": {}, "reason": "看岗位"})
    model_state.enqueue(
        {
            "action": "tool",
            "tool": "gap_detail",
            "args": {},
            "reason": "看目标",
        }
    )
    model_state.enqueue({"action": "final", "output": output, "reason": "成稿"})
    result = run_agent_sheet(case, transport=HttpTransport(_config(model_server)), store=Store())
    client = TestClient(app)
    detail = client.get(f"/reports/{result['digests']['review_id']}/page")
    assert detail.status_code == 200
    assert "分层追问清单" in detail.text
    confirmed = client.post(
        f"/reports/{result['digests']['review_id']}/confirm-page", follow_redirects=False
    )
    assert confirmed.status_code == 303
