"""Local, per-profile Refocus reminders. All durations are milliseconds."""
from . import refocus

BASE_MS = 600_000
WINDOW = 60_000
MIN_VALID = 48_000
COOLDOWN = 300_000
HOURLY_LIMIT = 3
EXPIRY = 15_000


class Adaptive:
    def __init__(self, earth):
        self.earth = earth
        self.profile = None
        self.reset()

    def reset(self):
        self.start = None
        self.previous = None
        self.valid = self.closed = 0

    def load(self):
        e = self.earth
        pid = e.participant()
        if pid == self.profile:
            return
        self.profile = pid
        self.reset()
        self.base = self.shut = 0
        row = e.sql.execute("SELECT automatic FROM earth_codes WHERE participant_id=?", (pid,)).fetchone()
        self.auto = not row or bool(row[0])
        # Rebuild from retained samples once per profile, including older sessions.
        sessions = e.sql.execute("""SELECT session_id FROM earth_sessions WHERE participant_id=?
            AND is_demo=? ORDER BY started_ms,rowid""", (pid, e.demo))
        for (sid,) in sessions:
            rows = e.sql.execute("""SELECT interval_ms,closed FROM earth_eyes WHERE session_id=?
                AND paused=0 AND valid=1 AND closed IS NOT NULL AND interval_ms>0
                ORDER BY at_ms""", (sid,))
            for dt, closed in rows:
                self.learn(dt, closed)
                if self.ready:
                    return

    def learn(self, dt, closed):
        dt = min(dt, BASE_MS - self.base, 500)
        self.base += dt
        self.shut += dt * int(closed)

    @property
    def ready(self):
        return self.base >= BASE_MS

    @property
    def threshold(self):
        return max(15, self.shut * 100 / BASE_MS + 10)

    def state(self):
        self.load()
        return dict(automatic=self.auto, ready=self.ready, valid_ms=self.base, required_ms=BASE_MS,
                    baseline_pct=round(100*self.shut/BASE_MS, 2) if self.ready else None,
                    threshold_pct=round(self.threshold, 2) if self.ready else None)

    def cancel(self, reason):
        self.reset()
        s = self.earth.current
        p = s and s.get("refocus_prompt")
        if p and p.get("automatic") and p["phase"] == "offer":
            refocus.close(self.earth, reason)

    def configure(self, enabled):
        if type(enabled) is not bool:
            raise ValueError("Choose a reminder mode.")
        e = self.earth
        self.load()
        e.study_code()
        e.sql.execute("UPDATE earth_codes SET automatic=? WHERE participant_id=?", (enabled, self.profile))
        self.auto = enabled
        self.cancel("disabled")
        if e.current:
            e.event("Auto enabled" if enabled else "Passive only")

    def observe(self, at, interval, valid, closed, paused):
        # Called once per stored frame, independent of how many windows are open.
        e = self.earth
        s = e.current
        if not s or s["status"] != "running" or paused:
            self.reset()
            return
        valid = valid and closed is not None
        if not self.ready:
            if valid:
                self.learn(interval, closed)
                if self.ready and self.auto:
                    e.event("Adaptive ready")
            return
        if (not self.auto or s["refocus"] or s["refocus_prompt"] or s["wait_id"]
                or s["target_ms"] - s["active_ms"] < 45000):
            self.reset()
            return
        if self.start is not None and at - interval >= self.start + 2 * WINDOW:
            self.reset()
        if self.start is None:
            self.start = at - interval
        # Split a sample at the boundary instead of counting it twice.
        while at >= self.start + WINDOW:
            boundary = self.start + WINDOW
            if valid:
                dt = max(0, boundary - max(at - interval, self.start))
                self.valid += dt
                self.closed += dt * int(closed)
            pct = self.closed * 100 / self.valid if self.valid >= MIN_VALID else 0
            high = pct >= self.threshold
            if valid and high and self.previous is not None:
                self.offer(pct)
                self.reset()
                return
            self.previous = pct if high else None
            self.start = boundary
            self.valid = self.closed = 0
        if valid:
            dt = min(interval, at - self.start)
            self.valid += dt
            self.closed += dt * int(closed)

    def offer(self, pct):
        e = self.earth
        s = e.current
        now = s["started_ms"] + s["elapsed_ms"]
        count, last = e.sql.execute("""SELECT COUNT(*),MAX(started_ms_abs) FROM (
            SELECT s.started_ms+r.offered_ms AS started_ms_abs FROM earth_refocus r
            JOIN earth_sessions s USING(session_id) WHERE s.participant_id=? AND s.is_demo=?
            AND r.source='adaptive') WHERE started_ms_abs>?""",
            (self.profile, e.demo, now - 3600000)).fetchone()
        if count >= HOURLY_LIMIT or (last is not None and now - last < COOLDOWN):
            return
        refocus.offer(e, None, "Adaptive", source="adaptive")
        p = s["refocus_prompt"]
        p.update(automatic=True, expires_ms=s["elapsed_ms"] + EXPIRY)
        e.sql.execute("""UPDATE earth_refocus SET baseline_pct=?,threshold_pct=?,prior_pct=?,recent_pct=?
                       WHERE attempt_id=?""", (100*self.shut/BASE_MS, self.threshold, self.previous, pct, p["id"]))
