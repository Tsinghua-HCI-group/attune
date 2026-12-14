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
