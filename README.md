# Attune. — Low-Burden Multimodal Cognitive Fatigue Sensing & Session Study (v0.1)

**Team 7** — Chen Ruoqu (陈若蕖) · Luo Keyun (骆科运) · Bo Jiawei (薄佳为) · Wang Yiying (王伊莹)

Attune is an end-to-end local-first prototype implementing the **Attune Work Session Study** and **PC Focus Widget** design:
- **Zero extra hardware**: Uses the existing laptop webcam (EAR / PERCLOS) and lightweight work-context events.
- **Privacy-by-design**: Runs strictly on `127.0.0.1`. Raw webcam frames remain in RAM and are discarded immediately; only derived numeric features and timestamps are persisted to local SQLite (`data/attune.db`).
- **Evidence-based Micro Check-ins (EMA)** matching `Attune_Questionnaire_Evidence_Based.pdf`:
  - **Q1 (1–6)** Task-related Attention (*Zanesco et al., 2020, 2024*), higher = more off-task; positive focus `7 - raw` is derived for visualization while preserving raw ordinal ratings.
  - **Q2 (0–100 VAS)** Mental Fatigue (*SPeCIFY 2025; Bach et al., 2026*), continuous track with **no default midpoint** and **no clinical/diagnostic cutoff**; supports "Right now" anchors at session start/end.
  - **Q3 (1–7, Occasional)** Perceived Task Difficulty (*Schuessler et al., 2025*), stored separately as a context covariate (never combined into a composite score).
  - Explicit missingness coding (`answered`, `skipped`, `unsure`, `not_applicable`, `not_shown`, `expired`), **no upcoming-prompt countdown** (avoiding probe anticipation bias), and optional separate study sleepiness rating.
- **Synchronized Pre-Prompt Eye Sensing** (`Attune_Work_Session_Study_EN_Story_and_Notes.pptx`, Slides 6–9):
  - Stratified 3-window pilot sampling (`0–25`, `50–75`, `95–120 min`, earliest prompt ≥ 3 min) + `Random 20 min`, `Random 20–30 min`, and `Demo Fast` presets.
  - Camera phase synchronization: `T−180s..T−120s` Reserve → `T−120s..T` Primary Window → `T` Prompt (Camera Off) → optional Exploratory Answer Window; primary validity flag `≤ 5 min`, expiry at `15 min` (logged without imputation).
  - Missing/away frames are **never** treated as eye closure; per-user 3-second open-eye EAR calibration (`C: Recalibrate`).
  - Automatic vision backend fallback: **MediaPipe FaceMesh** (when installed) → **OpenCV Haar + eyelid openness estimator** → **Synthetic Physiology Simulator** (for camera-free demos & CI tests).
- **Daily 3-Minute PVT-B** (*Basner et al., 2011*): millisecond reaction-time task (`ISI 1–4s`, `Lapse ≥ 355ms`, `False Start < 100ms`, `1/RT`) plus a 30s quick demo mode.
- **Personal Fatigue Profile & Timetable** (Slides 10 & 13) + **6-Participant Pilot Feasibility Dashboard** + **CSV/JSON Research Export**.

---

## Quick Start

```bash
cd attune
python3 run.py --port 8765
```

Then open:
- **Full Study Studio + Docked Widget**: `http://127.0.0.1:8765/`
- **Compact Floating PC Widget Mode**: `http://127.0.0.1:8765/?mode=widget`

Optional flags:
```bash
# Seed a realistic 6-participant x 6-workday demo dataset (clearly marked is_demo=1, resettable anytime)
python3 run.py --seed-demo

# Launch directly as a compact Chrome/Edge desktop app window
python3 run.py --open-widget

# Enable direct native OpenCV webcam capture (in addition to browser getUserMedia)
python3 run.py --native-camera
```

### Optional MediaPipe Upgrade (468-point Facial Landmarks)
Out of the box, Attune works offline with OpenCV Haar cascades (`cv2`). On laptops with internet access, install `mediapipe` for upgraded 468-point FaceMesh EAR precision:
```bash
pip install mediapipe
```
Attune automatically detects and uses `mediapipe_facemesh_ear` when installed.

---

## External AI-Agent / IDE Breakpoint Webhook

To log natural work breakpoints or AI-agent waiting states from external scripts or editors (without reading screen text):
```bash
curl -X POST http://127.0.0.1:8765/api/events/context \
  -H "Content-Type: application/json" \
  -d '{"event_type": "agent_waiting", "payload": {"tool": "claude_code"}, "allow_event_prompt": true}'
```
Cooldown and hourly prompt caps are automatically enforced.

---

## Research Export & Plot Generation

Use the **Pilot Study & Export** tab in the UI, or run the CLI exporter:
```bash
python3 scripts/export_study_report.py --out ./exports
```
Generates `attune_checkins.csv`, `attune_sessions.csv`, `attune_eye_samples.csv`, `attune_context_events.csv`, `attune_pvt_runs.csv`, `attune_study_overview.json`, and `cohort_fatigue_profile.png`.

---

## Running Automated Tests

```bash
pytest -v
```
