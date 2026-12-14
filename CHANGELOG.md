# Changelog

All notable iterations and audit improvements to **Attune** are documented here.

## [0.9.0] - 2026-12-14 (Audit Round 8: Deep DB Diagnostics, Offline QA Validator CLI & Final E2E)
### Added
- **Deep Diagnostics Endpoint** (`AttuneDB.get_diagnostics()`, `GET /api/diagnostics/health-deep`): executes SQLite `PRAGMA integrity_check`, reports WAL mode, DB size (KB), table row counts, orphaned `"answering"` check-ins, active WebSocket connections, and uptime.
- **Offline Pilot Study QA Validator CLI** (`scripts/verify_pilot_data.py`): verifies SQLite integrity, psychometric scale bounds (`Q1 1..6`, `Q2 0..100`, `Q3 1..7`), timestamp monotonicity (`prompt <= answer_started <= answered`), foreign-key integrity, and all 6 Slide-7 pilot readiness gates.
### Fixed
- **Chronotype Preservation on DB Reopen & Participant Switching**: `AttuneDB._ensure_default_settings()` and `AttuneDB.update_settings()` no longer overwrite a participant's recorded `chronotype` when restarting the server, running export/QA scripts, or switching the viewed participant in the UI; switching participants now mirrors the participant's true chronotype into settings.

## [0.8.0] - 2026-12-14 (Audit Round 7: Staged Enrollment Pilot Readiness Gates & PVT-B Summary Card)
### Added
- **Staged Enrollment Pilot Readiness Engine** (`compute_pilot_readiness()` in `attune/analytics.py`, `GET /api/insights/readiness`, and checklist card in `static/js/dashboard.js`): evaluates all 6 PPTX Slide-7 Stage-1 feasibility gates before scaling from 2 to 6 participants (Stage-1 ≥2 participants × ≥2 days, chronotype spread ≥2 morning & ≥2 evening, informed consent & personal EAR calibration coverage, ≥70% pre-prompt camera valid ratio, ≤30s survey burden + ≤5-min primary alignment + per-item Q1/Q2/Q3 medians, and zero orphaned/unmatched records + daily PVT-B coverage).
- **PVT-B Post-Run Summary Banner** (`static/js/pvt.js`): immediately displays Median RT, reciprocal speed (`1/RT`), fastest/slowest 10%, lapses (`>= 355 ms`), and false starts (`< 100 ms`) right after completing a PVT-B session.

## [0.7.0] - 2026-12-14 (Audit Round 6: Multi-Participant Isolation, AI Agent Stage & UI State Stability)
### Added
- **AI Collaboration Agent Stage Selector** (`static/js/widget.js`, `static/css/widget.css`): displays a clean inline `Agent Stage` selector (`Solo / Prompting / Waiting for AI agent / Reviewing AI output`) whenever `AI Collaboration` is active or an agent stage is set (Questionnaire PDF pp.2–3).
- **Work Context & Breakpoint Event Stream** (`static/js/dashboard.js`): live inspectable table of privacy-safe behavioral events (`session_start`, `activity_change`, `agent_waiting`, `break_start/end`, `checkin_snoozed`, `input_cadence`) inside the Pilot Study tab.
- **Active vs Viewing Participant Indicator**: Focus Widget displays a subtle `Recording: P01` badge if a researcher switches the dashboard viewer to another participant while a session is running.
### Fixed
- **Cross-Participant Contamination Bug**: `SessionManager` now binds `active_participant_id` when starting/restoring a session so switching the viewed participant in settings/topbar mid-session can never misattribute check-ins, context events, eye samples, or calibrations to the wrong participant.
- **Orphaned `"answering"` Check-in Cleanup**: ending a session while a check-in is mid-answer now resolves it cleanly to `"skipped"` instead of leaving an orphaned `"answering"` row in SQLite.
- **Slide 9 Protocol Guarantee**: firing a scheduled prompt automatically pauses `live_preview` so the camera immediately turns OFF (`await_response`) at prompt timestamp `T`.
- **UI Re-render Stability**: preserved `<details id="st-protocol-details">` open state across Settings toggles, prevented background ticks from clobbering active typing in `#fw-bookmark-input`, and routed the `C` keyboard shortcut through the consent-checked `onStartCalibration` flow.

## [0.6.0] - 2026-12-14 (Audit Round 5: Restart Recovery, Legacy Migration & Final E2E Hardening)
### Added
- **Unified Version Single-Source-of-Truth**: `attune/__init__.py` (`0.6.0`) now drives `/api/health`, `/api/bootstrap`, and the Studio UI header badge.
- **Deep Edge-Case Regression Suite** (`tests/test_edge_cases.py`, bringing total suite to 20 tests): validates legacy v0.1 SQLite schema auto-migration without data loss, mid-session server restart recovery (active duration, paused status, breaks count, resume bookmark, and snooze timer wake-up), and zero-variance/sparse analytics edge cases.
- Updated `README.md` documenting all v0.6.0 capabilities, privacy/consent guarantees, statistical exports, and audit history.
### Fixed
- **Snooze Recovery Across Server Restarts**: `SessionManager._restore_if_active()` now restores `_snooze_until_s` from persisted `last_snoozed_at` (using consistent session clock timestamps) so a snoozed prompt wakes automatically even after process restart.

