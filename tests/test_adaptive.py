"""Replay numeric frames and a controlled clock. No physical device required."""
import csv
import io
from zipfile import ZipFile

import pytest

from attune.db import AttuneDB
from attune.earth import Earth
from attune.earth_export import write_study_zip
from attune.refocus import suggestions


@pytest.fixture
def timer(tmp_path):
    db = AttuneDB(tmp_path / 'adaptive.db')
    e = Earth(db, clock=lambda: 0)
    e.command(dict(action="start", target_ms=7200000))
    yield e
    e.shutdown()
    db.close()


def send(e, action, **fields):
    s = e.current
    p = s["refocus_prompt"] or s["refocus"]
    e.command(dict(action=action, session_id=s["session_id"], attempt_id=p and p["id"], **fields))


def samples(e, seconds, closed=0, valid=100, paused=False):
    with e.sql:
        for i in range(seconds * 2):
            e.offset += 500
            e.tick()
            e.adaptive.observe(e.current["elapsed_ms"], 500, i % 100 < valid, i % 100 < closed, paused)


def test_steps():
    assert len(suggestions("")) == 3 and all(suggestions(""))
    assert "写下下一句话" in suggestions("写论文")
    assert "标出一句关键结论" in suggestions("阅读论文")
    assert "Write one test case" in suggestions("debug Python")
    assert "回忆一个知识点" in suggestions("复习")


def test_passive_to_adaptive_and_export(timer):
    e = timer
    samples(e, 20, paused=True)
    samples(e, 20, valid=0)
    samples(e, 599, closed=10)
    assert not e.state()["reminders"]["ready"]
    samples(e, 1)
    assert e.state()["reminders"]["threshold_pct"] == 20
    samples(e, 60, 35)
    assert e.current["refocus_prompt"] is None
    samples(e, 60, 35)
    assert e.current["refocus_prompt"]["automatic"]
    send(e, "accept_refocus")
    e.offset += 16000
    send(e, "refocus", label=suggestions("")[0])
    assert e.current["refocus"]
    send(e, "exit_refocus", result="finish")
    send(e, "rate_refocus", value="yes")
    send(e, "stop")
    buf = io.BytesIO()
    write_study_zip(e.db.db_path, e.participant(), e.study_code(), buf)
    with ZipFile(buf) as z:
        row, = csv.DictReader(io.StringIO(z.read("refocus.csv").decode("utf-8-sig")))
        assert row["source"] == "adaptive" and row["recovery"] == "yes"
        assert float(row["threshold_pct"]) == 20 and float(row["prior_pct"]) > 20
        assert row["step"] == "Reopen your work"


def test_guardrails(timer):
    e = timer
    samples(e, 600)
    send(e, "reminders", automatic=False)
    samples(e, 120, 50)
    assert not e.current["refocus_prompt"]
    send(e, "reminders", automatic=True)
    samples(e, 120, 50, valid=40)
    assert not e.current["refocus_prompt"]
    samples(e, 60, 40)
    send(e, "pause")
    samples(e, 120, 50, paused=True)
    send(e, "resume", pause_id=e.current["pause_id"])
    samples(e, 60, 40)
    assert not e.current["refocus_prompt"]
    e.begin_wait(e.current["session_id"])
    samples(e, 120, 40)
    assert not e.current["refocus_prompt"]
    e.end_wait("cancelled")
    samples(e, 120, 40)
    assert e.current["refocus_prompt"]
    send(e, "adaptive_shown")
    samples(e, 15)
    assert not e.current["refocus_prompt"]
    assert e.sql.execute("SELECT outcome FROM earth_refocus").fetchone()[0] == "timeout"
    samples(e, 120, 40)
    assert not e.current["refocus_prompt"]
    for _ in range(2):
        e.offset += 300000
        samples(e, 120, 40)
        assert e.current["refocus_prompt"]
        send(e, "adaptive_shown")
        send(e, "dismiss_refocus", decline=True)
    e.offset += 300000
    samples(e, 120, 40)
    assert not e.current["refocus_prompt"]


def test_history_isolation_and_opt_out(timer):
    e = timer
    sid = e.current["session_id"]
    send(e, "reminders", automatic=False)
    send(e, "stop")
    with e.sql:
        e.sql.executemany("""INSERT INTO earth_eyes(session_id,at_ms,interval_ms,valid,closed,paused)
            VALUES(?,?,500,1,?,0)""", [(sid, 500*i, i<60) for i in range(1200)])
    e.db.update_settings({"participant_id": "P02"})
    assert not e.state()["reminders"]["ready"] and e.state()["reminders"]["automatic"]
    e.db.update_settings({"participant_id": "P01"})
    r = e.state()["reminders"]
    assert r["baseline_pct"] == 5 and r["ready"] and not r["automatic"]


def test_camera_drives_reminder_and_purge(tmp_path):
    import asyncio
    from aiohttp.test_utils import TestClient, TestServer
    from attune.server import create_app, ATTUNE_APP_KEY
    from attune.earth_web import Camera

    async def run():
        app = create_app(db_path=tmp_path / "numeric.db")
        async with TestClient(TestServer(app)) as client:
            e = app[ATTUNE_APP_KEY].earth
            e.clock = lambda: 0
            cam = Camera(e)
            cam.ready = cam.live = True
            cam.last = 0
            e.camera = cam
            e.command(dict(action="start", camera=True, target_ms=1800000))
            sid = e.current["session_id"]
            cam.engine.process_bgr_frame = lambda *_: dict(
                is_valid=True, facing_screen=True, is_closed=e.offset > 600000 and e.offset % 2000 == 0,
                algorithm="simulated", ear_left=.3, ear_right=.3, blink_detected=False,
                prolonged_closure_detected=False, blink_rate_60s=0, closure_threshold=.22,
            )
            try:
                for i in range(1, 1441):
                    e.offset = i * 500
                    await cam.frame(dict(session_id=sid, capture=e.offset), b"placeholder")
                assert e.current["refocus_prompt"]["automatic"]
                response = await client.post("/api/consent/eye", json={
                    "granted": False, "purge_eye_samples": True})
                assert response.status == 200
                assert not e.current["refocus_prompt"] and not e.state()["reminders"]["valid_ms"]
                row = e.review(sid, True)["refocus"][0]
                assert row["outcome"] == "disconnected" and row["recent_pct"] is None
            finally:
                cam.idle.close()

    asyncio.run(run())
