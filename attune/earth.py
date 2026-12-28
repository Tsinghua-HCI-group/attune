"""Earth edition. All commands run on the aiohttp event loop, with one monotonic clock."""

import random
import sqlite3
import time
import uuid

from .db import epoch_ms
from . import refocus, ema
from .adaptive import Adaptive
from .earth_export import before_request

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
            CREATE TABLE IF NOT EXISTS earth_codes (
                participant_id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE
            );
            CREATE INDEX IF NOT EXISTS earth_eye_time ON earth_eyes(session_id, at_ms);
        """)
        self.sql.executescript(refocus.SCHEMA)
        self._codes = {}
        self.sql.executescript(ema.SCHEMA)
        self.last_ratings = None
        self.ema = ema.EMA(self)
        self.adaptive = Adaptive(self)
        with self.sql:
            # Preserve existing samples. Blank columns mean unavailable in older versions.
            additions = {
                "earth_codes": {"automatic": "INTEGER DEFAULT 1", "checkins": "INTEGER DEFAULT 0"},
                "earth_refocus": {key: "REAL" for key in ("baseline_pct","threshold_pct","prior_pct","recent_pct")},
                "earth_eyes": {"blink": "INTEGER", "long_closure": "INTEGER",
                               "blink_rate_60s": "REAL", "closure_threshold": "REAL"},
                "earth_events": {"pause_id": "INTEGER", "wait_id": "TEXT"},
                "earth_sessions": {"reminder_mode": "TEXT", "ended_ms": "INTEGER", "eye_open": "REAL", "eye_closed": "REAL",
                                   "vision_algorithm": "TEXT", "end_attention": "INTEGER",
                                   "end_fatigue": "INTEGER", "rated_ms": "INTEGER"},
            }
            additions["earth_codes"]["interval_min"] = "INTEGER DEFAULT 0"
            additions["earth_sessions"]["interval_min"] = "INTEGER"
            additions["earth_refocus"]["shown_ms"] = "INTEGER"
            additions["earth_sessions"].update(checkins_start="INTEGER",control_target_ms="INTEGER")
            for table, fields in additions.items():
                existing = {row["name"] for row in self.sql.execute(f"PRAGMA table_info({table})")}
                for name, kind in fields.items():
                    if name not in existing:
                        self.sql.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
            self.sql.execute(
                "UPDATE earth_sessions SET status='interrupted' WHERE status IN ('running','paused')"
            )
            self.sql.execute("UPDATE earth_events SET pause_id=id WHERE kind='Pause' AND pause_id IS NULL")
            self.sql.execute("UPDATE earth_wait SET status='interrupted' WHERE status='pending'")
            self.sql.execute("UPDATE earth_probes SET status='cancelled' WHERE status IN ('pending','shown')")
            self.sql.execute("UPDATE earth_probe_answers SET status='cancelled' WHERE status='pending'")
            # Crash recovery: exact interruption time is unknown.
            self.sql.execute("UPDATE earth_refocus SET outcome='interrupted' WHERE outcome IS NULL")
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

    def study_code(self):
        pid = self.participant()
        if pid not in self._codes:
            with self.sql:
                self.sql.execute("INSERT OR IGNORE INTO earth_codes(participant_id,code) VALUES (?,?)",
                                 (pid, "AT-" + uuid.uuid4().hex[:12].upper()))
                self._codes[pid] = self.sql.execute(
                    "SELECT code FROM earth_codes WHERE participant_id=?", (pid,)
                ).fetchone()[0]
        return "TEST-ONLY" if self.ema.dev else self._codes[pid]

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
            status=:status, star=:star, ended_ms=:ended_ms WHERE session_id=:session_id""",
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
            if s.get("reply_deadline_ms") is not None and s["elapsed_ms"] >= s["reply_deadline_ms"]:
                self.end_wait("timed_out")
            self.ema.tick()
            prompt = s.get("refocus_prompt")
            if (prompt and prompt.get("automatic") and prompt["phase"] == "offer"
                    and s["elapsed_ms"] >= prompt["expires_ms"]):
                self.adaptive.cancel("timeout")
            if s["active_ms"] == s["target_ms"]:
                self.finish("complete")
            elif s["elapsed_ms"] - self.saved_at >= 1000:
                self.save()

    def finish(self, status):
        s = self.current
        self.ema.cancel()
        refocus.close(self, status)
        self.end_wait(status)
        s["ended_ms"] = s["started_ms"] + s["elapsed_ms"]
        s["status"] = status
        s["star"] = int(status == "complete")
        self.event(status)
        self.save()
        sid = s["session_id"]
        values = self.rows("""SELECT question,value,request_ms AS at_ms,wait_id AS id FROM earth_wait
            WHERE session_id=? AND question<=2 AND value IS NOT NULL
            UNION ALL SELECT a.question,a.value,p.shown_ms,p.probe_id FROM earth_probes p
            JOIN earth_probe_answers a USING(probe_id) WHERE p.session_id=? AND a.value IS NOT NULL
            ORDER BY at_ms""", (sid,sid))
        self.last_ratings = {"session_id": sid, "count": len({r["id"] for r in values}),
                             "latest": {str(r["question"]):r["value"] for r in values}}
        self.current = None
        self.release_camera()

    def shutdown(self):
        self.tick()
        with self.sql:
            if self.current:
                self.finish("interrupted")
        self.sql.close()

    def start(self, data):
        if self.current:
            return
        task = data.get("task", "")
        if not isinstance(task, str):
            raise ValueError("Task must be text.")
        task = task.strip()
        target = int(data["target_ms"])
        if len(task) > 120:
            raise ValueError("Task must be at most 120 characters.")
        if not 1 <= target <= 9007199254740991:
            raise ValueError("Enter a positive duration.")
        camera = bool(data.get("camera"))
        if camera and (not self.camera or self.camera.calibrating or not self.camera.ready or self.now() - self.camera.last > 1500):
            raise ValueError("Bring both eyes into view first.")
        if not camera:
            self.release_camera()
        elif self.camera.participant != self.participant():
            raise ValueError("Participant changed. Please reopen the preview.")
        self.adaptive.load()
        self.ema.new_session()
        sid = uuid.uuid4().hex
        self.sql.execute(
            """INSERT INTO earth_sessions
            (session_id,participant_id,task,started_ms,target_ms,status,is_demo,reminder_mode)
            VALUES (?,?,?,?,?,'running',?,?)""",
            (sid, self.participant(), task, epoch_ms() + self.offset, target, self.demo, "auto" if self.adaptive.auto else "passive"),
        )
        self.current = dict(
            self.sql.execute("SELECT * FROM earth_sessions WHERE session_id=?", (sid,)).fetchone()
        )
        self.origin = self.now()
        self.break_until = self.saved_at = 0
        self.current.update(steps=refocus.suggestions(task), elapsed_ms=0, wait_id=None, pause_id=None, reason=None, refocus=None, refocus_prompt=None)
        self.ema.start(camera)
        self.event("start", "Camera on" if camera else "Timer only")
        if camera:
            self.camera.begin()
            if self.camera.calibration:
                self.current.update(self.camera.calibration)
                self.sql.execute("""UPDATE earth_sessions SET eye_open=:eye_open, eye_closed=:eye_closed
                                    WHERE session_id=:session_id""", self.current)

    def command(self, data):
        action = data["action"]
        if not isinstance(action, str):
            raise ValueError("Invalid action.")
        if action == "advance" and (self.demo or self.ema.dev):
            self.offset += max(0, int(data["ms"]))
        self.tick()
        with self.sql:
            s = self.current
            if action == "start":
                self.start(data)
            elif action == "schedule" and data.get("session_id") == (s and s["session_id"]):
                self.ema.schedule(data["minutes"])
            elif action == "checkins" and data.get("session_id") == (s and s["session_id"]):
                self.ema.configure(data["enabled"])
            elif action.startswith("probe_"):
                self.ema.action(data)
            elif action == "reminders":
                if data.get("session_id") == (s and s["session_id"]):
                    self.adaptive.configure(data.get("automatic"))
            elif action == "end_rating":
                attention, fatigue = data.get("attention"), data.get("fatigue")
                if (type(attention) is not int or not 1 <= attention <= 6 or
                        type(fatigue) is not int or not 0 <= fatigue <= 100):
                    raise ValueError("Choose attention (1–6) and fatigue (0–100).")
                saved = self.sql.execute(
                    """UPDATE earth_sessions SET end_attention=?, end_fatigue=?, rated_ms=?
                       WHERE session_id=? AND participant_id=? AND is_demo=? AND rated_ms IS NULL
                       AND status IN ('complete','stopped')""",
                    (attention, fatigue, epoch_ms() + self.offset, data["session_id"],
                     self.participant(), self.demo),
                )
                if not saved.rowcount:
                    raise ValueError("Session unavailable or already rated.")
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
            elif action == "advance" and (self.demo or self.ema.dev):
                pass
            elif not s or s["session_id"] != data.get("session_id"):
                return
            elif action == "adaptive_shown":
                prompt = s.get("refocus_prompt")
                if prompt and prompt.get("automatic") and prompt["id"] == data.get("attempt_id"):
                    self.sql.execute("""UPDATE earth_refocus SET shown_ms=COALESCE(shown_ms,?)
                                      WHERE attempt_id=?""", (s["elapsed_ms"],prompt["id"]))
            elif action == "stop":
                self.finish("stopped")
            elif action == "camera_off":
                self.disconnect("Camera off")
            elif action == "pause" and s["status"] == "running":
                self.ema.cancel()
                refocus.close(self, "paused")
                self.end_wait("paused")
                s.update(status="paused", transition_ms=s["elapsed_ms"], refocus=None, reason=None, pause_id=self.event("Pause"))
                self.sql.execute("UPDATE earth_events SET pause_id=id WHERE id=?", (s["pause_id"],))
                self.save()
            elif action == "resume" and s["status"] == "paused" and s["pause_id"] == data.get("pause_id"):
                resume = self.event("Resume")
                self.sql.execute("UPDATE earth_events SET pause_id=? WHERE id IN (?,?)",
                                 (s["pause_id"], s["pause_id"], resume))
                s.update(status="running", transition_ms=s["elapsed_ms"], pause_id=None, reason=None)
                self.save()
            elif action == "reason" and s["status"] == "paused" and s["pause_id"] == data.get("pause_id"):
                if not s["reason"] and data["label"] in REASONS:
                    self.sql.execute(
                        "UPDATE earth_events SET label=?,reason_ms=? WHERE id=?",
                        (data["label"], s["elapsed_ms"], s["pause_id"]),
                    )
                    s["reason"] = data["label"]
            elif s["status"] == "running":
                if action in ("mark", "refocus") and self.ema.pending:
                    self.ema.close("interrupted")
                if action == "cancel_wait" and data.get("wait_id"):
                    self.end_wait("cancelled", data["wait_id"])
                elif action == "mark" and data["label"] in MARKS:
                    opened = min(s["elapsed_ms"], max(0, int(data["opened_ms"])))
                    refocus.close(self, "mark")
                    mark = self.event("Mark", data["label"], opened)
                    if data["label"] in ("Drifting", "Stuck"):
                        refocus.offer(self, mark, data["label"])
                elif action in ("refocus", "exit_refocus", "accept_refocus", "dismiss_refocus", "rate_refocus"):
                    refocus.command(self, data)
                elif action in ("shown", "answer", "dismiss"):
                    self.question(data)

    def release_camera(self):
        camera, self.camera = self.camera, None
        if camera:
            camera.release()

    def disconnect(self, reason):
        if self.current and self.camera:
            with self.sql:
                self.ema.cancel()
                self.adaptive.cancel("disconnected")
                self.event(reason)
        self.release_camera()

    def begin_wait(self, sid):
        self.tick()
        s = self.current
        if not s or sid != s["session_id"] or s["status"] != "running":
            raise ValueError("Start or resume a session first.")
        wait = uuid.uuid4().hex
        count = 3 if random.random() < DIFFICULTY_PROBABILITY else 2
        with self.sql:
            if self.ema.pending:
                self.ema.close("interrupted" if self.ema.pending["shown_ms"] is not None else "suppressed", "busy")
            self.adaptive.cancel("ai_wait")
            self.end_wait("cancelled")
            event = self.event("AI waiting")
            self.sql.execute("UPDATE earth_events SET wait_id=? WHERE id=?", (wait, event))
            self.sql.executemany(
                """INSERT INTO earth_wait
                (session_id, wait_id, question, request_ms, status) VALUES(?,?,?,?,'pending')""",
                [(sid, wait, q, s["elapsed_ms"]) for q in range(1, count + 1)],
            )
        s["wait_id"] = wait
        return wait, count

    def record_reply(self, wait):
        # First token and final answer are independent timestamps.
        s = self.current
        if not s or s["wait_id"] != wait or s.get("reply_deadline_ms") is not None:
            return
        self.sql.execute("UPDATE earth_wait SET reply_ms=? WHERE wait_id=?", (s["elapsed_ms"], wait))
        s["reply_deadline_ms"] = s["elapsed_ms"] + 60_000
        self.finish_questions()

    def finish_questions(self):
        s = self.current
        if s.get("reply_deadline_ms") is not None and not self.sql.execute(
            "SELECT 1 FROM earth_wait WHERE wait_id=? AND status='pending'", (s["wait_id"],)
        ).fetchone():
            self.end_wait("completed")

    def end_wait(self, reason, wait=None):
        s = self.current
        if not s or not s["wait_id"] or (wait and wait != s["wait_id"]):
            return
        self.sql.execute(
            """UPDATE earth_wait SET status=CASE WHEN status='pending' THEN ? ELSE status END,
            reply_ms=COALESCE(reply_ms,?) WHERE wait_id=?""",
            (reason, s["elapsed_ms"] if reason == "reply_ready" else None, s["wait_id"]),
        )
        s["wait_id"] = None
        s["reply_deadline_ms"] = None

    def question(self, data):
        s = self.current
        wait = data["wait_id"]
        if not wait or s["wait_id"] != wait:
            return
        if data["action"] == "dismiss":
            self.sql.execute(
                "UPDATE earth_wait SET status='dismissed' WHERE wait_id=? AND status='pending'", (wait,)
            )
            self.finish_questions()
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

        self.finish_questions()

    def state(self, client=None):
        self.tick()
        pid = self.participant()
        history = self.rows(
            """SELECT * FROM earth_sessions WHERE participant_id=? AND is_demo=?
            AND status NOT IN ('running','paused') ORDER BY started_ms DESC,rowid DESC""",
            (pid, self.demo),
        )
        return {
            "session": self.current,
            "pending_probe": self.ema.state(client),
            "last_ratings": self.last_ratings,
            "ema_test": self.ema.dev,
            "reminders": self.adaptive.state(),
            "history": history,
            "study_code": self.study_code(),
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
        result["probes"] = self.rows("SELECT * FROM earth_probes WHERE session_id=? ORDER BY trigger_ms", (sid,))
        probes = self.rows("""SELECT a.*, p.source, p.shown_ms FROM earth_probes p
            JOIN earth_probe_answers a USING(probe_id) WHERE session_id=? ORDER BY shown_ms,question""", (sid,))
        result["probe_answers"] = probes
        points = [dict(question=a["question"], value=a["value"], at_ms=a["request_ms"], source="ai",
                       shown=a["shown_ms"] is not None) for a in answers if a["question"] <= 2]
        points.extend(dict(question=a["question"], value=a["value"], at_ms=a["shown_ms"], source=a["source"],
                           shown=True) for a in probes)
        if session["rated_ms"] is not None:
            for q, field in enumerate(("end_attention", "end_fatigue"), 1):
                points.append(dict(question=q, value=session[field], at_ms=session["active_ms"]+session["paused_ms"],
                                   source="end", shown=True))
        result["rating_points"] = sorted(points, key=lambda a: (a["question"],a["at_ms"]))
        result["signals"] = dict(self.sql.execute(
            """SELECT COUNT(*) AS samples, SUM(valid) AS valid, COALESCE(SUM(interval_ms*valid),0) AS valid_ms,
               ROUND(AVG(CASE WHEN valid THEN (ear_left+ear_right)/2 END),3) AS ear,
               ROUND(100.0*SUM(closed*interval_ms*valid)/NULLIF(SUM(interval_ms*valid),0),2) AS perclos,
               SUM(CASE WHEN valid THEN blink END) AS blinks
               FROM earth_eyes WHERE session_id=? AND paused=0""", (sid,)
        ).fetchone())
        result["refocus"] = self.rows(
            "SELECT * FROM earth_refocus WHERE session_id=? ORDER BY rowid", (sid,))
        if export:
            if self.demo:
                raise ValueError("Demo sessions cannot be exported.")
            result["eyes"] = self.rows("SELECT * FROM earth_eyes WHERE session_id=? ORDER BY at_ms", (sid,))
            for answer in answers:
                answer.update(before_request(self.sql, sid, answer["request_ms"]))
        return result
