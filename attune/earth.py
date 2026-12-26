"""Earth edition. All commands run on the aiohttp event loop, with one monotonic clock."""

import random
import sqlite3
import time
import uuid

from .db import epoch_ms

# Product settings shared by the API and desktop views.
PLANETS = {"Earth": 0, "Dune": 3, "Ice": 6, "Saturn": 10}
DAILY_GOAL = 3
DIFFICULTY_PROBABILITY = 0
RETENTION_DAYS = None  # No automatic removal until a retention period is agreed.
MARKS = ("In focus", "Drifting", "Tired", "Stuck")
REASONS = ("Tired", "Distracted", "Interrupted", "Other")
SCALES = {1: (1, 6), 2: (0, 100), 3: (1, 7)}


class Earth:
    def __init__(self, db, clock=time.monotonic, demo=False):
        self.db = db
        self.clock = clock
        self.demo = demo
        self.offset = 0
        self.camera = None
        self.current = None
        self.break_until = 0
        self.sql = sqlite3.connect(str(db.db_path))
        self.sql.row_factory = sqlite3.Row
        self.sql.executescript("""
            PRAGMA foreign_keys = ON;
            CREATE TABLE IF NOT EXISTS earth_sessions (
                session_id TEXT PRIMARY KEY, participant_id TEXT NOT NULL, task TEXT NOT NULL,
                started_ms INTEGER NOT NULL, target_ms INTEGER NOT NULL, status TEXT NOT NULL,
                active_ms INTEGER DEFAULT 0, paused_ms INTEGER DEFAULT 0, note TEXT DEFAULT '',
                star INTEGER DEFAULT 0, is_demo INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS earth_events (
                id INTEGER PRIMARY KEY, session_id TEXT REFERENCES earth_sessions,
                at_ms INTEGER NOT NULL, kind TEXT NOT NULL, label TEXT, opened_ms INTEGER,
                reason_ms INTEGER
            );
            CREATE TABLE IF NOT EXISTS earth_wait (
                session_id TEXT REFERENCES earth_sessions, wait_id TEXT, question INTEGER,
                request_ms INTEGER NOT NULL, shown_ms INTEGER, answered_ms INTEGER,
                value INTEGER, status TEXT NOT NULL, reply_ms INTEGER,
                PRIMARY KEY(wait_id, question)
            );
            CREATE TABLE IF NOT EXISTS earth_eyes (
                session_id TEXT REFERENCES earth_sessions, at_ms INTEGER, paused INTEGER,
                ear_left REAL, ear_right REAL, valid INTEGER, missing TEXT, closed INTEGER,
                perclos REAL, coverage REAL, idle_ms INTEGER, interval_ms INTEGER
            );
            CREATE INDEX IF NOT EXISTS earth_eye_time ON earth_eyes(session_id, at_ms);
        """)
        with self.sql:
            self.sql.execute(
                "UPDATE earth_sessions SET status='interrupted' WHERE status IN ('running','paused')"
            )
            self.sql.execute("UPDATE earth_wait SET status='interrupted' WHERE status='pending'")
            if RETENTION_DAYS is not None:
                self.sql.execute(
                    """DELETE FROM earth_eyes WHERE session_id IN
                    (SELECT session_id FROM earth_sessions WHERE started_ms < ?)""",
                    (epoch_ms() - RETENTION_DAYS * 86400000,),
                )

    def now(self):
        return int(self.clock() * 1000) + self.offset

    def participant(self):
        return self.current["participant_id"] if self.current else self.db.get_setting("participant_id")

    def rows(self, query, args=()):
        return [dict(row) for row in self.sql.execute(query, args)]

    def event(self, kind, label=None, opened=None):
        s = self.current
        return self.sql.execute(
            """INSERT INTO earth_events(session_id,at_ms,kind,label,opened_ms)
            VALUES(?,?,?,?,?)""",
            (s["session_id"], s["elapsed_ms"], kind, label, opened),
        ).lastrowid

    def save(self):
        self.sql.execute(
            """UPDATE earth_sessions SET active_ms=:active_ms, paused_ms=:paused_ms,
            status=:status, star=:star WHERE session_id=:session_id""",
            self.current,
        )
        self.saved_at = self.current["elapsed_ms"]

    def tick(self):
        s = self.current
        if not s:
            return
        elapsed = self.now() - self.origin
        if s["status"] == "paused":
            s["paused_ms"] = elapsed - s["active_ms"]
        else:
            s["active_ms"] = min(s["target_ms"], elapsed - s["paused_ms"])
        s["elapsed_ms"] = s["active_ms"] + s["paused_ms"]
        with self.sql:
            if s["active_ms"] == s["target_ms"]:
                self.finish("complete")
            elif s["elapsed_ms"] - self.saved_at >= 1000:
                self.save()

    def finish(self, status):
        s = self.current
        self.end_wait(status)
        s["status"] = status
        s["star"] = int(status == "complete")
        self.event(status)
        self.save()
        self.current = None
        self.camera = None

    def shutdown(self):
        self.tick()
        with self.sql:
            if self.current:
                self.finish("interrupted")
        self.sql.close()

    def start(self, data):
        if self.current:
            return
        task = data["task"].strip()
        target = int(data["target_ms"])
        if not task or len(task) > 120 or not 1 <= target <= 9007199254740991:
            raise ValueError("Enter a task and a positive duration.")
        camera = bool(data.get("camera"))
        if camera and (not self.camera or not self.camera.ready or self.now() - self.camera.last > 1500):
            raise ValueError("Bring both eyes into view first.")
        if not camera:
            self.camera = None
        elif self.camera.participant != self.participant():
            raise ValueError("Participant changed. Please reopen the preview.")
        sid = uuid.uuid4().hex
        self.sql.execute(
            """INSERT INTO earth_sessions
            (session_id,participant_id,task,started_ms,target_ms,status,is_demo)
            VALUES (?,?,?,?,?,'running',?)""",
            (sid, self.participant(), task, epoch_ms() + self.offset, target, self.demo),
        )
        self.current = dict(
            self.sql.execute("SELECT * FROM earth_sessions WHERE session_id=?", (sid,)).fetchone()
        )
        self.origin = self.now()
        self.break_until = self.saved_at = 0
        self.current.update(elapsed_ms=0, wait_id=None, pause_id=None, reason=None, refocus=None)
        self.event("start", "Camera on" if camera else "Timer only")
        if camera:
            self.camera.begin()

    def command(self, data):
        action = data["action"]
        if action == "advance" and self.demo:
            self.offset += max(0, int(data["ms"]))
        self.tick()
        with self.sql:
            s = self.current
            if action == "start":
                self.start(data)
            elif action == "note":
                note = data["note"].strip()[:240]
                self.sql.execute(
                    "UPDATE earth_sessions SET note=? WHERE session_id=? AND participant_id=?",
                    (note, data["session_id"], self.participant()),
                )
                if s and s["session_id"] == data["session_id"]:
                    s["note"] = note
            elif action == "break" and not s:
                self.break_until = self.now() + 600000 if data["start"] else 0
            elif action == "advance" and self.demo:
                pass
            elif not s or s["session_id"] != data.get("session_id"):
                return
            elif action == "stop":
                self.finish("stopped")
            elif action == "camera_off":
                self.disconnect("Camera off")
            elif action == "pause" and s["status"] == "running":
                self.end_wait("paused")
                s.update(status="paused", refocus=None, reason=None, pause_id=self.event("Pause"))
                self.save()
            elif action == "resume" and s["status"] == "paused" and s["pause_id"] == data.get("pause_id"):
                self.event("Resume")
                s.update(status="running", pause_id=None, reason=None)
                self.save()
            elif action == "reason" and s["status"] == "paused" and s["pause_id"] == data.get("pause_id"):
                if not s["reason"] and data["label"] in REASONS:
                    self.sql.execute(
                        "UPDATE earth_events SET label=?,reason_ms=? WHERE id=?",
                        (data["label"], s["elapsed_ms"], s["pause_id"]),
                    )
                    s["reason"] = data["label"]
            elif s["status"] == "running":
                if action == "cancel_wait" and data.get("wait_id"):
                    self.end_wait("cancelled", data["wait_id"])
                elif action == "mark" and data["label"] in MARKS:
                    opened = min(s["elapsed_ms"], max(0, int(data["opened_ms"])))
                    self.event("Mark", data["label"], opened)
                elif action == "refocus":
                    label = data["label"].strip()[:100]
                    s["refocus"] = {"label": label, "until": s["elapsed_ms"] + 30000}
                    self.event("Refocus", label)
                elif action == "exit_refocus":
                    s["refocus"] = None
                elif action in ("shown", "answer", "dismiss"):
                    self.question(data)

    def disconnect(self, reason):
        if self.current and self.camera:
            with self.sql:
                self.event(reason)
        self.camera = None

    def begin_wait(self, sid):
        self.tick()
        s = self.current
        if not s or sid != s["session_id"] or s["status"] != "running":
            raise ValueError("Start or resume a session first.")
        wait = uuid.uuid4().hex
        count = 3 if random.random() < DIFFICULTY_PROBABILITY else 2
        with self.sql:
            self.end_wait("cancelled")
            self.event("AI waiting")
            self.sql.executemany(
                """INSERT INTO earth_wait
                (session_id, wait_id, question, request_ms, status) VALUES(?,?,?,?,'pending')""",
                [(sid, wait, q, s["elapsed_ms"]) for q in range(1, count + 1)],
            )
        s["wait_id"] = wait
        return wait, count

    def end_wait(self, reason, wait=None):
        s = self.current
        if not s or not s["wait_id"] or (wait and wait != s["wait_id"]):
            return
        self.sql.execute(
            """UPDATE earth_wait SET status=CASE WHEN status='pending' THEN ? ELSE status END,
            reply_ms=? WHERE wait_id=?""",
            (reason, s["elapsed_ms"] if reason == "reply_ready" else None, s["wait_id"]),
        )
        s["wait_id"] = None

    def question(self, data):
        s = self.current
        wait = data["wait_id"]
        if not wait or s["wait_id"] != wait:
            return
        if data["action"] == "dismiss":
            self.sql.execute(
                "UPDATE earth_wait SET status='dismissed' WHERE wait_id=? AND status='pending'", (wait,)
            )
            return
        row = self.sql.execute(
            """SELECT * FROM earth_wait WHERE wait_id=? AND status='pending'
            ORDER BY question LIMIT 1""",
            (wait,),
        ).fetchone()
        if not row or row["question"] != data["question"]:
            return
        q = row["question"]
        if data["action"] == "shown":
            self.sql.execute(
                """UPDATE earth_wait SET shown_ms=COALESCE(shown_ms,?)
                WHERE wait_id=? AND question=?""",
                (s["elapsed_ms"], wait, q),
            )
            return
        value = data.get("value")
        status = data["status"]
        low, high = SCALES[q]
        if status == "answered":
            if type(value) is not int or not low <= value <= high:
                raise ValueError("Rating out of range.")
        elif status not in ("skipped", "unsure") or value is not None:
            raise ValueError("Invalid answer.")
        self.sql.execute(
            """UPDATE earth_wait SET value=?, status=?, answered_ms=?
            WHERE wait_id=? AND question=? AND shown_ms IS NOT NULL""",
            (value, status, s["elapsed_ms"], wait, q),
        )

    def state(self):
        self.tick()
        pid = self.participant()
        history = self.rows(
            """SELECT * FROM earth_sessions WHERE participant_id=? AND is_demo=?
            AND status NOT IN ('running','paused') ORDER BY started_ms DESC,rowid DESC""",
            (pid, self.demo),
        )
        return {
            "session": self.current,
            "history": history,
            "stars": sum(s["star"] for s in history),
            "planets": PLANETS,
            "goal": DAILY_GOAL,
            "demo": self.demo,
            "now": epoch_ms() + self.offset,
            "camera": bool(self.camera and self.camera.live),
            "break_ms": max(0, self.break_until - self.now()),
        }

    def review(self, sid, export=False):
        session = self.sql.execute(
            """SELECT * FROM earth_sessions
            WHERE session_id=? AND participant_id=? AND is_demo=?""",
            (sid, self.participant(), self.demo),
        ).fetchone()
        if not session:
            raise ValueError("Unknown session.")
        events = self.rows("SELECT * FROM earth_events WHERE session_id=? ORDER BY at_ms,id", (sid,))
        answers = self.rows(
            "SELECT * FROM earth_wait WHERE session_id=? ORDER BY request_ms,question", (sid,)
        )
        result = {"session": dict(session), "events": events, "answers": answers}
        if export:
            if self.demo:
                raise ValueError("Demo sessions cannot be exported.")
            result["eyes"] = self.rows("SELECT * FROM earth_eyes WHERE session_id=? ORDER BY at_ms", (sid,))
            for answer in answers:
                start = answer["request_ms"]
                stats = self.sql.execute(
                    """SELECT SUM(dt * valid), SUM(dt * closed) FROM (
                    SELECT MIN(interval_ms, at_ms - ?) AS dt, valid, closed
                    FROM earth_eyes WHERE session_id=? AND at_ms>=? AND at_ms<?)""",
                    (start - 60000, sid, start - 60000, start),
                ).fetchone()
                valid, closed = stats
                answer["coverage_60s"] = (valid or 0) / 60000
                answer["perclos_60s"] = 100 * closed / valid if valid else None
        return result
