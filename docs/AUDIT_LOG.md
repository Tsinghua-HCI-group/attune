# Attune Codebase Audit & Iteration Log

This document records systematic engineering, psychometric, privacy, vision-pipeline, statistical, and UX audits performed across the Attune codebase against Team 7's proposal (`认知疲劳开题-ppt.pdf`), pilot study deck (`Attune_Work_Session_Study_EN_Story_and_Notes.pptx`), evidence-based questionnaire (`Attune_Questionnaire_Evidence_Based.pdf`), and low-fidelity PC designs (`Attune — Low-Fidelity PC Design.zip`).

---

## Baseline Snapshot (`v0.1.0`)
- **Branch**: `dev_lky`
- **Baseline Tests**: 13 passed in `pytest` + headless Chrome E2E verification (`0` runtime errors).
- **Planned Audit Rounds**:
  1. **Round 1 — Psychometrics, Informed Consent, Break-Resume Context & Scheduler Robustness**
  2. **Round 2 — Vision Pipeline (EAR / PERCLOS), OpenCV Accuracy, Smoothing & Frame Backpressure**
  3. **Round 3 — Statistical Analytics (Variance Decomposition, Exploratory LOSO Eval), Session Drilldown & Research ZIP Codebook**
  4. **Round 4 — Complete Bilingual i18n, Desktop Notifications/Gentle Chime, Security & Accessibility Hardening**
  5. **Round 5 — Final Hardening, Deep Edge-Case Regression Suite & Full Headless Chrome Visual/Interactive Verification**

---

## Round 1 Audit (`v0.2.0`) — Psychometrics, Informed Consent, Break-Resume & Scheduler Robustness
### Findings Identified
1. **Consent Enforcement Gap**: `eye_signals_enabled` defaulted to `True` without requiring explicit recorded participant consent (`Questionnaire PDF p.3: 仅在同意后采集眼部特征，优先本地处理、可随时关闭`).
2. **Snooze Persistence & User Autonomy Gap**: `snooze_checkin()` previously mutated only in-memory state (lost on restart, no `snooze_count` logged for RQ3 burden), and the `Snoozed` widget badge was not clickable to answer early at a natural breakpoint.
3. **Return-to-Task Friction Gap**: User interviews (`认知疲劳开题-ppt.pdf` Slide 8, 3/6 participants; Persona 03 Jamie Wu) highlighted post-break resumption cost ("save context, next steps"), which was missing from pause/resume controls.
4. **Long-Session Random Schedule Exhaustion**: `random_20m` / `random_20_30m` pre-generated only 6 checkpoints (~2.5h), silently stopping prompts on longer sessions.
5. **Tick-Rate Dependent DB Flush**: `int(active_elapsed_sec) % 5 == 0` could over-flush at sub-second tick rates or skip flushes under jitter.
6. **Item-Level Timing Missing**: Only total `completion_duration_sec` was stored, preventing empirical verification of per-question duration targets (`Q1` 5–8s, `Q2+Q3` 8–12s).

### Changes & Verification
- Added schema migration (`_migrate_schema`), participant consent gate (`POST /api/consent/eye`), optional purge on revocation, break-resume bookmarks (`PATCH /api/session/bookmark`), persistent snooze + manual resume (`POST /api/checkins/{id}/resume-snooze`), per-question `q1_rt_ms/q2_rt_ms/q3_rt_ms`, monotonic 5s DB flush, and dynamic random schedule extension.
- **Result**: `pytest -v` -> **14 passed**, 0 warnings.
