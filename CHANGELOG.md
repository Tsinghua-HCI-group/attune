# Changelog

All notable iterations and audit improvements to **Attune** are documented here.

## [0.1.0] - 2026-12-14 (Initial End-to-End Baseline)
### Added
- Local-first Python (`aiohttp`) + SQLite backend (`attune/db.py`, `attune/server.py`, `run.py`) with zero cloud dependency.
- Three-tier eye signal engine (`attune/vision.py`): MediaPipe FaceMesh -> OpenCV Haar fallback -> Synthetic physiology simulator, computing EAR and rolling 60s/120s PERCLOS without treating missing frames as closed eyes.
- Stratified 3-window pilot study scheduler (`attune/scheduler.py`) with synchronized `T-180s` reserve / `T-120s` primary / `T` prompt-off / exploratory answer camera state machine, 5-min primary cutoff, 15-min expiry, and no upcoming-prompt countdown leak.
- Desktop floating Focus Widget cards 01–06 (`static/js/widget.js`, `checkin.js`, `insights.js`, `settings.js`) faithful to Team 7 Figma low-fidelity designs.
- Evidence-based bilingual EMA check-in flow (`Q1` 1–6 Attention, `Q2` 0–100 no-default VAS Mental Fatigue, `Q3` 1–7 Occasional Difficulty, optional Study Sleepiness, Start/End Q2 anchors, experimental Reverse Feedback).
- Full Study Studio: Personal Fatigue Profile & Timetable (`attune/analytics.py`, `static/js/dashboard.js`), Live Eye Signals HUD (`static/js/camera.js`), Daily 3-minute PVT-B (`static/js/pvt.js`), 6-participant demo seed (`attune/demo_seed.py`), CSV/JSON export & CLI plot generator (`scripts/export_study_report.py`).
- Initial automated test suite (`tests/`: 13 unit, integration, and API E2E tests).
