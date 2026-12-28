"""Session-relative sampling and single-owner delivery of Earth check-ins."""

import random
from collections import deque
from statistics import median
from uuid import uuid4

SCHEMA = """
CREATE TABLE IF NOT EXISTS earth_probes (
  probe_id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES earth_sessions,
  source TEXT NOT NULL, rule_version TEXT NOT NULL DEFAULT '1.0', trigger_ms INTEGER NOT NULL,
  shown_ms INTEGER, closed_ms INTEGER, status TEXT NOT NULL, suppression_reason TEXT, algorithm TEXT,
  window_start_ms INTEGER, window_end_ms INTEGER, baseline_pct REAL, threshold_pct REAL,
  prior_pct REAL, recent_pct REAL, prior_valid_ms INTEGER, recent_valid_ms INTEGER,
  loss_start_ms INTEGER, return_ms INTEGER, blink_rate REAL, blink_baseline REAL,
  prior_blink_rate REAL, blink_threshold REAL, context_code TEXT, secondary_source TEXT,
  baseline_ready INTEGER, interacted_ms INTEGER
);
CREATE INDEX IF NOT EXISTS earth_probes_session ON earth_probes(session_id,trigger_ms);
CREATE TABLE IF NOT EXISTS earth_probe_answers (
  probe_id TEXT REFERENCES earth_probes, question INTEGER, value INTEGER,
  status TEXT NOT NULL, answered_ms INTEGER, PRIMARY KEY(probe_id,question)
);
CREATE TABLE IF NOT EXISTS earth_blink_baseline (
  participant_id TEXT, algorithm TEXT, idx INTEGER, bpm REAL,
  PRIMARY KEY(participant_id,algorithm,idx)
);
"""
CONTEXTS = ("computer", "materials", "waiting_ai", "phone", "away", "other")
WINDOW = 60000
MIN_VALID = 48000
CONTROL_SAMPLING = False  # Enable only in the study protocol that calls for controls.


class Visibility:
    def __init__(self):
        self.recent = deque()
        self.armed = False
        self.loss = self.returned = None

    @property
    def coverage(self):
        return sum(dt for _, dt in self.recent)

    def sample(self, at, dt, valid, work):
        cutoff = at - 30000
        while self.recent and self.recent[0][0] <= cutoff:
            self.recent.popleft()
        if self.recent:
            t, weight = self.recent[0]
            self.recent[0] = (t, min(weight, t - cutoff))
        if valid:
            self.recent.append((at, dt))
        if self.loss is not None:
            if at - self.loss > 120000:
                self.__init__()
            elif not valid:
                self.returned = None
            elif at - self.loss < 8000:
                self.loss = None
                self.armed = work >= 60000 and self.coverage >= 24000
            elif self.returned is None:
                self.returned = at
            elif at - self.returned >= 3000:
                evidence = {"loss_start_ms": self.loss, "return_ms": self.returned}
                self.__init__()
                return evidence
        elif valid:
            self.armed = work >= 60000 and self.coverage >= 24000
        elif self.armed:
            self.armed = False
            self.loss = at


class Minutes:
    """Split each interval at the exact minute boundary. A blink is a point event."""

    def __init__(self):
        self.start = None
        self.valid = self.closed = self.blinks = 0
        self.previous = None
        self.locked = False

    def sample(self, at, dt, valid, closed, blink=False):
        if self.start is None:
            self.start = at - dt
        boundary = self.start + WINDOW
        before = min(dt, max(0, boundary - (at - dt))) if valid else 0
        self.valid += before
        self.closed += before if closed else 0
        crossing = at > boundary
        event = int(bool(blink and valid))
        if not crossing:
            self.blinks += event
        if at < boundary:
            return
        result = (boundary, self.valid, self.closed, self.blinks)
        self.start = boundary
        self.valid = dt - before if valid else 0
        self.closed = self.valid if closed else 0
        self.blinks = event if crossing else 0
        return result

    def hit(self, value, threshold, coverage, current_valid):
        prior = self.previous
        self.previous = None
        if coverage < MIN_VALID:
            return
        if value < threshold:
            self.locked = False
            return
        self.previous = value, coverage
        if prior and current_valid and not self.locked:
            self.locked = True
            return prior


