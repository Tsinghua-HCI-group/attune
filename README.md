# Attune. — Low-Burden Multimodal Cognitive Fatigue Sensing & Session Study (v0.9.0)

[自动状态问卷](docs/CHECK_INS.md) · [桌面试用](desktop/START.txt) · [打包与数据交付](desktop/README.md) · [地球版 V2 逐项验收](docs/EARTH_GUIDE_V2_QA.md)


**Team 7** — Chen Ruoqu (陈若蕖) · Luo Keyun (骆科运) · Bo Jiawei (薄佳为) · Wang Yiying (王伊莹)

Attune is an end-to-end, local-first prototype implementing the **Attune Work Session Study** and **PC Focus Widget** design:
- **Zero extra hardware**: Uses the existing laptop webcam (EAR / PERCLOS) and lightweight work-context events.
- **Privacy & Informed Consent by Design**: Runs strictly on `127.0.0.1` with security & `Cache-Control: no-store` headers. Eye sensing requires explicit recorded consent (`POST /api/consent/eye`), processes frames solely in RAM (zero raw video saved), and can be revoked anytime with optional sample purge.
- **Evidence-based Micro Check-ins (EMA)** matching `Attune_Questionnaire_Evidence_Based.pdf`:
  - **Q1 (1–6)** Task-related Attention (*Zanesco et al., 2020, 2024*), higher = more off-task; positive focus `7 - raw` is derived for visualization/CSV while preserving raw ordinal scores.
  - **Q2 (0–100 VAS)** Mental Fatigue (*SPeCIFY 2025; Bach et al., 2026*), continuous track with **no default midpoint** and **no clinical/diagnostic cutoff**; supports "Right now" anchors at session start/end.
  - **Q3 (1–7, Occasional)** Perceived Task Difficulty (*Schuessler et al., 2025*), stored separately as a context covariate (never combined into a composite score).
  - Explicit missingness coding (`answered`, `skipped`, `unsure`, `not_applicable`, `not_shown`, `expired`), per-item response timing (`q1_rt_ms`, `q2_rt_ms`, `q3_rt_ms`), persistent snooze with click-to-reopen, **no upcoming-prompt countdown**, and optional separate study sleepiness rating.
- **Return-to-Task Break Bookmarks**: Optional 1-line "Next step when I return..." bookmark when pausing/taking a break, surfaced upon resuming work to lower post-break re-engagement friction (Interview Result 04 / Persona 03 Jamie Wu).
- **Synchronized Pre-Prompt Eye Sensing** (`Attune_Work_Session_Study_EN_Story_and_Notes.pptx`, Slides 6–9):
  - Stratified 3-window pilot sampling (`0–25` with earliest ≥ 3 min, `50–75`, `95–120 min`) + `Random 20 min`, `Random 20–30 min` (auto-extending on long sessions), and `Demo Fast`.
  - Synchronized camera phases: `T−180s..T−120s` Reserve → `T−120s..T` Primary Window → `T` Prompt (Camera Off) → optional Exploratory Answer Window; primary validity cutoff `≤ 5 min`, expiry at `15 min` (logged without imputation).
  - Tracks **EAR (30s/120s & baseline delta)**, **PERCLOS (60s/120s)**, **blink rate**, **mean blink duration (ms)**, **prolonged closures (≥ 400 ms)**, and exact documented `eye_perclos_definition`. Missing/away frames are **never** counted as eye closure.
  - Three-tier vision backend: **MediaPipe FaceMesh** (when installed) → **OpenCV Haar + interior iris/eyelid openness estimator** → **Synthetic Physiology Simulator**.
