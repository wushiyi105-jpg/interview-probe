"""FastAPI entry point for interview_probe."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from interview_probe import __version__
from interview_probe.domain.ai_settings import (
    clear_key,
    probe_saved,
    save_settings,
    settings_view,
)
from interview_probe.domain.engine import (
    CaseValidationError,
    ConfirmedVersionError,
    EditsRejected,
    GateFailure,
    SheetNotFound,
    TamperError,
    apply_edits,
    build_draft,
    build_facts,
    confirm_sheet,
    run_agent_sheet,
    run_sheet,
)
from interview_probe.domain.facts import FactsError
from interview_probe.domain.model import (
    ModelConfigError,
    ModelHTTPError,
    ModelOutputError,
    ModelTimeout,
)
from interview_probe.domain.plan import PlanError
from interview_probe.domain.spec import DIFFERENCE, GATE_CHECKS
from interview_probe.domain.store import Store
from interview_probe.domain.tools import ToolRegistry

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[2]
app = FastAPI(title="面试出题", version=__version__)
templates = Jinja2Templates(directory=str(ROOT / "templates"))
app.mount("/static", StaticFiles(directory=str(ROOT / "static")), name="static")


def _record_json(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "review_id": record["review_id"],
        "case_id": record["case_id"],
        "version": record["version"],
        "status": record["status"],
        "target_count": record["target_count"],
        "blocking": record["blocking"],
        "updated_at": record["updated_at"],
        "digests": record["payload"]["digests"],
        "output": record["payload"]["output"],
        "gate": record["payload"]["gate"],
        "facts": record["payload"]["facts"],
        "stage": record["payload"].get("stage", "base"),
        "edited": record["payload"].get("edited", False),
        "edit_log": record["payload"].get("edit_log", []),
        "plan": record["payload"].get("plan") or {},
        "markdown": record["markdown"],
    }


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    store = Store()
    records = store.list_sheets()
    summary = store.summary()
    return templates.TemplateResponse(
        request=request,
        name="landing.html",
        context={
            "title": "面试出题",
            "version": __version__,
            "difference": DIFFERENCE,
            "model_task": "围绕候选人经历证据生成有层次的STAR追问",
            "artifact": "经历驱动面试追问题单",
            "summary": summary,
            "records": records,
            "gate_checks": GATE_CHECKS,
        },
    )


@app.post("/intake")
def intake(case: dict[str, Any]) -> dict[str, Any]:
    try:
        return build_draft(case)
    except CaseValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/reports")
def create_statement(case: dict[str, Any]) -> JSONResponse:
    try:
        result = run_sheet(case, store=Store())
    except (CaseValidationError, FactsError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ModelConfigError as exc:
        raise HTTPException(status_code=503, detail=f"model not configured: {exc}") from exc
    except ModelOutputError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except (ModelTimeout, ModelHTTPError) as exc:
        raise HTTPException(status_code=502, detail=f"model call failed: {exc}") from exc
    except GateFailure as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "gate failed",
                "failed": exc.gate["failed"],
                "review_id": exc.review_id,
            },
        ) from exc
    return JSONResponse(
        {
            "review_id": result["digests"]["review_id"],
            "status": result["status"],
            "version": result["version"],
            "gate": result["gate"],
            "digests": result["digests"],
            "markdown": result["markdown"],
        }
    )


@app.get("/reports")
def list_sheets() -> dict[str, Any]:
    store = Store()
    return {
        "statements": [_record_json(record) for record in store.list_sheets()],
        "summary": store.summary(),
    }


@app.get("/reports/{review_id}")
def get_statement(review_id: str) -> dict[str, Any]:
    record = Store().get(review_id)
    if record is None:
        raise HTTPException(status_code=404, detail="statement not found")
    return _record_json(record)


@app.get("/reports/{review_id}/page", response_class=HTMLResponse)
def statement_page(request: Request, review_id: str) -> HTMLResponse:
    record = Store().get(review_id)
    if record is None:
        raise HTTPException(status_code=404, detail="statement not found")
    payload = record["payload"]
    return templates.TemplateResponse(
        request=request,
        name="detail.html",
        context={
            "title": f"对照说明 {review_id}",
            "version": __version__,
            "record": record,
            "output": payload["output"],
            "facts": payload["facts"],
            "gate": payload["gate"],
            "plan": payload.get("plan") or {},
            "digests": payload["digests"],
        },
    )


@app.get("/reports/{review_id}/sheet", response_class=PlainTextResponse)
def statement_sheet(review_id: str) -> PlainTextResponse:
    record = Store().get(review_id)
    if record is None:
        raise HTTPException(status_code=404, detail="statement not found")
    return PlainTextResponse(record["markdown"], media_type="text/markdown; charset=utf-8")


@app.post("/reports/{review_id}/edits")
def edit_statement(review_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    try:
        result = apply_edits(review_id, patch, store=Store())
    except SheetNotFound as exc:
        raise HTTPException(status_code=404, detail="statement not found") from exc
    except ConfirmedVersionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except EditsRejected as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GateFailure as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "gate failed",
                "failed": exc.gate["failed"],
                "review_id": exc.review_id,
            },
        ) from exc
    return {
        "review_id": result["digests"]["review_id"],
        "version": result["version"],
        "status": result["status"],
        "gate": result["gate"],
        "edits": result["edits"],
    }


@app.post("/reports/{review_id}/confirm")
def confirm(review_id: str) -> dict[str, Any]:
    try:
        record = confirm_sheet(review_id, store=Store())
    except SheetNotFound as exc:
        raise HTTPException(status_code=404, detail="statement not found") from exc
    except TamperError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "review_id": record["review_id"],
        "version": record["version"],
        "status": record["status"],
        "digests": record["payload"]["digests"],
    }


@app.get("/workbench", response_class=HTMLResponse)
def workbench(request: Request) -> HTMLResponse:
    sample = (REPO_ROOT / "examples" / "interview-probe-case.json").read_text(encoding="utf-8")
    return templates.TemplateResponse(
        request=request,
        name="workbench.html",
        context={
            "title": "工作台 · 面试出题",
            "version": __version__,
            "sample": sample,
            "gate_checks": GATE_CHECKS,
        },
    )


@app.get("/method", response_class=HTMLResponse)
def method(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="method.html",
        context={"title": "方法 · 面试出题", "version": __version__, "gate_checks": GATE_CHECKS},
    )


@app.get("/assistant", response_class=HTMLResponse)
def assistant(request: Request) -> HTMLResponse:
    case = json.loads(
        (REPO_ROOT / "examples" / "interview-probe-case.json").read_text(encoding="utf-8")
    )
    facts = build_facts(case)
    refs = [
        {"name": item["name"].strip(), "version": item["version"].strip()}
        for item in case["sources"]
    ]
    tools = ToolRegistry(facts, refs).describe()
    return templates.TemplateResponse(
        request=request,
        name="assistant.html",
        context={"title": "模型助手 · 面试出题", "version": __version__, "tools": tools},
    )


@app.get("/about", response_class=HTMLResponse)
def about(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="about.html",
        context={"title": "可靠性 · 面试出题", "version": __version__, "gate_checks": GATE_CHECKS},
    )


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="settings.html",
        context={"title": "设置 · 面试出题", "version": __version__},
    )


@app.get("/api/settings")
def get_settings() -> dict[str, Any]:
    return settings_view()


@app.post("/api/settings")
def post_settings(body: dict[str, Any]) -> dict[str, Any]:
    base_url = str(body.get("base_url", "")).strip()
    model = str(body.get("model", "")).strip()
    if not base_url or not model:
        raise HTTPException(status_code=422, detail="base_url and model are required")
    raw_key = body.get("api_key")
    key = str(raw_key).strip() if isinstance(raw_key, str) and raw_key.strip() else None
    return save_settings(base_url, model, key)


@app.delete("/api/settings")
def delete_settings() -> dict[str, Any]:
    return clear_key()


@app.post("/api/settings/probe")
def probe_settings() -> dict[str, Any]:
    try:
        return probe_saved()
    except ModelConfigError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (ModelTimeout, ModelHTTPError, ModelOutputError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/agent/reports")
def create_agent_report(case: dict[str, Any]) -> dict[str, Any]:
    try:
        result = run_agent_sheet(case, store=Store())
    except (CaseValidationError, FactsError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ModelConfigError as exc:
        raise HTTPException(status_code=503, detail=f"model not configured: {exc}") from exc
    except ModelOutputError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except (ModelTimeout, ModelHTTPError) as exc:
        raise HTTPException(status_code=502, detail=f"model call failed: {exc}") from exc
    except PlanError as exc:
        raise HTTPException(status_code=409, detail=f"plan error: {exc}") from exc
    except GateFailure as exc:
        raise HTTPException(
            status_code=409, detail={"message": "gate failed", "failed": exc.gate["failed"]}
        ) from exc
    plan = result["record"]["payload"].get("plan") or {}
    return {
        "review_id": result["digests"]["review_id"],
        "status": result["status"],
        "version": result["version"],
        "gate": result["gate"],
        "digests": result["digests"],
        "facts": {"counts": result["facts"]["counts"]},
        "agent_plan": {
            "step_count": plan.get("step_count"),
            "tool_calls": plan.get("tool_calls"),
            "tools": plan.get("tools", []),
        },
        "http_requests": result.get("http_requests"),
    }


@app.post("/reports/{review_id}/confirm-page")
def confirm_page(review_id: str) -> RedirectResponse:
    try:
        confirm_sheet(review_id, store=Store())
    except SheetNotFound as exc:
        raise HTTPException(status_code=404, detail="statement not found") from exc
    except TamperError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return RedirectResponse(url=f"/reports/{review_id}/page", status_code=303)


@app.get("/sample")
def sample() -> dict[str, Any]:
    path = REPO_ROOT / "examples" / "interview-probe-case.json"
    return json.loads(path.read_text(encoding="utf-8"))


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "version": __version__}
