"""Numeric replay, shared clock, multi-window arbitration, review and v4 archive."""

import csv
import io
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from attune.db import AttuneDB
from attune.earth import Earth
from attune.earth_export import write_study_zip
from attune.ema import Minutes


@pytest.fixture
def e(tmp_path):
    db = AttuneDB(tmp_path / "check.db")
    timer = Earth(db, clock=lambda: 0)
    assert not timer.state()["reminders"]["checkins"]
    timer.command({"action": "checkins", "enabled": True})
    db.set_participant_eye_consent(timer.participant(), True)
    timer.command({"action": "start", "target_ms": 10800000})
    timer.camera = SimpleNamespace(
        live=True, ready=True, participant=timer.participant(), release=lambda: None
    )
    yield timer
    timer.shutdown()
    db.close()


def cmd(e, action, client="widget", **kwargs):
    s = e.current
    p = e.ema.pending
    e.command(
        dict(
            {
                "action": action,
                "client": client,
                "session_id": s["session_id"],
                "probe_id": p and p["probe_id"],
                "visible": True,
                "widget": True,
            },
            **kwargs,
        )
    )


def frames(e, n, valid=True, closed=False, dt=500, blink_every=None, algorithm="eye"):
    for i in range(n):
        e.offset += dt
        e.tick()
        e.adaptive.observe(
            e.current["elapsed_ms"],
            min(500, dt),
            valid,
            closed,
            False,
            bool(blink_every and i % blink_every == 0),
            algorithm,
        )


def probes(e):
    return e.rows("SELECT * FROM earth_probes ORDER BY rowid")


def show(e):
    cmd(e, "probe_claim")
    cmd(e, "probe_shown")
    assert e.ema.pending["shown_ms"] is not None


def returned(e):
    frames(e, 130)
    frames(e, 24, False)
    frames(e, 7)
    assert e.ema.pending
    show(e)


def test_visibility_full_flow(e):
    frames(e, 130)
    frames(e, 24, False)
    frames(e, 5)
    frames(e, 2, False)
    frames(e, 6)
    assert not probes(e)
    frames(e, 1)
    (p,) = probes(e)
    assert [p[k] for k in ("loss_start_ms", "return_ms", "trigger_ms")] == [65500, 81000, 84000]
    assert not p["baseline_ready"] and p["source"] == "visibility_return"
    cmd(e, "probe_claim", "hidden", visible=False)
    assert not e.ema.pending["owner"]
    cmd(e, "probe_claim")
    cmd(e, "probe_claim", "tab")
    cmd(e, "probe_shown", "tab")
    assert not probes(e)[0]["shown_ms"]
    frames(e, 1)
    cmd(e, "probe_shown")
    cmd(e, "probe_submit", "tab", q1=5)
    for bad in ({"q1": True}, {"q1": 0}, {"q2": 101}, {"q2": 0.2}, {"q1": 1, "context": "free text"}, {}):
        with pytest.raises(ValueError):
            cmd(e, "probe_submit", **bad)
    frames(e, 2)
    cmd(e, "probe_submit", q1=2, q2=0, context="waiting_ai")
    cmd(e, "probe_submit", probe_id=p["probe_id"], q1=6)
    sid = e.current["session_id"]
    cmd(e, "stop")
    data = e.review(sid)
    assert not data["answers"] and not data["refocus"]
    assert [(r["at_ms"], r["value"]) for r in data["rating_points"]] == [(84500, 2), (84500, 0)]
    assert data["probes"][0]["context_code"] == "waiting_ai"
    archive = io.BytesIO()
    write_study_zip(e.db.db_path, e.participant(), e.study_code(), archive)
    with ZipFile(archive) as z:
        assert sum(n.endswith(".csv") for n in z.namelist()) == 7
        assert b"attune-earth-v4" in z.read("manifest.json")
        rows = list(csv.DictReader(io.StringIO(z.read("probe_answers.csv").decode("utf-8-sig"))))
        assert [r["value"] for r in rows] == ["2", "0"]
        assert all(r["probe_id"] == p["probe_id"] and r["session_id"] == sid for r in rows)