- **Daily 3-Minute PVT-B** (*Basner et al., 2011*): millisecond reaction-time task (`ISI 1–4s`, `Lapse ≥ 355ms`, `False Start < 100ms`, `1/RT`) plus a 30s quick demo mode.
- **Personal Fatigue Profile, Timetable & Statistical Analytics**:
  - Personal Fatigue Timetable (`Observe → Learn → Plan`) with coverage badges & scientific caveats.
  - **Cohort Variance Decomposition** (between-person, between-session, within-session SD & shares).
  - **Exploratory Leave-One-Session-Out (LOSO) CV** comparing `Time + Activity` baseline vs `Time + Activity + Eye Features`.
  - **One-Click Research ZIP Export** (`/api/export/bundle.zip`) bundling all 6 CSVs, `attune_study_overview.json`, and an auto-generated `DATA_DICTIONARY.md`.

---

## Desktop app

See [desktop build instructions](desktop/README.md) and [the quick guide for classmates](desktop/START.txt) for the macOS and Windows desktop packages.

## Quick Start

```bash
python3 -m pip install -r requirements.txt
python3 run.py --port 8765
```

- [Earth Edition](http://127.0.0.1:8765/) opens the English focus timer. Optionally type a task or select a recent one, choose a duration, then choose camera preview or timer only. Use **Float** during work to open a synchronized window. Browsers without Document Picture-in-Picture use a popup, which may sit behind other windows.
- [Widget](http://127.0.0.1:8765/?mode=widget) opens the same timer in a separate tab.
- [Study Studio](http://127.0.0.1:8765/?mode=studio) retains the original research dashboard and study features described above.

### Earth Edition

The local server keeps time across tabs. Pause freezes the timer and keeps an authorized camera running. Turn it off from Camera. Resume never reopens it. Preview frames are processed in memory. During a camera session, SQLite stores derived eye measurements and idle duration (desktop on X11, page activity otherwise). Timer-only sessions generate no eye samples. History provides per-session JSON export. Session titles, notes and labels persist locally. Automatic eye sample deletion is off by default. Configure retention, the daily goal, planet thresholds and optional Q3 frequency in `attune/earth.py`.

**Ask AI** uses Ollama on 127.0.0.1 port 11434. Install a local model and start Ollama to use it. Set `ATTUNE_OLLAMA_MODEL` to select a model, otherwise the first installed model is used. Check-ins appear only while waiting for a reply. Attune stores ratings and timestamps without saving the conversation.

For an isolated walkthrough, run `python3 run.py --earth-demo`. This uses a temporary database, time controls and a simulated assistant. The camera still requires permission and real input. Demo sessions cannot be exported.

Optional flags:
```bash
# Seed realistic 6-participant x 6-workday demo data (is_demo=1, clearable anytime)
python3 run.py --seed-demo

# Launch directly as a compact Chrome/Edge desktop app window
python3 run.py --open-widget

# Enable direct native OpenCV webcam capture (in addition to browser getUserMedia)
python3 run.py --native-camera
```

### Optional MediaPipe Upgrade (468-point Facial Landmarks)
```bash
pip install mediapipe
```
Attune automatically detects and activates `mediapipe_facemesh_ear` when installed.

---

## External AI-Agent / IDE Breakpoint Webhook

```bash
curl -X POST http://127.0.0.1:8765/api/events/context \
  -H "Content-Type: application/json" \
  -d '{"event_type": "agent_waiting", "payload": {"tool": "claude_code"}, "allow_event_prompt": true}'
```

---

## Research Export, QA Validator & Plot Generation

Use the **Pilot Study & Export** tab (`Download Research ZIP (+ Codebook)`) or CLI tools:
```bash
# Export CSVs, DATA_DICTIONARY.md, cohort scatter & PERCLOS-vs-fatigue plots
python3 scripts/export_study_report.py --out ./exports

# Audit a pilot SQLite database (SQLite integrity, scale bounds, timestamps, 6 Stage-1 readiness gates)
python3 scripts/verify_pilot_data.py --db ./data/attune.db
```
Runtime deep diagnostics are also exposed locally at `GET /api/diagnostics/health-deep` and `GET /api/insights/readiness`.

---

## Tests & Audit History

```bash
pytest -v
```

See [CHANGELOG.md](CHANGELOG.md) and [docs/AUDIT_LOG.md](docs/AUDIT_LOG.md) for the complete multi-round audit trail on branch `dev_lky`.
