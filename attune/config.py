"""Configuration constants, sampling protocols, and psychometric parameters for Attune."""

from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Dict, List, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "attune.db"
STATIC_DIR = PROJECT_ROOT / "static"

QUESTION_VERSION = "attune-ema-v1.0-bilingual"

ACTIVITIES: List[Dict[str, str]] = [
    {"id": "research_writing", "en": "Research & Writing", "zh": "文献与写作", "color": "#EA6A32"},
    {"id": "coding", "en": "Coding & Debugging", "zh": "编程与调试", "color": "#1249FF"},
    {"id": "reading", "en": "Reading / Literature", "zh": "深度阅读", "color": "#0EA5E9"},
    {"id": "data_analysis", "en": "Data Analysis", "zh": "数据分析", "color": "#14A876"},
    {"id": "ai_collab", "en": "AI Collaboration", "zh": "AI 协作", "color": "#7C3AED"},
    {"id": "other", "en": "Other", "zh": "其他工作", "color": "#64748B"},
]

AGENT_STAGES: List[Dict[str, str]] = [
    {"id": "none", "en": "Solo work (no AI agent)", "zh": "独立工作"},
    {"id": "prompting", "en": "Prompting / directing AI", "zh": "指令交互中"},
    {"id": "agent_waiting", "en": "Waiting for AI agent", "zh": "等待 Agent 运行"},
    {"id": "reviewing", "en": "Reviewing AI output", "zh": "审阅 Agent 结果"},
]


@dataclass(frozen=True)
class SamplingPreset:
    id: str
    label_en: str
    label_zh: str
    mode: str  # "stratified_windows" | "random_interval"
    # For stratified_windows: list of (start_sec, end_sec, min_offset_sec)
    windows: Tuple[Tuple[int, int, int], ...] = ()
    # For random_interval: (min_sec, max_sec)
    interval_range_sec: Tuple[int, int] = (1200, 1800)
    pre_prompt_total_sec: int = 180
    pre_prompt_reserve_sec: int = 60
    pre_prompt_primary_sec: int = 120
    primary_response_cutoff_sec: int = 300  # 5 min primary analysis cutoff
    expire_after_sec: int = 900  # 15 min max wait before expiry
    event_cooldown_sec: int = 600  # 10 min cooldown between event-triggered prompts
    max_prompts_per_hour: int = 3

    def to_dict(self) -> Dict:
        return asdict(self)


SAMPLING_PRESETS: Dict[str, SamplingPreset] = {
    "pilot_3_window": SamplingPreset(
        id="pilot_3_window",
        label_en="Pilot 3-Window (0-25 / 50-75 / 95-120 min)",
        label_zh="预实验三窗口 (0-25 / 50-75 / 95-120 分钟)",
        mode="stratified_windows",
        # Earliest prompt in window 1 is >= 180s (3 min) so the 180s pre-prompt camera window fits
        windows=(
            (180, 25 * 60, 180),
            (50 * 60, 75 * 60, 50 * 60),
            (95 * 60, 120 * 60, 95 * 60),
        ),
        pre_prompt_total_sec=180,
        pre_prompt_reserve_sec=60,
        pre_prompt_primary_sec=120,
        primary_response_cutoff_sec=300,
        expire_after_sec=900,
    ),
    "random_20m": SamplingPreset(
        id="random_20m",
        label_en="Random 20 min",
        label_zh="随机 20 分钟",
        mode="random_interval",
        interval_range_sec=(16 * 60, 24 * 60),
        pre_prompt_total_sec=180,
        pre_prompt_reserve_sec=60,
        pre_prompt_primary_sec=120,
        primary_response_cutoff_sec=300,
        expire_after_sec=900,
        max_prompts_per_hour=3,
    ),
    "random_20_30m": SamplingPreset(
        id="random_20_30m",
        label_en="Random 20–30 min",
        label_zh="随机 20–30 分钟",
        mode="random_interval",
        interval_range_sec=(20 * 60, 30 * 60),
        pre_prompt_total_sec=180,
        pre_prompt_reserve_sec=60,
        pre_prompt_primary_sec=120,
        primary_response_cutoff_sec=300,
        expire_after_sec=900,
        max_prompts_per_hour=3,
    ),
    "demo_fast": SamplingPreset(
        id="demo_fast",
        label_en="Demo Fast (20s / 65s / 110s)",
        label_zh="快速演示模式 (20s / 65s / 110s)",
        mode="stratified_windows",
        windows=(
            (18, 24, 18),
            (60, 70, 60),
            (105, 118, 105),
        ),
        pre_prompt_total_sec=15,
        pre_prompt_reserve_sec=5,
        pre_prompt_primary_sec=10,
        primary_response_cutoff_sec=120,
        expire_after_sec=300,
        event_cooldown_sec=15,
        max_prompts_per_hour=60,
    ),
}

DEFAULT_SETTINGS: Dict = {
    "participant_id": "P01",
    "chronotype": "intermediate",  # morning | evening | intermediate
    "language": "bilingual",  # bilingual | en | zh
    "eye_signals_enabled": True,
    "camera_source": "browser",  # browser | native | simulator
    "work_context_enabled": True,
    "sampling_strategy": "pilot_3_window",
    "q3_probability": 0.5,  # Occasional Q3 probability (0.0 - 1.0)
    "start_end_anchors_enabled": True,  # Optional Q2 "right now" at session start & end
    "sleepiness_item_enabled": False,  # Separate study-only sleepiness rating (never combined with Q2)
    "show_vas_numeric_badge": True,  # Research note: can hide numeric badge on 0-100 VAS if preferred
    "answer_camera_exploratory": True,  # Slide 9: optional exploratory camera window during survey reply
    "reverse_feedback_enabled": False,  # Proposal Slide 12 experimental agent reverse-feedback card
    "desktop_notifications_enabled": True,  # Low-interruption browser desktop notification when prompt arrives
    "gentle_chime_enabled": False,  # Optional soft WebAudio chime (off by default to minimize disruption)
    "ear_closure_ratio": 0.72,  # Closed threshold = baseline_ear * ratio (documented per Abe 2023)
    "ear_default_baseline": 0.31,  # Fallback open-eye baseline before personal calibration
    "perclos_exclude_short_blinks": False,  # Whether brief <150ms blinks are excluded from PERCLOS
}

# PVT-B standard parameters (Basner et al., 2011)
PVT_STANDARD_DURATION_SEC = 180
PVT_DEMO_DURATION_SEC = 30
PVT_ISI_MIN_MS = 1000
PVT_ISI_MAX_MS = 4000
PVT_LAPSE_THRESHOLD_MS = 355
PVT_FALSE_START_MS = 100