@pytest.mark.parametrize("case", ["brief", "gap", "late", "pause", "off", "passive", "near_end", "unstable"])
def test_no_false_return(e, case):
    frames(e, 130 if case != "unstable" else 100)
    frames(e, 14 if case == "brief" else 242 if case == "late" else 24, False)
    if case == "gap":
        e.offset += 1001
    elif case == "pause":
        cmd(e, "pause")
        cmd(e, "resume", pause_id=e.current["pause_id"])
    elif case == "off":
        e.disconnect("Camera permission revoked")
    elif case == "passive":
        cmd(e, "reminders", automatic=False)
    elif case == "near_end":
        e.current["target_ms"] = e.current["active_ms"] + 30000
    frames(e, 10)
    assert not probes(e)


def test_closure_exact_weight_and_lock(e):
    frames(e, 72, closed=True)
    frames(e, 1128)
    assert e.adaptive.threshold == 16
    for count in (18, 20):
        frames(e, count, closed=True)
        # Spread out missing frames so no visibility-return event is possible.
        for _ in range(10):
            frames(e, 2, False)
            frames(e, 2)
        frames(e, 80 - count)
    (p,) = probes(e)
    assert (p["source"], p["prior_pct"], p["recent_pct"], p["trigger_ms"]) == ("closure_rise", 18, 20, 720000)
    assert p["prior_valid_ms"] == p["recent_valid_ms"] == 50000
    assert not e.current["refocus_prompt"]
    frames(e, 720, closed=True)
    assert len(probes(e)) == 1 and probes(e)[0]["status"] == "not_shown"
    frames(e, 120)
    frames(e, 240, closed=True)
    assert len(probes(e)) == 2


def test_boundaries():
    m = Minutes()
    for i in range(1, 120):
        m.sample(i * 500, 500, True, False)
    m.sample(59900, 400, True, False)
    assert m.sample(60300, 400, True, True) == (60000, 60000, 100, 0)
    assert (m.valid, m.closed) == (300, 300)
    assert not m.hit(25, 16, 50000, True)
    assert not m.hit(25, 16, 47900, True)
    assert not m.hit(25, 16, 50000, True)


def test_blink_baseline_shadow(e):
    frames(e, 1200, blink_every=10)
    frames(e, 240, blink_every=6)
    (p,) = probes(e)
    assert p["source"] == "blink_rise" and p["status"] == "shadow"
    assert (p["blink_baseline"], p["blink_threshold"], p["blink_rate"]) == (12, 18, 20)
    assert not e.ema.pending and not e.ema.rate()
    frames(e, 240, blink_every=5, algorithm="other")
    assert len(probes(e)) == 1


def test_no_zero_blink_baseline(e):
    frames(e, 1200)
    frames(e, 240, blink_every=3)
    assert not probes(e)


def test_ai_busy_and_cooldown(e):
    frames(e, 130)
    wait, _ = e.begin_wait(e.current["session_id"])
    cmd(e, "shown", wait_id=wait, question=1)
    frames(e, 24, False)
    frames(e, 7)
    assert probes(e)[0]["suppression_reason"] == "busy"
    e.end_wait("cancelled")
    assert e.ema.rate() == "ai_cooldown"


@pytest.mark.parametrize("end", ["timed_out", "skipped", "interrupted", "cancelled", "submitted", "mute"])
def test_lifecycle(e, end):
    returned(e)
    if end == "timed_out":
        frames(e, 30)
    elif end == "skipped":
        cmd(e, "probe_skip")
    elif end == "interrupted":
        e.begin_wait(e.current["session_id"])
    elif end == "cancelled":
        cmd(e, "pause")
    elif end == "mute":
        cmd(e, "probe_mute")
        assert e.ema.muted
        end = "cancelled"
    else:
        cmd(e, "probe_touch")
        frames(e, 32)
        cmd(e, "probe_submit", q1=3)
    assert probes(e)[0]["status"] == end
    rows = e.rows("SELECT * FROM earth_probe_answers ORDER BY question")
    assert len(rows) == 2 and rows[1]["value"] is None and rows[1]["answered_ms"] is None
    if end == "submitted":
        assert rows[1]["status"] == "skipped"
    assert e.ema.rate() == "cooldown"


