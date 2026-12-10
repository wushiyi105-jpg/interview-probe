"""Fixed vocabulary, thresholds and gate metadata for interview_probe."""
from __future__ import annotations

ARTIFACT_KIND = "经历驱动面试追问题单"
MODEL_TASK = "围绕候选人经历证据生成有层次的STAR追问"
DIFFERENCE = "出题+追问，非打分：只给提问与观察点，不做评分、不参与录用决策"

# STAR 四维加「判断与权衡」，以及「岗位要求缺口」这一现场确认目标。
DIMENSIONS: dict[str, str] = {
    "SITUATION": "背景澄清",
    "TASK": "任务与目标",
    "ACTION": "行动细节",
    "RESULT": "结果验证",
    "JUDGEMENT": "判断与权衡",
    "REQUIREMENT": "岗位要求缺口",
}

# 层级由浅到深：层级与维度一一绑定，模型不得自行升降。
LEVEL_BY_DIM: dict[str, int] = {
    "SITUATION": 1,
    "TASK": 2,
    "ACTION": 2,
    "RESULT": 4,
    "JUDGEMENT": 3,
    "REQUIREMENT": 1,
}

LEVEL_LABELS: dict[int, str] = {
    1: "L1 背景澄实",
    2: "L2 行动细节",
    3: "L3 判断与权衡",
    4: "L4 结果与复盘",
}

# 文本标记：命中即视为该维在经历描述里有交代，命中与否由程序判定。
MARKERS: dict[str, tuple[str, ...]] = {
    "SITUATION": ("背景", "起因", "当时", "接手", "面临", "需求方", "上线前"),
    "TASK": ("目标", "任务", "专项", "指标", "要解决", "负责", "承担", "课题"),
    "ACTION": (
        "主导",
        "负责",
        "搭建",
        "设计",
        "推动",
        "排查",
        "上线",
        "落地",
        "改进",
        "重建",
        "整理",
        "输出",
        "配合",
        "参与",
        "协助",
        "联合",
    ),
    "RESULT": ("提升", "降低", "增长", "降到", "提升到", "缩短", "达成", "上线后", "%"),
}

# 个人贡献强度：出现强归属词即视为可追问细节，只有弱归属词则判贡献边界不清。
STRONG_OWNERSHIP = ("主导", "独立", "负责", "牵头")
WEAK_OWNERSHIP = ("参与", "协助", "配合", "支持")

# 样本新鲜度与经历厚度阈值。
STALE_EVIDENCE_DAYS = 540
THIN_EVIDENCE_CHARS = 40
THIN_EVIDENCE_STRENGTH = 1
JUDGEMENT_MIN_STRENGTH = 3
COVERAGE_ENOUGH = 0.8

PROBLEMS: dict[str, dict[str, str]] = {
    "B-OWNERSHIP": {
        "severity": "阻断",
        "basis": "经历只写了参与或协助，没有可归属到本人的动作",
        "require": "必须就个人贡献边界追问，问清本人做了哪一步",
        "token": "个人贡献边界不清",
    },
    "B-THIN": {
        "severity": "阻断",
        "basis": "经历描述过薄，STAR 四维最多只交代一维",
        "require": "必须先补背景与任务，否则后续追问无落点",
        "token": "经历描述过薄",
    },
    "R-UNQUANTIFIED": {
        "severity": "提醒",
        "basis": "经历写了结果方向但没有量化数字",
        "require": "追问结果时要求给出数字或可核对的区间",
        "token": "结果未量化",
    },
    "R-STALE": {
        "severity": "提醒",
        "basis": "经历时间较早，距今超过 540 天",
        "require": "追问时确认该做法现在是否仍成立",
        "token": "经历待更新",
    },
    "R-REQ": {
        "severity": "提醒",
        "basis": "岗位要求未在候选人经历中出现",
        "require": "安排一道现场确认题，先问是否具备再问怎么做",
        "token": "岗位要求未覆盖",
    },
}

LIMITS = {
    "summary_min": 150,
    "summary_max": 450,
    "questions_min": 8,
    "questions_max": 14,
    "question_min": 15,
    "question_max": 120,
    "anchor_min": 8,
    "anchor_max": 120,
    "purpose_min": 20,
    "purpose_max": 80,
    "listen_min": 20,
    "listen_max": 80,
    "gap_min": 1,
    "gap_max": 8,
    "gap_text_min": 20,
    "gap_text_max": 100,
    "check_min": 2,
    "check_max": 4,
    "check_text_min": 15,
    "check_text_max": 80,
    "risk_min": 2,
    "risk_max": 3,
    "risk_text_min": 20,
    "risk_text_max": 100,
}

# 观察点提示词：每条 listen_for 必须落到可观察的信号上。
CUE_WORDS = (
    "具体",
    "例如",
    "数字",
    "边界",
    "是否",
    "能否",
    "多久",
    "多少人",
    "哪一步",
    "口径",
    "对比",
)

FORBIDDEN_PHRASES = (
    "打分",
    "评分",
    "建议录用",
    "不建议录用",
    "建议淘汰",
    "录用结论",
    "通过率",
    "背调结论",
)

OUTPUT_KEYS = ("summary", "questions", "gap_notes", "checks", "risks")
QUESTION_KEYS = (
    "question_id",
    "target_id",
    "evidence_id",
    "dimension",
    "level",
    "question",
    "anchor",
    "purpose",
    "listen_for",
)

GATE_CHECKS = 20
SCHEMA_VERSION = "0.2"
