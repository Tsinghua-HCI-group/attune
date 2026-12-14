# Changelog

All notable iterations and audit improvements to **Attune** are documented here.

## [0.2.0] - 2026-12-14 (Audit Round 1: Consent, Break-Resume Context & Scheduler Integrity)
### Added
- **Explicit Local Eye-Sensing Consent Gate** (`POST /api/consent/eye`, `participants.eye_consent_granted`, `eye_consent_at`): camera sensing is strictly blocked (`camera_phase = "consent_required"`) until the participant grants local privacy consent, and can be revoked anytime with instant buffer reset and optional derived eye-sample purge (Questionnaire PDF p.3).
- **Break Context Bookmark / Return-to-Task Anchor** (`PATCH /api/session/bookmark`, `sessions.breaks_count`, `last_resume_bookmark`, `last_pause_reason`): optional 1-line "Next step when I return..." bookmark when pausing/taking a break, displayed as a dismissible resume cue upon returning to work (Proposal Interview Result 04 & Persona 03 Jamie Wu).
- **Per-Item Response Timing** (`q1_rt_ms`, `q2_rt_ms`, `q3_rt_ms`) stored on check-ins to empirically verify the 5–8s (2 core items) and 8–12s (3 items) burden targets.
- **Persistent Snooze & Click-to-Reopen** (`snooze_count`, `last_snoozed_at`, `POST /api/checkins/{id}/resume-snooze`): snooze state survives restarts, logs `checkin_snoozed` events for RQ3 burden analysis, and lets participants reopen a snoozed prompt at any natural stopping point.
- Idempotent SQLite schema migration (`AttuneDB._migrate_schema()`) for seamless upgrades on existing local databases.
### Fixed
- Dynamically extend `random_interval` (`random_20m` / `random_20_30m`) schedules during sessions longer than 2.5 hours so sampling never silently stops.
- Replaced fragile `int(elapsed) % 5 == 0` DB flush condition with monotonic 5-second wall-clock interval flushing.
- Prevented `start_anchor` / `end_anchor` Q2 ratings from counting against the hourly event-triggered interruption cap.

## [0.1.0] - 2026-12-14 (Initial End-to-End Baseline)
### Added
- Local-first Python (`aiohttp`) + SQLite backend (`attune/db.py`, `attune/server.py`, `run.py`) with zero cloud dependency.
- Three-tier eye signal engine (`attune/vision.py`): MediaPipe FaceMesh -> OpenCV Haar fallback -> Synthetic physiology simulator, computing EAR and rolling 60s/120s PERCLOS without treating missing frames as closed eyes.
- Stratified 3-window pilot study scheduler (`attune/scheduler.py`) with synchronized `T-180s` reserve / `T-120s` primary / `T` prompt-off / exploratory answer camera state machine, 5-min primary cutoff, 15-min expiry, and no upcoming-prompt countdown leak.
- Desktop floating Focus Widget cards 01–06 (`static/js/widget.js`, `checkin.js`, `insights.js`, `settings.js`) faithful to Team 7 Figma low-fidelity designs.
- Evidence-based bilingual EMA check-in flow (`Q1` 1–6 Attention, `Q2` 0–100 no-default VAS Mental Fatigue, `Q3` 1–7 Occasional Difficulty, optional Study Sleepiness, Start/End Q2 anchors, experimental Reverse Feedback).
- Full Study Studio: Personal Fatigue Profile & Timetable (`attune/analytics.py`, `static/js/dashboard.js`), Live Eye Signals HUD (`static/js/camera.js`), Daily 3-minute PVT-B (`static/js/pvt.js`), 6-participant demo seed (`attune/demo_seed.py`), CSV/JSON export & CLI plot generator (`scripts/export_study_report.py`).
- Initial automated test suite (`tests/`: 13 unit, integration, and API E2E tests).