def test_hourly_limit_and_second_skip(e):
    returned(e)
    cmd(e, "probe_skip")
    frames(e, 598)
    assert e.ema.rate() == "cooldown"
    frames(e, 2)
    assert e.ema.rate() is None
    returned(e)
    cmd(e, "probe_skip")
    assert e.ema.block() == "consecutive_skips"
    cmd(e, "stop")
    e.command({"action": "start", "target_ms": 2700000})
    assert e.ema.skips == 0 and e.ema.rate() == "cooldown"
    e.camera = SimpleNamespace(live=True, ready=True, participant=e.participant(), release=lambda: None)
    frames(e, 600)
    returned(e)
    cmd(e, "probe_skip")
    frames(e, 600)
    assert e.ema.rate() == "hourly_limit"


def test_control_is_optional(e, monkeypatch):
    from attune import ema

    assert not e.ema.control_target
    monkeypatch.setattr(ema, "CONTROL_SAMPLING", True)
    monkeypatch.setattr(ema.random, "randint", lambda *args: 6)
    e.ema.start(True)
    frames(e, 720)
    assert probes(e)[0]["source"] == "scheduled_control"
    assert probes(e)[0]["baseline_ready"] == 0
    frames(e, 720)
    assert len(probes(e)) == 1


def test_hidden_and_busy_do_not_charge(e):
    frames(e, 130)
    frames(e, 24, False)
    frames(e, 7)
    cmd(e, "probe_claim", visible=False)
    frames(e, 30)
    assert probes(e)[0]["status"] == "not_shown"
    assert e.ema.rate() is None
    frames(e, 60)
    frames(e, 24, False)
    frames(e, 6)
    e.ema.presence("tab", "busy")
    frames(e, 1)
    assert probes(e)[1]["suppression_reason"] == "busy"
    assert not e.rows("SELECT * FROM earth_probe_answers")


def test_touched_expires_without_draft(e):
    returned(e)
    frames(e, 20)
    cmd(e, "probe_touch", q1=2)
    frames(e, 99)
    assert e.ema.pending
    frames(e, 1)
    assert probes(e)[0]["status"] == "timed_out"
    assert all(r["value"] is None for r in e.rows("SELECT * FROM earth_probe_answers"))


def test_live_stream_gap_after_show(e):
    returned(e)
    e.offset += 1001
    e.tick()
    assert not e.ema.pending
    assert probes(e)[0]["status"] == "cancelled"
    assert e.ema.rate() == "cooldown"


def test_permission_and_purge(tmp_path):
    import asyncio

    from aiohttp.test_utils import TestClient, TestServer

    from attune.earth_web import Camera
    from attune.server import ATTUNE_APP_KEY, create_app

    async def run():
        app = create_app(db_path=tmp_path / "purge.db")
        async with TestClient(TestServer(app)) as c:
            e = app[ATTUNE_APP_KEY].earth
            e.clock = lambda: 0
            e.command({"action": "checkins", "enabled": True})
            await c.post("/api/consent/eye", json={"granted": True})
            cam = Camera(e)
            cam.ready = cam.live = True
            cam.last = 0
            e.camera = cam
            e.command({"action": "start", "target_ms": 540000, "camera": True})
            sid = e.current["session_id"]

            def telemetry(*args):
                valid = not (65000 <= e.offset < 77000)
                return {
                    "is_valid": valid,
                    "facing_screen": valid,
                    "is_closed": False,
                    "blink_detected": False,
                    "algorithm": "test",
                    "ear_left": 0.3,
                    "ear_right": 0.3,
                    "closure_threshold": 0.2,
                    "prolonged_closure_detected": False,
                    "blink_rate_60s": 0,
                }

            cam.engine.process_bgr_frame = telemetry
            try:
                for i in range(1, 161):
                    e.offset = 500 * i
                    await cam.frame({"session_id": sid, "capture": e.offset}, b"mock")
                assert e.ema.pending
                show(e)
                assert probes(e)[0]["trigger_ms"] == 80000
                r = await c.post("/api/consent/eye", json={"granted": False, "purge_eye_samples": True})
                assert r.status == 200
                row = probes(e)[0]
                assert row["status"] == "cancelled"
                assert row["loss_start_ms"] is None and row["return_ms"] is None
                assert not e.rows("SELECT * FROM earth_blink_baseline")
                assert not e.state()["reminders"]["valid_ms"]
            finally:
                cam.idle.close()

    asyncio.run(run())


