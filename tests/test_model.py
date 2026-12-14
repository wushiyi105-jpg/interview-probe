"""Model transport, prompt payload and parsing behaviour."""
from __future__ import annotations

import json
import urllib.error
from typing import Any

import pytest

from interview_probe.domain.ai_settings import effective_config
from interview_probe.domain.facts import build_facts
from interview_probe.domain.model import (
    HttpTransport,
    ModelConfig,
    ModelConfigError,
    ModelHTTPError,
    ModelOutputError,
    ModelTimeout,
    build_messages,
    parse_envelope,
    parse_output,
)
from tests.conftest import sample_case
from tests.fixture_model import valid_output


def facts() -> dict[str, Any]:
    return build_facts(sample_case())


def test_effective_config_from_env(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERVIEW_PROBE_DB", str(tmp_path / "settings.sqlite3"))
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9/v1/")
    monkeypatch.setenv("LLM_MODEL", "synthetic-model")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "7")
    config = effective_config()
    assert config.base_url == "http://127.0.0.1:9/v1"
    assert config.model == "synthetic-model"
    assert config.timeout_seconds == 7.0


def test_config_requires_base_and_model(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERVIEW_PROBE_DB", str(tmp_path / "settings.sqlite3"))
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    with pytest.raises(ModelConfigError):
        effective_config()


def test_config_rejects_bad_timeout(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERVIEW_PROBE_DB", str(tmp_path / "settings.sqlite3"))
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("LLM_MODEL", "m")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "soon")
    with pytest.raises(ModelConfigError):
        effective_config()


def test_messages_carry_targets_and_counts() -> None:
    payload = facts()
    messages = build_messages(payload)
    assert messages[0]["role"] == "system"
    assert "targets" in messages[1]["content"]
    body = json.loads(messages[1]["content"].split("\n", 1)[1])
    assert [item["target_id"] for item in body["targets"]] == [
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
    assert body["counts"]["targets"] == 10
    assert body["evidences"][1]["ownership"] == "weak"


def test_prompt_states_forbidden_phrases() -> None:
    messages = build_messages(facts())
    assert "打分" in messages[0]["content"]
    assert "不得给候选人打分" in messages[0]["content"]


def test_parse_envelope_accepts_fenced_json() -> None:
    output = valid_output(facts())
    content = "```json\n" + json.dumps(output, ensure_ascii=False) + "\n```"
    envelope = {"choices": [{"message": {"content": content}}]}
    assert parse_envelope(envelope)["questions"]


def test_parse_envelope_rejects_empty_content() -> None:
    with pytest.raises(ModelOutputError):
        parse_envelope({"choices": [{"message": {"content": "  "}}]})


def test_parse_envelope_rejects_bad_choices() -> None:
    with pytest.raises(ModelOutputError):
        parse_envelope({"choices": []})


def test_parse_output_key_set() -> None:
    output = valid_output(facts())
    assert parse_output(output) is output
    broken = dict(output)
    broken.pop("risks")
    with pytest.raises(ModelOutputError) as excinfo:
        parse_output(broken)
    assert "risks" in str(excinfo.value)


def test_parse_output_rejects_extra_key() -> None:
    output = valid_output(facts())
    output["score"] = 90
    with pytest.raises(ModelOutputError) as excinfo:
        parse_output(output)
    assert "score" in str(excinfo.value)


def test_parse_output_rejects_empty_questions() -> None:
    output = valid_output(facts())
    output["questions"] = []
    with pytest.raises(ModelOutputError):
        parse_output(output)


def test_parse_output_rejects_non_object_question() -> None:
    output = valid_output(facts())
    output["questions"] = ["Q1"]
    with pytest.raises(ModelOutputError):
        parse_output(output)


def test_transport_success(model_server: str, model_state: Any) -> None:
    model_state.payload = valid_output(facts())
    transport = HttpTransport(
        ModelConfig(base_url=model_server, model="synthetic", api_key="k")
    )
    raw = transport.complete(build_messages(facts()))
    assert transport.requests == 1
    assert raw["summary"]
    assert model_state.last_messages[0]["role"] == "system"


def test_transport_http_error(model_server: str, model_state: Any) -> None:
    model_state.status = 500
    transport = HttpTransport(
        ModelConfig(base_url=model_server, model="synthetic", api_key="k")
    )
    with pytest.raises(ModelHTTPError):
        transport.complete(build_messages(facts()))


def test_transport_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise TimeoutError("slow")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    transport = HttpTransport(
        ModelConfig(base_url="http://127.0.0.1:9", model="m", api_key="k", timeout_seconds=1)
    )
    with pytest.raises(ModelTimeout):
        transport.complete(build_messages(facts()))


def test_transport_unreachable(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise urllib.error.URLError("refused")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    transport = HttpTransport(
        ModelConfig(base_url="http://127.0.0.1:9", model="m", api_key="k")
    )
    with pytest.raises(ModelHTTPError):
        transport.complete(build_messages(facts()))
