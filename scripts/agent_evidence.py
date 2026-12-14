"""Generate interview-probe agent evidence over synthetic HTTP (CI only; no real key)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from interview_probe.domain.engine import run_agent_sheet  # noqa: E402
from interview_probe.domain.facts import build_facts  # noqa: E402
from interview_probe.domain.model import HttpTransport, ModelConfig  # noqa: E402
from interview_probe.domain.store import Store  # noqa: E402
from tests.fixture_model import valid_output  # noqa: E402

CASE = json.loads((ROOT / "examples" / "interview-probe-case.json").read_text(encoding="utf-8"))
OUTPUT = valid_output(build_facts(CASE))
STEPS = [
    {"action": "tool", "tool": "probe_overview", "args": {}, "reason": "先看总览"},
    {
        "action": "tool",
        "tool": "evidence_detail",
        "args": {"evidence_id": "E-99"},
        "reason": "故意读取不存在经历，验证失败恢复",
    },
    {"action": "tool", "tool": "gap_detail", "args": {}, "reason": "看要求缺口"},
    {"action": "final", "output": OUTPUT, "reason": "组织追问题单"},
]
COUNT = {"n": 0}
REQUESTS: list[dict[str, Any]] = []
RESPONSES: list[dict[str, Any]] = []


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        body = json.loads(raw.decode("utf-8"))
        step = STEPS[min(COUNT["n"], len(STEPS) - 1)]
        COUNT["n"] += 1
        REQUESTS.append(
            {
                "path": self.path,
                "headers": {
                    key.lower(): value
                    for key, value in self.headers.items()
                    if key.lower() in {"authorization", "content-type"}
                },
                "body": body,
            }
        )
        response = {
            "id": "chatcmpl-synthetic",
            "object": "chat.completion",
            "choices": [
                {
                    "index": 0,
                    "message": {"content": json.dumps(step, ensure_ascii=False)},
                }
            ],
        }
        RESPONSES.append(response)
        encoded = json.dumps(response, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, *_args: object) -> None:
        return


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
try:
    target = Path(
        os.environ.get("INTERVIEW_PROBE_AGENT_EVIDENCE", "evidence/agent-http-evidence.json")
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        result = run_agent_sheet(
            CASE,
            transport=HttpTransport(
                ModelConfig(
                    base_url=f"http://127.0.0.1:{server.server_address[1]}",
                    model="synthetic",
                    api_key="synthetic-only",
                )
            ),
            store=Store(Path(tmp) / "agent.sqlite3"),
        )
    plan = result["record"]["payload"]["plan"]
    evidence = {
        "synthetic": True,
        "review_id": result["digests"]["review_id"],
        "model_run_status": result["status"],
        "http_requests": len(REQUESTS),
        "requests": REQUESTS,
        "responses": RESPONSES,
        "tool_calls": plan["tool_calls"],
        "step_count": plan["step_count"],
        "tools": plan["tools"],
        "plan": plan,
        "output": result["output"],
        "original_output_sha256": result["digests"]["original_output_sha256"],
        "model_output_sha256": result["digests"]["model_output_sha256"],
        "plan_sha256": result["digests"]["plan_sha256"],
        "final_sha256": result["digests"]["final_sha256"],
        "markdown_sha256": result["digests"]["markdown_sha256"],
        "gate_passed": result["gate"]["passed"],
        "gate_checks": result["gate"]["checks_count"],
        "gate": result["gate"],
        "counts": result["facts"]["counts"],
        "sheet_bytes": len(result["markdown"].encode("utf-8")),
        "markdown": result["markdown"],
    }
    target.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"review_id": evidence["review_id"], "plan_sha256": evidence["plan_sha256"]}))
finally:
    server.shutdown()
    server.server_close()