def test_post_reply_timeout_and_export(e):
    sid = e.current["session_id"]
    wait, _ = e.begin_wait(sid)
    e.offset += 20
    e.tick()
    e.record_reply(wait)
    e.offset += 59000
    cmd(e, "shown", wait_id=wait, question=1)
    cmd(e, "answer", wait_id=wait, question=1, status="answered", value=4)
    cmd(e, "shown", wait_id=wait, question=2)
    e.offset += 1000
    cmd(e, "answer", wait_id=wait, question=2, status="answered", value=0)
    assert not e.current["wait_id"]
    cmd(e, "stop")
    rows = e.review(sid)["answers"]
    assert [r["reply_ms"] for r in rows] == [20, 20]
    assert [r["status"] for r in rows] == ["answered", "timed_out"]
    assert e.last_ratings["latest"] == {"1": 4}
    buf = io.BytesIO()
    write_study_zip(e.db.db_path, e.participant(), e.study_code(), buf)
    with ZipFile(buf) as z:
        ratings = list(csv.DictReader(io.StringIO(z.read("ratings.csv").decode("utf-8-sig"))))
        assert [r["answered_after_reply"] for r in ratings] == ["1", ""]


def test_manual_without_camera_works_in_passive(e):
    e.disconnect("Camera off")
    cmd(e, "reminders", automatic=False)
    for _ in range(4):
        cmd(e, "probe_manual")
        cmd(e, "probe_shown")
        e.offset += 20000
        cmd(e, "probe_submit", q2=0)
    assert not e.ema.rate()
    assert [r["source"] for r in probes(e)] == ["manual"] * 4
    cmd(e, "stop")
    assert e.last_ratings["count"] == 4 and e.last_ratings["latest"] == {"2": 0}


def test_periodic_work_time_and_cooldown(e):
    e.disconnect("Camera off")
    cmd(e, "checkins", enabled=False)
    assert not e.ema.interval_min
    cmd(e, "schedule", minutes=5)
    e.offset += 299000
    cmd(e, "pause")
    e.offset += 80000
    cmd(e, "resume", pause_id=e.current["pause_id"])
    assert not e.ema.pending
    e.offset += 1000
    e.tick()
    assert probes(e)[0]["source"] == "periodic"
    show(e)
    cmd(e, "probe_submit", q1=2, q2=0)
    e.offset += 300000
    e.tick()
    show(e)
    cmd(e, "probe_mute")
    e.offset += 300000
    e.tick()
    assert len(probes(e)) == 2 and not e.ema.pending
    cmd(e, "probe_manual")
    cmd(e, "probe_shown")
    cmd(e, "probe_submit", q1=3)
    cmd(e, "stop")
    assert e.last_ratings["count"] == 2
    assert e.last_ratings["latest"] == {"1": 3, "2": 0}


def test_periodic_rate_limits_and_passive(e):
    with pytest.raises(ValueError):
        cmd(e, "schedule", minutes=1)
    cmd(e, "schedule", minutes=10)
    e.offset += 599000
    wait, _ = e.begin_wait(e.current["session_id"])
    cmd(e, "shown", wait_id=wait, question=1)
    e.record_reply(wait)
    cmd(e, "dismiss", wait_id=wait)
    e.offset += 1000
    e.tick()
    assert probes(e)[0]["suppression_reason"] == "ai_cooldown"
    cmd(e, "reminders", automatic=False)
    e.offset += 600000
    e.tick()
    assert not e.ema.pending and len(probes(e)) == 1
