"""Timing, single settlement and partial ratings from the Earth UI guide."""

import asyncio
import json

import pytest
from aiohttp.test_utils import TestClient, TestServer

from attune.db import AttuneDB
from attune.earth import Earth
from attune.server import create_app

START = {"action": "start", "target_ms": 2700000, "task": "Literature review"}


@pytest.fixture
def earth(tmp_path):
    db = AttuneDB(tmp_path / "test.db")
    timer = Earth(db, clock=lambda: 0, demo=True)
    yield timer
    timer.shutdown()
    db.close()


def test_orbit_pause_resume_and_reward(earth):
    earth.command(START)
    sid = earth.current["session_id"]
    earth.command(START)
    assert earth.current["session_id"] == sid
    earth.command({"action": "advance", "ms": 732000})
    assert earth.current["target_ms"] - earth.current["active_ms"] == 1968000
    earth.command({"action": "advance", "ms": 948000})
    earth.command({"action": "pause", "session_id": sid})
    pause = {"session_id": sid, "pause_id": earth.current["pause_id"]}
    earth.command({"action": "advance", "ms": 15000})
    earth.command(dict(action="reason", label="Tired", **pause))
    earth.command({"action": "advance", "ms": 105000})
    assert earth.current["active_ms"] == 1680000
    for _ in range(2):
        earth.command(dict(action="resume", **pause))
    earth.command({"action": "advance", "ms": 1008000})
    earth.command({"action": "refocus", "label": "One sentence", "session_id": sid})
    earth.command({"action": "advance", "ms": 12000})
    assert not earth.current
    result = earth.review(sid)
    assert result["session"]["active_ms"] == 2700000
    assert result["session"]["paused_ms"] == 120000
    assert [e["kind"] for e in result["events"]] == ["start", "Pause", "Resume", "Refocus", "complete"]
    assert result["events"][1]["reason_ms"] == 1695000
    assert result["events"][-1]["at_ms"] == 2820000
    assert not result["answers"]
    for _ in range(2):
        earth.command(START)
        earth.command({"action": "advance", "ms": 2700000})
    earth.command({"action": "stop", "session_id": sid})
    assert earth.state()["stars"] == earth.state()["planets"]["Dune"] == 3
    with pytest.raises(ValueError):
        earth.review(sid, export=True)


def test_drift_stop_and_interruption(tmp_path):
    db = AttuneDB(tmp_path / "restart.db")
    service = Earth(db, clock=lambda: 0)
    with pytest.raises(ValueError):
        service.command(dict(START, target_ms=0))
    service.command(START)
    sid = service.current["session_id"]
    service.offset = 4000
    service.command({"action": "mark", "label": "Drifting", "session_id": sid, "opened_ms": 1000})
    service.command({"action": "refocus", "label": "One idea", "session_id": sid})
    assert service.current["refocus"]["until"] == 34000
    service.offset += 6000
    service.command({"action": "pause", "session_id": sid})
    assert not service.current["refocus"]
    service.command({"action": "stop", "session_id": sid})
    result = service.review(sid, export=True)
    assert result["events"][1]["opened_ms"] == 1000
    assert result["events"][1]["at_ms"] == 4000
    assert result["session"]["active_ms"] == 10000
    assert not result["eyes"]
    service.command(START)
    service.sql.close()  # simulate a process exit before settlement
    restarted = Earth(db)
    assert restarted.state()["stars"] == 0
    assert restarted.state()["history"][0]["status"] == "interrupted"
    assert not restarted.camera
    restarted.shutdown()
    db.close()


def test_first_token_preserves_current_questions(tmp_path, monkeypatch):
    async def exercise():
        ready = asyncio.Event()

        async def assistant(prompt, sent):
            await sent()
            await ready.wait()
            yield "First token"

        monkeypatch.setattr("attune.earth_web.assistant_tokens", assistant)
        app = create_app(tmp_path / "ai.db")
        async with TestClient(TestServer(app)) as client:
            path = "/api/earth"
            session = (await (await client.post(path, json=START)).json())["session"]
            sid = session["session_id"]
            for values in ([5], [2, 0]):
                ready.clear()
                stream = await client.post(path + "/assistant", json={"session_id": sid, "prompt": "private"})
                wait = json.loads(await stream.content.readline())["wait_id"]
                for question, value in enumerate(values, 1):
                    fields = {"session_id": sid, "wait_id": wait, "question": question}
                    await client.post(path, json=dict(action="shown", **fields))
                    await client.post(
                        path, json=dict(action="answer", status="answered", value=value, **fields)
                    )
                ready.set()
                assert json.loads(await stream.content.readline())["text"] == "First token"
                if len(values) == 1:
                    assert (await (await client.get(path)).json())["session"]["wait_id"] == wait
                    fields = {"session_id": sid, "wait_id": wait, "question": 2}
                    await client.post(path,json=dict(action="shown", **fields))
                    await client.post(path,json=dict(action="answer", status="answered", value=25, **fields))
            result = await (await client.get(path + "/review/" + sid + "?export=1")).json()
            assert [row["value"] for row in result["answers"]] == [5, 25, 2, 0]
            assert result["answers"][1]["status"] == "answered"
            assert result["answers"][1]["reply_ms"] is not None
            assert "private" not in str(result) and "First token" not in str(result)

    asyncio.run(exercise())


def test_export_clips_eye_intervals_and_ignores_gaps(tmp_path):
    db = AttuneDB(tmp_path / "signals.db")
    now = 0
    service = Earth(db, clock=lambda: now)
    try:
        service.command(START)
        sid = service.current["session_id"]
        now = 61
        service.begin_wait(sid)
        with service.sql:
            service.sql.executemany(
                """INSERT INTO earth_eyes(session_id,at_ms,valid,closed,interval_ms)
                   VALUES(?,?,?,?,?)""",
                [
                    (sid, 1100, 1, 1, 200),
                    (sid, 1300, 0, None, 200),
                    (sid, 1600, 1, 0, 300),
                    (sid, 61000, 1, 1, 100),
                ],
            )
        answer = service.review(sid, export=True)["answers"][0]
        assert answer["coverage_60s"] == pytest.approx(400 / 60000)
        assert answer["perclos_60s"] == 25
    finally:
        service.shutdown()
        db.close()


@pytest.mark.parametrize("fields, expected", [
    ({}, ""), ({"task": "   "}, ""), ({"task": ""}, ""),
    ({"task": "  整理访谈  "}, "整理访谈"),
])
def test_optional_task(earth, fields, expected):
    earth.command({"action": "start", "target_ms": 60000, **fields})
    assert earth.current["task"] == expected
    earth.command({"action": "advance", "ms": 60_000})
    assert earth.state()["history"][0]["task"] == expected


def test_task_and_duration_limits(earth):
    for invalid in [{"task": "a" * 121}, {"task": 1}, {"target_ms": 0}]:
        with pytest.raises(ValueError):
            earth.command({**START, **invalid})
        assert not earth.current
