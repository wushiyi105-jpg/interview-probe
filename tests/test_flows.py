"""End-to-end flows: model run, persistence, edits, confirmation, CLI and Web."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from interview_probe.domain.engine import (
    ConfirmedVersionError,
    EditsRejected,
    GateFailure,
    SheetNotFound,
    TamperError,
    apply_edits,
    confirm_sheet,
    run_sheet,
)
from interview_probe.domain.facts import build_facts
from interview_probe.domain.model import (
    HttpTransport,
    ModelConfig,
    ModelConfigError,
    ModelOutputError,
)
from interview_probe.domain.store import Store
from interview_probe.iface.cli import app as cli_app
from interview_probe.iface.web import app as web_app
from tests.conftest import ModelState, sample_case
from tests.fixture_model import valid_output

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PATH = ROOT / "examples" / "interview-probe-case.json"
runner = CliRunner()


def transport_for(base_url: str) -> HttpTransport:
    return HttpTransport(ModelConfig(base_url=base_url, model="synthetic", api_key="test"))


def test_run_persists_validated_sheet(
    model_server: str, model_state: ModelState, tmp_path: Path
) -> None:
    model_state.payload = valid_output(build_facts(sample_case()))
    store = Store(tmp_path / "sheets.sqlite3")
    result = run_sheet(sample_case(), transport_for(model_server), store=store)
    assert result["status"] == "model_validated"
    assert result["gate"]["passed"] is True
    assert result["gate"]["checks_count"] == 20
    assert result["http_requests"] == 1
    assert result["digests"]["review_id"].startswith("IP-")
    stored = store.get(result["digests"]["review_id"])
    assert stored is not None
    assert stored["status"] == "model_validated"
    assert stored["target_count"] == 10
    assert stored["blocking"] == 2
    assert "## 5. 面试追问题单" in stored["markdown"]
    assert store.summary()["sheets"] == 1


def test_run_writes_synthetic_evidence(
    model_server: str,
    model_state: ModelState,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    facts = build_facts(sample_case())
    model_state.payload = valid_output(facts)
    evidence_path = tmp_path / "evidence.json"
    monkeypatch.setenv("INTERVIEW_PROBE_SYNTHETIC_EVIDENCE", str(evidence_path))
    result = run_sheet(
        sample_case(), transport_for(model_server), store=Store(tmp_path / "db.sqlite3")
    )
    data = json.loads(evidence_path.read_text(encoding="utf-8"))
    assert data["synthetic"] is True
    assert data["model_run_status"] == "model_validated"
    assert data["gate_checks"] == 20
    assert data["counts"]["targets"] == 10
    assert data["review_id"] == result["digests"]["review_id"]
    assert data["sheet_bytes"] == len(result["markdown"].encode("utf-8"))


def test_run_without_model_config_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    with pytest.raises(ModelConfigError):
        run_sheet(sample_case(), store=Store(tmp_path / "db.sqlite3"))


def test_gate_failure_is_persisted(
    model_server: str, model_state: ModelState, tmp_path: Path
) -> None:
    broken = valid_output(build_facts(sample_case()))
    broken["summary"] = "太短"
    model_state.payload = broken
    store = Store(tmp_path / "db.sqlite3")
    with pytest.raises(GateFailure) as excinfo:
        run_sheet(sample_case(), transport_for(model_server), store=store)
    assert "G1-1" in excinfo.value.gate["failed"]
    stored = store.get(excinfo.value.review_id)
    assert stored is not None
    assert stored["status"] == "gate_failed"


def test_invalid_model_output_raises(
    model_server: str, model_state: ModelState, tmp_path: Path
) -> None:
    model_state.payload = {"summary": "只有摘要"}
    with pytest.raises(ModelOutputError):
        run_sheet(sample_case(), transport_for(model_server), store=Store(tmp_path / "db.sqlite3"))


def test_edit_creates_new_version(
    model_server: str, model_state: ModelState, tmp_path: Path
) -> None:
    model_state.payload = valid_output(build_facts(sample_case()))
    store = Store(tmp_path / "db.sqlite3")
    result = run_sheet(sample_case(), transport_for(model_server), store=store)
    review_id = result["digests"]["review_id"]
    checks = result["output"]["checks"] + ["补充核对授权材料与项目区间是否一致。"]
    outcome = apply_edits(review_id, {"checks": checks}, store=store)
    assert outcome["version"] == 2
    assert outcome["status"] == "edited"
    assert outcome["edits"]


def test_edit_rejects_unknown_key(
    model_server: str, model_state: ModelState, tmp_path: Path
) -> None:
    model_state.payload = valid_output(build_facts(sample_case()))
    store = Store(tmp_path / "db.sqlite3")
    result = run_sheet(sample_case(), transport_for(model_server), store=store)
    with pytest.raises(EditsRejected):
        apply_edits(result["digests"]["review_id"], {"score": 88}, store=store)


def test_edit_unknown_id_raises(tmp_path: Path) -> None:
    with pytest.raises(SheetNotFound):
        apply_edits(
            "IP-NOPE",
            {"checks": ["面试前核对授权材料与经历时间线。"]},
            store=Store(tmp_path / "db.sqlite3"),
        )


def test_confirm_and_lock(
    model_server: str, model_state: ModelState, tmp_path: Path
) -> None:
    model_state.payload = valid_output(build_facts(sample_case()))
    store = Store(tmp_path / "db.sqlite3")
    result = run_sheet(sample_case(), transport_for(model_server), store=store)
    review_id = result["digests"]["review_id"]
    confirmed = confirm_sheet(review_id, store=store)
    assert confirmed["status"] == "confirmed"
    assert confirm_sheet(review_id, store=store)["status"] == "confirmed"
    with pytest.raises(ConfirmedVersionError):
        apply_edits(review_id, {"checks": result["output"]["checks"]}, store=store)


def test_tamper_detection(
    model_server: str, model_state: ModelState, tmp_path: Path
) -> None:
    model_state.payload = valid_output(build_facts(sample_case()))
    db = tmp_path / "db.sqlite3"
    store = Store(db)
    result = run_sheet(sample_case(), transport_for(model_server), store=store)
    review_id = result["digests"]["review_id"]
    with sqlite3.connect(db) as conn:
        row = conn.execute(
            "SELECT payload FROM sheets WHERE review_id = ?", (review_id,)
        ).fetchone()
        payload = json.loads(row[0])
        payload["output"]["summary"] = payload["output"]["summary"] + "（被改动）"
        conn.execute(
            "UPDATE sheets SET payload = ? WHERE review_id = ?",
            (json.dumps(payload, ensure_ascii=False), review_id),
        )
    with pytest.raises(TamperError):
        confirm_sheet(review_id, store=Store(db))


def _env(monkeypatch: pytest.MonkeyPatch, base_url: str, db: Path) -> None:
    monkeypatch.setenv("LLM_BASE_URL", base_url)
    monkeypatch.setenv("LLM_MODEL", "synthetic")
    monkeypatch.setenv("LLM_API_KEY", "test")
    monkeypatch.setenv("INTERVIEW_PROBE_DB", str(db))


def test_cli_round_trip(
    model_server: str,
    model_state: ModelState,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model_state.payload = valid_output(build_facts(sample_case()))
    _env(monkeypatch, model_server, tmp_path / "db.sqlite3")
    draft = tmp_path / "draft.json"
    intake = runner.invoke(cli_app, ["intake", "-i", str(SAMPLE_PATH), "-o", str(draft)])
    assert intake.exit_code == 0, intake.output
    run = runner.invoke(
        cli_app, ["run", "-i", str(SAMPLE_PATH), "-s", str(tmp_path / "sheet.md")]
    )
    assert run.exit_code == 0, run.output
    assert "门禁 20 项全部通过" in run.output
    record_line = [line for line in run.output.splitlines() if "题单完成" in line][0]
    review_id = record_line.rsplit("：", 1)[1].strip()
    assert review_id.startswith("IP-")
    history = runner.invoke(cli_app, ["history"])
    assert history.exit_code == 0
    assert review_id in history.output
    show = runner.invoke(cli_app, ["show", review_id])
    assert show.exit_code == 0
    export = runner.invoke(cli_app, ["export", review_id, "-o", str(tmp_path / "out.md")])
    assert export.exit_code == 0
    doctor = runner.invoke(cli_app, ["doctor"])
    assert doctor.exit_code == 0
    confirm = runner.invoke(cli_app, ["confirm", review_id])
    assert confirm.exit_code == 0


def test_cli_missing_model_exit_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.setenv("INTERVIEW_PROBE_DB", str(tmp_path / "db.sqlite3"))
    run = runner.invoke(cli_app, ["run", "-i", str(SAMPLE_PATH)])
    assert run.exit_code == 3


def test_web_surface(
    model_server: str,
    model_state: ModelState,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _env(monkeypatch, model_server, tmp_path / "db.sqlite3")
    client = TestClient(web_app)
    model_state.payload = valid_output(build_facts(sample_case()))
    assert client.get("/").status_code == 200
    assert client.get("/healthz").json()["status"] == "ok"
    assert client.get("/sample").json()["case_id"] == "interview-probe-synthetic-001"
    bad = sample_case()
    bad["sources"] = []
    assert client.post("/intake", json=bad).status_code == 422
    created = client.post("/reports", json=sample_case())
    assert created.status_code == 200, created.text
    review_id = created.json()["review_id"]
    assert review_id.startswith("IP-")
    listed = client.get("/reports").json()
    assert listed["summary"]["sheets"] == 1
    assert client.get(f"/reports/{review_id}").status_code == 200
    assert client.get(f"/reports/{review_id}/page").status_code == 200
    sheet = client.get(f"/reports/{review_id}/sheet")
    assert sheet.status_code == 200
    assert sheet.text.startswith("#")
    assert client.get("/reports/IP-MISSING").status_code == 404
    confirm = client.post(f"/reports/{review_id}/confirm")
    assert confirm.status_code == 200
    edit = client.post(
        f"/reports/{review_id}/edits", json={"checks": ["面试前核对授权材料与时间线。"]}
    )
    assert edit.status_code == 409


def test_web_model_unavailable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.setenv("INTERVIEW_PROBE_DB", str(tmp_path / "db.sqlite3"))
    client = TestClient(web_app)
    assert client.post("/reports", json=sample_case()).status_code == 503
