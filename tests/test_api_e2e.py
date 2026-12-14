"""End-to-end async HTTP & WebSocket integration tests for the Attune server."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

from attune.server import create_app


async def _run_e2e(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "api_e2e.db", tick_interval_sec=0.2)
    async with TestClient(TestServer(app)) as client:
        # 1. Health & Bootstrap
        r = await client.get("/api/health")
        assert r.status == 200
        health = await r.json()
        assert health["status"] == "ok"

        r = await client.get("/api/bootstrap")
        assert r.status == 200
        boot = await r.json()
        assert boot["settings"]["participant_id"] == "P01"
        assert "pilot_3_window" in boot["sampling_presets"]

        # 2. Grant eye consent, switch camera to simulator & enable preview
        r = await client.post("/api/consent/eye", json={"granted": True})
        assert r.status == 200
        r = await client.patch(
            "/api/settings",
            json={"camera_source": "simulator", "sampling_strategy": "demo_fast", "q3_probability": 1.0},
        )
        assert r.status == 200

        r = await client.post("/api/session/start", json={"activity": "coding"})
        assert r.status == 200
        st = await r.json()
        assert st["status"] == "running"
        assert st["active_checkin"]["trigger_type"] == "start_anchor"

        # Submit start anchor Q2=24
        start_cid = st["active_checkin"]["checkin_id"]
        r = await client.post(f"/api/checkins/{start_cid}/submit", json={"status": "completed", "mental_fatigue_vas": 24})
        assert r.status == 200

        # Open camera preview + wait briefly for simulator ticks
        r = await client.post("/api/camera/preview", json={"enabled": True})
        assert r.status == 200
        await asyncio.sleep(0.5)

        # Trigger manual check-in -> start answering -> submit Q1/Q2/Q3
        r = await client.post("/api/checkins/manual", json={"trigger_type": "self_initiated", "force_q3": True})
        assert r.status == 200
        chk = (await r.json())["checkin"]
        cid = chk["checkin_id"]

        r = await client.post(f"/api/checkins/{cid}/start")
        assert r.status == 200
        r = await client.post(
            f"/api/checkins/{cid}/submit",
            json={"status": "completed", "attention_raw": 2, "mental_fatigue_vas": 48, "task_difficulty": 5},
        )
        assert r.status == 200
        submitted = (await r.json())["checkin"]
        assert submitted["attention_raw"] == 2
        assert submitted["mental_fatigue_vas"] == 48.0
        assert submitted["task_difficulty"] == 5

        # 3. Record a PVT-B run via API
        r = await client.post(
            "/api/pvt",
            json={
                "mode": "demo_30s",
                "started_at": "2026-12-14T12:00:00Z",
                "ended_at": "2026-12-14T12:00:30Z",
                "duration_sec": 30.0,
                "trials": [
                    {"trial": 1, "isi_ms": 1500, "rt_ms": 245, "status": "valid"},
                    {"trial": 2, "isi_ms": 2200, "rt_ms": 390, "status": "valid"},
                ],
            },
        )
        assert r.status == 200
        pvt = (await r.json())["pvt_run"]
        assert pvt["lapses_355ms"] == 1

        # 4. WebSocket ping/pong & live state push
        async with client.ws_connect("/ws") as ws:
            first_msg = json.loads(await ws.receive_str())
            assert first_msg["type"] == "state"
            await ws.send_str(json.dumps({"type": "ping"}))
            got_pong = False
            for _ in range(5):
                m = json.loads(await ws.receive_str())
                if m["type"] == "pong":
                    got_pong = True
                    break
            assert got_pong

        # 5. End session, save session note, export CSV & research ZIP bundle
        sid = st["active_session_id"]
        r = await client.post("/api/session/end", json={"create_end_anchor": False})
        assert r.status == 200

        r = await client.patch(f"/api/sessions/{sid}/notes", json={"notes": "Focused morning coding block"})
        assert r.status == 200
        assert (await r.json())["session"]["notes"] == "Focused morning coding block"

        r = await client.get("/api/export/csv/checkins")
        assert r.status == 200
        csv_body = await r.text()
        assert "attention_positive_focus" in csv_body
        assert "48.0" in csv_body

        r = await client.get("/api/diagnostics/health-deep")
        assert r.status == 200
        deep = await r.json()
        assert deep["status"] == "ok"
        assert deep["database"]["sqlite_integrity"] == "ok"
        assert deep["database"]["orphaned_answering_checkins"] == 0

        r = await client.get("/api/insights/readiness")
        assert r.status == 200
        readiness = await r.json()
        assert readiness["total_gates"] == 6

        r = await client.get("/api/export/bundle.zip")
        assert r.status == 200
        import io, zipfile

        with zipfile.ZipFile(io.BytesIO(await r.read())) as zf:
            names = set(zf.namelist())
            assert "DATA_DICTIONARY.md" in names
            assert "attune_checkins.csv" in names
            assert "attune_study_overview.json" in names


def test_api_end_to_end(tmp_path: Path) -> None:
    asyncio.run(_run_e2e(tmp_path))


async def _run_security_and_validation(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "sec.db", tick_interval_sec=0.5)
    async with TestClient(TestServer(app)) as client:
        # 1. Security & privacy headers on API responses
        r = await client.get("/api/health")
        assert r.status == 200
        assert r.headers.get("X-Content-Type-Options") == "nosniff"
        assert r.headers.get("X-Frame-Options") == "SAMEORIGIN"
        assert r.headers.get("Referrer-Policy") == "no-referrer"
        assert r.headers.get("Cache-Control") == "no-store"

        # 2. Malformed JSON returns clean 400 instead of 500
        r = await client.post("/api/events/context", data="{not-valid-json", headers={"Content-Type": "application/json"})
        assert r.status == 400
        err = await r.json()
        assert "Invalid request payload" in err["error"]

        # 3. Participant ID validation rejects unsafe chars
        r = await client.patch("/api/settings", json={"participant_id": "../etc/passwd"})
        assert r.status == 400

        # 4. Out-of-bounds q3_probability and missing PVT fields return 400
        r = await client.patch("/api/settings", json={"q3_probability": 1.8})
        assert r.status == 400

        r = await client.post("/api/pvt", json={"mode": "demo_30s"})
        assert r.status == 400

        # 5. Malformed base64 frame returns 400 cleanly
        r = await client.post("/api/camera/frame", json={"image": "!!!not-base64!!!"})
        assert r.status == 400


def test_api_security_headers_and_input_validation(tmp_path: Path) -> None:
    asyncio.run(_run_security_and_validation(tmp_path))