## [0.5.0] - 2026-12-14 (Audit Round 4: Security/Validation Middleware, Notifications, Full i18n & A11y)
### Added
- **Security & Error-Handling Middleware** (`attune_security_and_error_middleware` in `attune/server.py`): adds `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store` on all `/api/*` routes; returns structured `400 Bad Request` JSON for malformed JSON, missing fields, invalid base64, and out-of-range settings (`participant_id` sanitized to `[A-Za-z0-9_-]{1,32}`, `q3_probability` in `[0,1]`, `snooze_sec` in `[10,900]`).
- **Low-Interruption Notifications & Optional Gentle Chime** (`static/js/app.js`): wires `desktop_notifications_enabled` (only notifies when browser tab is hidden) and optional WebAudio soft harmonic chime (`gentle_chime_enabled`, off by default).
- **Full Chrome Bilingual Sync**: `syncChromeLanguage()` translates topbar tabs, widget navigation pills, privacy banner, and Personal Timetable/Profile headers across `bilingual`, `en`, and `zh`.
- **Accessibility & Double-Click Safety**: added `@media (prefers-reduced-motion: reduce)` CSS support and `withActionLock()` guard preventing duplicate session start/end/check-in requests on rapid clicks.

## [0.4.0] - 2026-12-14 (Audit Round 3: Variance Decomposition, LOSO Eval, Session Drilldown & Research ZIP)
### Added
- **Cohort Variance Decomposition** (`compute_variance_decomposition()` in `attune/analytics.py`): separates between-person, between-session, and within-session standard deviations and variance shares (PPTX Slide 10).
- **Within-Person Exploratory LOSO Model Comparison** (`compute_exploratory_loso_evaluation()`): strictly held-out Leave-One-Session-Out Ridge regression comparing `Time + Activity` baseline vs `Time + Activity + Eye Features (EAR, PERCLOS, Blink Rate)` with explicit small-N caveats (PPTX Slide 10 / RQ1).
- **Recent Sessions Drilldown & Reflection Notes** (`PATCH /api/sessions/{session_id}/notes`): displays active/paused minutes, breaks taken, start-to-end fatigue anchor delta (`ΔFatigue`), and inline editable session notes.
- **One-Click Research ZIP Bundle + Auto-Generated Codebook** (`GET /api/export/bundle.zip`, `attune/codebook.py`): packages all 6 CSV tables, `attune_study_overview.json`, and `DATA_DICTIONARY.md` documenting every scale direction, missingness code, and PERCLOS definition.
- Extended `scripts/export_study_report.py` to output `DATA_DICTIONARY.md` and `multimodal_perclos_vs_fatigue.png`.

## [0.3.0] - 2026-12-14 (Audit Round 2: Vision Pipeline Accuracy, Prolonged Closures & Backpressure)
### Added
- **Prolonged Eye Closure (`>= 400 ms`) & Blink Duration Tracking**: `EyeSignalEngine` now tracks `mean_blink_dur_ms`, `prolonged_closures`, individual `ear_baseline_delta`, and exact documented `eye_perclos_definition` (Abe 2023 reproducibility) persisted on every aligned check-in.
- **Live Eye HUD Upgrades**: Displays live blink rate, mean blink duration, prolonged closure counter, and an inline 1-click Local Privacy Consent Banner when consent has not yet been granted.
- **Browser Frame Backpressure Guard**: `CameraHudController` skips redundant captures while a frame is still in flight (1.5s safety timeout) to prevent frame queue buildup on slower laptops.
- **Face Bounding Box EMA Smoothing**: Mild exponential moving average (`alpha = 0.45`) stabilizes the Slide-6 HUD overlay box.
### Fixed
- **Post-Standby `dt` Overestimation**: Frame gaps `> 1.5s` (e.g., resuming camera after 15-min standby) now reset `dt` to nominal `0.15s` instead of inflating valid/closed duration by `1.0s`.
- **OpenCV Eyeglasses & Eyelid Openness Accuracy**: Replaced percentile-capped openness ratio with interior-iris vertical span + Sobel `|dI/dy|` eyelid-edge separation (`0.34` open vs `0.11` closed), and replaced hardcoded closed-eye fallback with anatomical eye-band ROI estimation so eyeglass wearers are no longer falsely flagged as 100% closed.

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
