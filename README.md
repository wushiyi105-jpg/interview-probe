# 面试出题

出题+追问，非打分。本仓从「HR/招聘」场景的独立任务出发，不做通用聊天壳。

## 当前阶段

阶段 C：运行时模型、只读工具、多页 UI、BYOK 与可靠性自检完成（0.4.2）。agent 模式初始上下文不预载经历原文与岗位要求明细，模型必须先选择只读工具取证，再写题单；程序先做确定性判定（STAR 四维覆盖、岗位要求关键词覆盖、经历厚度与新鲜度、个人贡献强度），
生成**必答追问目标清单**（每条目标带经历编号、维度、层级、原因）；模型先调用只读工具取证，再把每个目标写成具体问题、说明追问目的与要听的信号，
经七族 20 项门禁后落库、可修订、可确认。

## 核心模型任务

> 围绕候选人经历证据生成有层次的STAR追问

正式产物：经历驱动面试追问题单

模型负责语义判断与提问组织；金额、比例、覆盖数、层级、目标集合等硬条件由程序先算，模型不得增删目标或改写层级。
无模型、超时、非法输出或门禁不通过时显式失败（`model_unavailable` / `model_timeout` / `model_output_invalid` / `gate_failed`），不伪造成功。

## 硬事实与来源

岗位能力模型 + STAR 规则生成题单：

- STAR 四维标记扫描，判定每条经历缺哪一维；
- 岗位要求关键词覆盖，输出覆盖数与未覆盖项；
- 经历厚度（STAR 覆盖数）、量化结果、个人贡献归属（强/弱/中性）、距今天数；
- 由上述结果派生追问目标与层级（SITUATION=1、TASK/ACTION=2、JUDGEMENT=3、RESULT=4、REQUIREMENT=1）；
- 问题码：`B-OWNERSHIP`、`B-THIN`（阻断）与 `R-UNQUANTIFIED`、`R-STALE`、`R-REQ`（提醒）。

样例为合成数据，只用于自检与证据，不代表真实候选人。

## 快速开始

```bash
python -m venv .venv
. .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

python -m interview_probe intake --input examples/interview-probe-case.json --out draft.json
export LLM_BASE_URL=... LLM_MODEL=... LLM_API_KEY=...   # 运行时模型配置
python -m interview_probe run --input examples/interview-probe-case.json --sheet sheet.md
uvicorn interview_probe.iface.web:app --reload
```

CLI：`intake` / `run` / `show` / `export` / `revise` / `confirm` / `history` / `doctor` / `agent` / `settings show|save|clear|probe`。
Web：`POST /reports` 生成、`GET /reports/{id}/page` 查看、`POST /reports/{id}/edits` 修订、`POST /reports/{id}/confirm` 确认。
模型取证：`POST /agent/reports` 走 tool-or-final，最多 10 步；初始上下文不预载经历原文与要求明细，模型须先调用至少两个不同只读工具取证，终稿经 20 项门禁后落库。BYOK 设置页写入 `/api/settings`。

七个页面：`/`、`/workbench`、`/reports/{id}/page`、`/method`、`/assistant`、`/settings`、`/about`；截图见 `docs/screenshots/`。

## 边界

- 只出题与追问，不评分、不给录用建议、不预测通过率。
- 不使用真实 Key；CI 只跑合成 HTTP 服务。

Nathaniel Brooks · GitHub @wushiyi105-jpg · MiltonWouters@outlook.com