class EMA:
    def __init__(self, earth):
        self.e = earth
        self.enabled = self.dev = False
        self.interval_min = 0
        self.clients = {}
        self.pending = None
        self.new_session()

    def new_session(self):
        self.clients.clear()
        self.next_due = None
        self.control_target = None
        self.work_valid = 0
        self.muted = False
        self.skips = 0
        self.pending = None
        self.reset()

    def reset(self):
        self.trailing = deque()
        self.visibility = Visibility()
        self.closure = Minutes()
        self.blink = Minutes()
        self.last = None
        self.valid = False
        self.algorithm = None

    @property
    def now(self):
        return self.e.current["elapsed_ms"]

    def configure(self, enabled):
        if type(enabled) is not bool:
            raise ValueError("Choose whether to enable automatic check-ins.")
        e = self.e
        e.adaptive.load()
        e.study_code()
        if self.enabled != enabled:
            self.cancel()
            e.adaptive.cancel("disabled")
            self.enabled = enabled
            e.sql.execute(
                "UPDATE earth_codes SET checkins=? WHERE participant_id=?", (enabled, e.participant())
            )
            if e.current:
                e.event("Check-ins on" if enabled else "Check-ins off")

    def schedule(self, minutes):
        if type(minutes) is not int or minutes not in (0, 5, 10, 15):
            raise ValueError("Select a supported interval.")
        e = self.e
        e.adaptive.load()
        e.study_code()
        self.interval_min = minutes
        e.sql.execute(
            "UPDATE earth_codes SET interval_min=? WHERE participant_id=?", (minutes, e.participant())
        )
        if e.current:
            self.next_due = e.current["active_ms"] + minutes * WINDOW if minutes else None
            e.event(f"Timed check-ins {minutes} min" if minutes else "Timed check-ins off")
            if self.pending and self.pending["source"] == "periodic":
                self.close("cancelled")

    def start(self, camera):
        e = self.e
        if CONTROL_SAMPLING and camera and self.enabled and e.adaptive.auto and not e.demo:
            self.control_target = random.randint(6, 10) * WINDOW
        self.next_due = self.interval_min * WINDOW or None
        e.current["interval_min"] = self.interval_min
        e.current.update(checkins_start=int(self.enabled), control_target_ms=self.control_target)
        e.sql.execute(
            """UPDATE earth_sessions SET interval_min=:interval_min,checkins_start=:checkins_start,
                       control_target_ms=:control_target_ms WHERE session_id=:session_id""",
            e.current,
        )

    def control_due(self, at, dt, valid):
        if self.control_target is None:
            return False
        if valid:
            self.work_valid += dt
            self.trailing.append((at, dt))
        while self.trailing and self.trailing[0][0] <= at - WINDOW:
            self.trailing.popleft()
        if self.work_valid < self.control_target:
            return False
        self.control_target = None
        coverage = sum(min(weight, t - at + WINDOW) for t, weight in self.trailing)
        return valid and coverage >= MIN_VALID and self.visibility.loss is None

    def presence(self, client, view):
        self.clients = {k: v for k, v in self.clients.items() if self.now - v[0] < 1600}
        self.clients[client] = (self.now, view == "busy", view == "widget")
        if view == "busy" and self.pending and self.pending["shown_ms"] is None:
            self.close("suppressed", "busy")
            self.e.sql.commit()

    def busy(self):
        s = self.e.current
        return bool(
            s["wait_id"]
            or s["refocus"]
            or s["refocus_prompt"]
            or any(busy and self.now - t < 1600 for t, busy, _ in self.clients.values())
        )

    def rate(self):
        e = self.e
        now = e.current["started_ms"] + self.now
        count, last = e.sql.execute(
            """WITH sessions AS (
            SELECT session_id,started_ms FROM earth_sessions WHERE participant_id=? AND is_demo=?)
            SELECT COUNT(*), MAX(t) FROM (
              SELECT started_ms+shown_ms t FROM sessions JOIN earth_probes USING(session_id) WHERE source != 'manual'
              UNION ALL SELECT sessions.started_ms+shown_ms FROM sessions JOIN earth_refocus USING(session_id)
                WHERE source='adaptive') WHERE t>?""",
            (e.participant(), e.demo, now - 3600000),
        ).fetchone()
        if last is not None and now - last < 300000:
            return "cooldown"
        if count >= 3:
            return "hourly_limit"
        if e.sql.execute(
            """SELECT 1 FROM earth_sessions JOIN earth_wait USING(session_id)
                WHERE participant_id=? AND is_demo=? AND started_ms+shown_ms>? LIMIT 1""",
            (e.participant(), e.demo, now - 300000),
        ).fetchone():
            return "ai_cooldown"

    def block(self):
        if self.skips >= 2:
            return "consecutive_skips"
        if self.busy():
            return "busy"
        return self.rate()

    def eligible(self, source):
        e, s = self.e, self.e.current
        if source == "manual":
            return s and s["status"] == "running"
        return (
            s
            and s["status"] == "running"
            and (self.interval_min if source == "periodic" else self.enabled)
            and e.adaptive.auto
            and not self.muted
            and not e.demo
            and s["target_ms"] - s["active_ms"] >= 45000
            and (
                source == "periodic"
                or self.dev
                or (e.camera and e.camera.live and e.camera.participant == s["participant_id"])
            )
        )

    def authorized(self):
        e = self.e
        pid = e.participant()
        profile = e.db.get_participant(pid)
        return bool(profile and profile["eye_consent_granted"] and e.db.get_setting("participant_id") == pid)

    def candidate(self, source, at, **evidence):
        e, s = self.e, self.e.current
        if not self.eligible(source):
            return
        needs_camera = source not in ("manual", "periodic") and not self.dev
        if needs_camera and not self.authorized():
            return
        shadow = source == "blink_rise"
        reason = None if shadow or source == "manual" else ("busy" if self.pending else self.block())
        status = "shadow" if shadow else "suppressed" if reason else "pending"
        key = uuid4().hex
        row = dict(
            probe_id=key,
            session_id=s["session_id"],
            source=source,
            trigger_ms=at,
            status=status,
            suppression_reason=reason,
            algorithm=self.algorithm,
            baseline_ready=e.adaptive.ready,
            closed_ms=None if status == "pending" else self.now,
            **evidence,
        )
        e.sql.execute(
            f"INSERT INTO earth_probes ({','.join(row)}) VALUES ({','.join('?' for _ in row)})",
            tuple(row.values()),
        )
        if status == "pending":
            self.pending = {
                "probe_id": key,
                "source": source,
                "needs_camera": needs_camera,
                "trigger_ms": at,
                "owner": None,
                "shown_ms": None,
                "deadline": at + 15000,
                "touched": False,
            }

    def blink_window(self, result, valid):
        end, coverage, _, count = result
        if coverage < MIN_VALID:
            self.blink.previous = None
            return
        rate = count * WINDOW / coverage
        if len(self.rates) < 10:
            self.rates.append(rate)
            self.e.sql.execute(
                "INSERT OR IGNORE INTO earth_blink_baseline VALUES (?,?,?,?)",
                (self.e.participant(), self.algorithm, len(self.rates), rate),
            )
            return
        base = median(self.rates)
        threshold = max(1.5 * base, base + 5)
        prior = self.blink.hit(rate, threshold, coverage, valid)
        if base and prior:
            self.candidate(
                "blink_rise",
                self.last,
                window_start_ms=end - 2 * WINDOW,
                window_end_ms=end,
                prior_valid_ms=prior[1],
                recent_valid_ms=coverage,
                blink_baseline=base,
                blink_threshold=threshold,
                prior_blink_rate=prior[0],
                blink_rate=rate,
            )

    def sample(self, at, dt, valid, closed, blink, algorithm, was_ready):
        e, s = self.e, self.e.current
        if self.last is not None and at <= self.last:
            return
        if self.last is not None and (at - self.last > 1000 or self.algorithm != algorithm):
            if self.pending and self.pending["needs_camera"]:
                self.close("cancelled")
            self.reset()
            dt = 0
        if self.algorithm is None:
            self.algorithm = algorithm
            self.rates = [
                r[0]
                for r in e.sql.execute(
                    """SELECT bpm FROM earth_blink_baseline
                WHERE participant_id=? AND algorithm=? ORDER BY idx""",
                    (e.participant(), algorithm),
                )
            ]
        self.last, self.valid = at, valid
        work = at - s.get("transition_ms", 0)
        returned = self.visibility.sample(at, dt, valid, work) if self.enabled else None
        control = self.control_due(at, dt, valid) if self.enabled else False
        if self.enabled or len(self.rates) < 10:
            window = self.blink.sample(at, dt, valid and blink is not None, closed, blink)
            if window:
                self.blink_window(window, valid)
        if was_ready:
            window = self.closure.sample(at, dt, valid, closed)
            if window:
                end, coverage, shut, _ = window
                pct = 100 * shut / coverage if coverage else 0
                prior = self.closure.hit(pct, e.adaptive.threshold, coverage, valid)
                if prior:
                    if self.enabled:
                        self.candidate(
                            "closure_rise",
                            at,
                            window_start_ms=end - 2 * WINDOW,
                            window_end_ms=end,
                            prior_valid_ms=prior[1],
                            recent_valid_ms=coverage,
                            baseline_pct=e.adaptive.shut / 6000,
                            threshold_pct=e.adaptive.threshold,
                            prior_pct=prior[0],
                            recent_pct=pct,
                            secondary_source="visibility_return" if returned else None,
                            **(returned or {}),
                        )
                    elif not self.busy() and not self.rate():
                        e.adaptive.offer(prior[0], pct)
                    return
        if returned:
            self.candidate("visibility_return", at, **returned)
        elif control:
            self.candidate("scheduled_control", at, window_start_ms=at - WINDOW, window_end_ms=at)

    def cancel(self):
        self.close("cancelled")
        self.reset()

    def tick(self):
        s = self.e.current
        if self.next_due and s["status"] == "running" and s["active_ms"] >= self.next_due:
            self.next_due = s["active_ms"] + self.interval_min * WINDOW
            if not self.pending and self.visibility.loss is None:
                self.candidate("periodic", self.now)
        if self.last is not None and self.now - self.last > 1000:
            if self.pending and self.pending["needs_camera"]:
                self.close("cancelled")
            self.e.adaptive.cancel("disconnected")
        p = self.pending
        if not p:
            return
        if p["needs_camera"] and (not self.e.camera or not self.e.camera.live or not self.authorized()):
            self.cancel()
        elif self.now >= p["deadline"]:
            self.close("timed_out" if p["shown_ms"] is not None else "not_shown")
        elif p["shown_ms"] is None and not self.eligible(p["source"]):
            self.close("cancelled")
        elif p["shown_ms"] is None and p["owner"] and self.now - p["claimed"] > 2000:
            p["owner"] = None

    def close(self, status, reason=None, values=(None, None), context=None):
        p = self.pending
        if not p:
            return
        e, key = self.e, p["probe_id"]
        e.sql.execute(
            """UPDATE earth_probes SET closed_ms=?, status=?, suppression_reason=?, context_code=?
                       WHERE probe_id=?""",
            (self.now, status, reason, context, key),
        )
        if p["shown_ms"] is not None:
            for q, value in enumerate(values, 1):
                label = "answered" if value is not None else "skipped" if status == "submitted" else status
                e.sql.execute(
                    """UPDATE earth_probe_answers SET value=?,status=?,answered_ms=?
                    WHERE probe_id=? AND question=?""",
                    (value, label, self.now if value is not None else None, key, q),
                )
            if p["source"] != "manual" and status in ("skipped", "timed_out"):
                self.skips += 1
            elif p["source"] != "manual" and status == "submitted":
                self.skips = 0
        self.pending = None

    def action(self, data):
        s = self.e.current
        client = data.get("client")
        if (
            not s
            or data.get("session_id") != s["session_id"]
            or not isinstance(client, str)
            or not 1 <= len(client) <= 100
            or self.e.db.get_setting("participant_id") != s["participant_id"]
        ):
            return
        action = data["action"]
        if action == "probe_manual":
            if self.pending or s["refocus"] or s["refocus_prompt"] or s["wait_id"]:
                raise ValueError("Finish the current check-in or close the open panel first.")
            self.candidate("manual", self.now)
            if self.pending:
                self.pending.update(owner=client, claimed=self.now)
            return
        if action == "probe_simulate" and self.dev:
            self.candidate("visibility_return", self.now, rule_version="TEST-ONLY")
            return
        p = self.pending
        if not p or p["probe_id"] != data.get("probe_id"):
            return
        if p["needs_camera"] and not self.authorized():
            self.cancel()
            return
        if action == "probe_interrupt":
            if not p["owner"] or p["owner"] == client:
                self.close("interrupted" if p["shown_ms"] is not None else "suppressed", "busy")
            return
        if action == "probe_claim" and not p["owner"] and data.get("visible") is True:
            if p["needs_camera"] and not self.valid:
                return
            if not data.get("widget") and any(w and self.now - t < 1200 for t, _, w in self.clients.values()):
                return
            if p["source"] != "manual" and (reason := self.block()):
                self.close("suppressed", reason)
                return
            p.update(owner=client, claimed=self.now)
        if p["owner"] != client:
            return
        key = p["probe_id"]
        if p["shown_ms"] is None:
            if action != "probe_shown" or data.get("visible") is not True:
                return
            if p["needs_camera"] and not self.valid:
                p["owner"] = None
                return
            if p["source"] != "manual" and (reason := self.block()):
                self.close("suppressed", reason)
                return
            p.update(shown_ms=self.now, deadline=self.now + (60000 if p["source"] == "manual" else 15000))
            if p["source"] == "periodic":
                self.next_due = s["active_ms"] + self.interval_min * WINDOW
            self.e.sql.execute(
                "UPDATE earth_probes SET shown_ms=?,status='shown' WHERE probe_id=?", (self.now, key)
            )
            self.e.sql.executemany(
                "INSERT INTO earth_probe_answers VALUES (?,?,NULL,'pending',NULL)", [(key, 1), (key, 2)]
            )
        elif action == "probe_touch" and not p["touched"]:
            p.update(touched=True, deadline=p["shown_ms"] + 60000)
            self.e.sql.execute("UPDATE earth_probes SET interacted_ms=? WHERE probe_id=?", (self.now, key))
        elif action == "probe_skip":
            self.close("skipped")
        elif action == "probe_mute":
            self.muted = True
            self.cancel()
            self.e.event("Automatic prompts muted")
        elif action == "probe_submit":
            q1, q2, context = data.get("q1"), data.get("q2"), data.get("context")
            if q1 is None and q2 is None:
                raise ValueError("Answer at least one question.")
            for value, low, high in ((q1, 1, 6), (q2, 0, 100)):
                if value is not None and (type(value) is not int or not low <= value <= high):
                    raise ValueError("Invalid rating.")
            if context is not None and context not in CONTEXTS:
                raise ValueError("Unknown context.")
            self.close("submitted", values=(q1, q2), context=context)

    def state(self, client):
        p = self.pending
        if not p:
            return None
        return {
            "probe_id": p["probe_id"],
            "manual": p["source"] == "manual",
            "mine": bool(client and client == p["owner"]),
            "available": not p["owner"],
            "shown": p["shown_ms"] is not None,
        }
