import csv
import io
import json
from zipfile import ZipFile

import pytest

from attune.db import AttuneDB
from attune.earth import Earth
from attune.earth_export import write_study_zip


@pytest.fixture
def timer(tmp_path):
    db = AttuneDB(tmp_path / "refocus.db")
    earth = Earth(db, clock=lambda: 0)
    earth.command(dict(action="start", target_ms=180000))
    try:
        yield earth
    finally:
        earth.shutdown()
        db.close()


def send(timer, action, **fields):
    s = timer.current
    target = s["refocus"] or s["refocus_prompt"]
    timer.command({"action": action, "session_id": s["session_id"],
                   "attempt_id": target and target["id"], **fields})


def archive(timer):
    buf = io.BytesIO()
    write_study_zip(timer.db.db_path, timer.participant(), timer.study_code(), buf)
    with ZipFile(buf) as z:
        rows = list(csv.DictReader(io.StringIO(z.read("refocus.csv").decode("utf-8-sig"))))
        assert json.loads(z.read("manifest.json"))["rows"]["refocus"] == len(rows)
        assert all(b"PRIVATE" not in z.read(name) for name in z.namelist())
        return rows


def test_mark_decisions_retry_and_rating(timer):
    timer.offset = 2000
    send(timer, "mark", label="Drifting", opened_ms=100)
    send(timer, "dismiss_refocus", decline=True)
    send(timer, "mark", label="Stuck", opened_ms=2000)
    timer.offset = 2500
    send(timer, "accept_refocus")
    timer.offset = 3000
    send(timer, "refocus", label="PRIVATE")
    first = timer.current["refocus"]["id"]
    timer.offset = 35000
    send(timer, "exit_refocus", result="retry")
    send(timer, "exit_refocus", result="skip", attempt_id=first)
    assert timer.current["refocus"]["id"] != first
    timer.offset = 39000
    send(timer, "exit_refocus", result="finish")
    send(timer, "rate_refocus", value="partly")
    send(timer, "stop")
    declined, retry, finish = archive(timer)
    assert (declined["outcome"], declined["mark"], declined["mark_opened_ms"]) == ("declined", "Drifting", "100")
    assert declined["started_ms"] == declined["pre_valid_ms"] == ""
    assert (retry["mark"], retry["accepted_ms"], retry["step"]) == ("Stuck", "2500", "Custom")
    assert (retry["duration_ms"], retry["ended_ms"], retry["action_ms"]) == ("30000", "33000", "35000")
    assert finish["retry_of"] == first and finish["outcome"] == "finish"
    assert finish["recovery"] == "partly" and finish["duration_ms"] == "4000"
    assert finish["post_ear"] == "" and finish["post_window_ms"] == "0"


@pytest.mark.parametrize("result", ["skip", "exit", "continue", "finish"])
def test_action_not_inferred_recovery(timer, result):
    send(timer, "refocus", label="One idea")
    timer.offset = 32000 if result in ("continue", "exit") else 1000
    send(timer, "exit_refocus", result=result)
    if timer.current["refocus_prompt"]:
        send(timer, "rate_refocus", value="skipped")
    send(timer, "stop")
    record, = archive(timer)
    assert record["outcome"] == result
    assert record["recovery"] == ("skipped" if result in ("finish", "continue") else "")


def test_windows_exclude_pause_and_missing_and_clip_edges(timer):
    sid = timer.current["session_id"]
    timer.offset = 60000
    send(timer, "refocus", label="One idea")
    timer.offset = 70000
    send(timer, "exit_refocus", result="finish")
    timer.offset = 76000
    send(timer, "stop")
    with timer.sql:
        timer.sql.executemany("""INSERT INTO earth_eyes(session_id,at_ms,interval_ms,valid,paused,
            ear_left,ear_right,closed,blink) VALUES (?,?,500,?,?,?,?,?,?)""",
            [(sid, 250, 1, 0, .1, .3, 1, 0), (sid, 800, 0, 0, 1, 1, 1, 1),
             (sid, 12000, 1, 1, 1, 1, 1, 1), (sid, 60250, 1, 0, .3, .5, 0, 0),
             (sid, 65000, 1, 0, 1, 1, 1, 1)] +
            [(sid, 70500 + i*500, 1, 0, .2, .4, 0, int(i==0)) for i in range(12)])
    r, = archive(timer)
    assert r["pre_valid_ms"] == "500" and float(r["pre_perclos_pct"]) == 50
    assert float(r["pre_ear"]) == .3 and r["pre_blinks_per_min"] == ""
    assert r["post_window_ms"] == r["post_valid_ms"] == "6000"
    assert float(r["post_coverage_60s"]) == .1 and float(r["post_blinks_per_min"]) == 10


def test_main_timer_has_priority(timer):
    timer.offset = 168000
    send(timer, "refocus", label="One paragraph")
    timer.offset = 182000
    timer.tick()
    record, = archive(timer)
    assert record["duration_ms"] == "12000" and record["outcome"] == "complete"
    assert not record["recovery"]
