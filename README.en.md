# 面试出题

出题+追问，非打分. This repository is an independent task tool for the "HR/招聘" domain, not a generic chat wrapper.

## Stage

Stage A: original repository skeleton. The runtime model path is not implemented yet. The CLI and Web entry points currently validate input, summarize deterministic facts, and emit a `model_pending` draft only. Stage B will add the real model call, confirmation, persistence, and export.

## Core model task

> 围绕候选人经历证据生成有层次的STAR追问

Formal artifact: 经历驱动面试追问题单

The model performs semantic judgement, evidence selection, attribution, routing, or generation. Amounts, ratios, thresholds, and eligibility are computed by code first and cannot be rewritten by the model. Missing model configuration, timeouts, invalid output, and unknown references keep an explicit failure state; they never fabricate success.

## Quick start

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
python -m interview_probe intake --input examples/interview-probe-case.json --out draft.json
uvicorn interview_probe.iface.web:app --reload
```

## Author

Nathaniel Brooks · GitHub @wushiyi105-jpg · MiltonWouters@outlook.com
