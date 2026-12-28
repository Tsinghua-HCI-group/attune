"""Deterministic checks for the Earth UI guide, without a device or external model."""
import asyncio
import csv
import io
from zipfile import ZipFile

import pytest

from attune.db import AttuneDB
from attune.earth import Earth
from attune.earth_export import write_study_zip
from attune.earth_web import Camera


@pytest.fixture
def timer(tmp_path):
    db = AttuneDB(tmp_path / "guide.db")
    earth = Earth(db, clock=lambda: 0)
    yield earth
    earth.shutdown()
    db.close()


def test_personal_range_then_reset_preview(timer):
    camera = Camera(timer)
    timer.camera = camera
    for t in range(0, 5600, 100):
        camera.ready = True
        ear = .32 if t < 3000 else .07
        camera.calibrate(t, dict(ear_left=ear, ear_right=ear), t == 0)
    assert camera.engine.closure_threshold == pytest.approx(.12)
    assert not camera.ready and not camera.window
    assert not timer.current and not timer.state()["history"]
    timer.offset = 6000
    camera.ready = camera.live = True
    camera.last = 5900
    camera.window.append((5900,100,True,False))
    timer.command(dict(action="start", target_ms=5000, camera=True))
    assert camera.last is None and not camera.window
    assert (timer.current["eye_open"], timer.current["eye_closed"]) == (.32, .07)
    assert timer.current["active_ms"] == 0
    assert Camera(timer).engine.closure_threshold == pytest.approx(.12)


def test_insufficient_calibration_and_no_face(timer):
    camera = Camera(timer)
    timer.camera = camera
    previous = camera.engine.closure_threshold
    for t in (0, 500, 5500):
        camera.calibrate(t, {}, t == 0)
    assert camera.calibration is None
    assert camera.engine.closure_threshold == previous
    with pytest.raises(ValueError):
        timer.command(dict(action="start", target_ms=1000, camera=True))
    assert timer.current is None


def test_request_window_and_export(timer):
    timer.command(dict(action="start", target_ms=120000))
    sid = timer.current["session_id"]
    timer.offset = 61000
    wait, _ = timer.begin_wait(sid)
    with timer.sql:
        # 48 valid seconds, including 2.4 seconds closed. Exclude samples at or after request.
        timer.sql.executemany("""INSERT INTO earth_eyes(session_id,at_ms,interval_ms,paused,valid,closed)
            VALUES(?,?,100,0,?,?)""",
            [(sid, 1000+i*100, int(i<=480), int(i<=24)) for i in range(1,603)])
    for q, answer in [(1,5),(2,0)]:
        args = dict(session_id=sid, wait_id=wait, question=q)
        timer.offset += 100
        timer.command(dict(action="shown", **args))
        timer.offset += 100
        timer.command(dict(action="answer", status="answered", value=answer, **args))
    timer.end_wait("reply_ready", wait)
    timer.command(dict(action="stop",session_id=sid))
    data = timer.review(sid, True)
    assert data["events"][1]["wait_id"] == wait
    assert data["answers"][1]["value"] == 0
    assert data["answers"][0]["perclos_60s"] == pytest.approx(5)
    buf = io.BytesIO()
    write_study_zip(timer.db.db_path, timer.participant(), timer.study_code(), buf)
    with ZipFile(buf) as z:
        rows = list(csv.DictReader(io.StringIO(z.read("ratings.csv").decode("utf-8-sig"))))
        assert len(rows) == 2
        for r in rows:
            assert float(r["coverage_60s"]) == pytest.approx(.8)
            assert float(r["perclos_60s"]) == pytest.approx(5)
            assert int(r["answered_ms"]) > int(r["shown_ms"]) > int(r["request_ms"])


def test_wait_superseded_and_cancelled(timer):
    timer.command(dict(action="start", target_ms=10000))
    sid = timer.current["session_id"]
    first, _ = timer.begin_wait(sid)
    second, _ = timer.begin_wait(sid)
    timer.end_wait("reply_ready", first)
    assert timer.current["wait_id"] == second
    timer.command(dict(action="pause", session_id=sid))
    assert timer.current["wait_id"] is None
    statuses = {a["wait_id"]: a["status"] for a in timer.review(sid)["answers"]}
    assert statuses == {first:"cancelled",second:"paused"}


def test_guide_clock_reward_restart(timer):
    for _ in range(3):
        timer.command(dict(action="start", target_ms=2700000))
        sid = timer.current["session_id"]
        timer.offset += 732000
        assert timer.state()["session"]["active_ms"] == 732000
        timer.offset += 948000
        timer.command(dict(action="pause", session_id=sid))
        pause = timer.current["pause_id"]
        timer.offset += 120000
        assert 2700000 - timer.state()["session"]["active_ms"] == 1020000
        for __ in range(2):
            timer.command(dict(action="resume", session_id=sid, pause_id=pause))
        timer.offset += 1020000
        timer.tick()
        timer.command(dict(action="stop", session_id=sid))
        data = timer.review(sid)
        assert data["session"]["ended_ms"] - data["session"]["started_ms"] == 2820000
        assert [e["kind"] for e in data["events"]] == ["start","Pause","Resume","complete"]
        assert data["events"][1]["pause_id"] == data["events"][2]["pause_id"] == pause
        assert not data["answers"]
    restarted = Earth(timer.db)
    try:
        assert restarted.state()["stars"] == restarted.state()["planets"]["Dune"] == 3
    finally:
        restarted.shutdown()


def test_late_frame_after_stop(timer, monkeypatch):
    from threading import Event
    camera = Camera(timer)
    timer.camera = camera
    camera.live = camera.ready = True
    camera.last = timer.now()
    timer.command(dict(action="start", target_ms=5000, camera=True))
    sid = timer.current["session_id"]
    timer.offset = 100
    started, finish = Event(), Event()

    def delayed(*args):
        started.set()
        assert finish.wait(5)
        return {}

    monkeypatch.setattr(camera.engine, "process_bgr_frame", delayed)

    async def run():
        frame = asyncio.create_task(camera.frame(dict(session_id=sid, capture=100), b"mock"))
        try:
            assert await asyncio.to_thread(started.wait, 3)
            timer.command(dict(action="stop", session_id=sid))
        finally:
            finish.set()
        assert await frame == {"retry": True}
        camera.idle.close()

    asyncio.run(run())
    assert not timer.review(sid, True)["eyes"]


def test_withdraw_then_purge_earth(tmp_path):
    from attune.server import create_app, ATTUNE_APP_KEY
    from aiohttp.test_utils import TestClient, TestServer

    async def run():
        app = create_app(db_path=tmp_path / "withdraw.db")
        async with TestClient(TestServer(app)) as client:
            timer = app[ATTUNE_APP_KEY].earth
            timer.command(dict(action="start", target_ms=60000))
            sid = timer.current["session_id"]
            with timer.sql:
                timer.sql.execute("UPDATE earth_sessions SET eye_open=.32,eye_closed=.07 WHERE session_id=?", (sid,))
                timer.sql.execute("""INSERT INTO earth_eyes(session_id,at_ms,interval_ms,paused,valid,closed)
                    VALUES(?,100,100,0,1,0)""", (sid,))
            for purge in (False, True):
                response = await client.post("/api/consent/eye", json={
                    "granted": False, "purge_eye_samples": purge})
                assert response.status == 200
                data = timer.review(sid, True)
                assert len(data["eyes"]) == int(not purge)
                assert (data["session"]["eye_open"] is None) == purge
                assert timer.current["session_id"] == sid

    asyncio.run(run())
