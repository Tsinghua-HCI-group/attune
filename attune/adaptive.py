"""Local, per-profile Refocus reminders. All durations are milliseconds."""

from . import refocus

BASE_MS = 600_000
EXPIRY = 15_000


class Adaptive:
    def __init__(self, earth):
        self.earth = earth
        self.profile = None
        self.reset()

    def reset(self):
        self.earth.ema.reset()

    def load(self):
        e = self.earth
        pid = e.participant()
        if pid == self.profile:
            return
        self.profile = pid
        self.reset()
        self.base = self.shut = 0
        row = e.sql.execute(
            "SELECT automatic,checkins,interval_min FROM earth_codes WHERE participant_id=?", (pid,)
        ).fetchone()
        self.auto = not row or bool(row[0])
        e.ema.interval_min = row[2] if row else 0
        e.ema.enabled = bool(row and row[1]) or e.ema.dev
        # Rebuild from retained samples once per profile, including older sessions.
        sessions = e.sql.execute(
            """SELECT session_id FROM earth_sessions WHERE participant_id=?
            AND is_demo=? ORDER BY started_ms,rowid""",
            (pid, e.demo),
        )
        for (sid,) in sessions:
            rows = e.sql.execute(
                """SELECT interval_ms,closed FROM earth_eyes WHERE session_id=?
                AND paused=0 AND valid=1 AND closed IS NOT NULL AND interval_ms>0
                ORDER BY at_ms""",
                (sid,),
            )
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
        return {
            "interval_min": self.earth.ema.interval_min,
            "checkins": self.earth.ema.enabled,
            "muted": self.earth.ema.muted,
            "automatic": self.auto,
            "ready": self.ready,
            "valid_ms": self.base,
            "required_ms": BASE_MS,
            "baseline_pct": round(100 * self.shut / BASE_MS, 2) if self.ready else None,
            "threshold_pct": round(self.threshold, 2) if self.ready else None,
        }

    def cancel(self, reason):
        if reason != "timeout" and not (reason == "ai_wait" and self.earth.ema.enabled):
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
        self.earth.ema.cancel()
        self.cancel("disabled")
        if e.current:
            e.event("Auto enabled" if enabled else "Passive only")

    def observe(self, at, interval, valid, closed, paused, blink=None, algorithm="unknown"):
        e = self.earth
        s = e.current
        if not s or s["status"] != "running" or paused or e.demo:
            return
        valid = valid and closed is not None
        was_ready = self.ready
        if not was_ready and valid:
            self.learn(interval, closed)
            if self.ready and self.auto:
                e.event("Adaptive ready")
        if not self.auto or e.ema.muted or s["target_ms"] - s["active_ms"] < 45000:
            return
        if not e.ema.enabled and e.ema.busy():
            locked = e.ema.closure.locked
            self.reset()
            e.ema.closure.locked = locked
            return
        e.ema.sample(at, min(interval, 500), valid, closed, blink, algorithm, was_ready)

    def offer(self, prior, pct):
        e = self.earth
        s = e.current
        refocus.offer(e, None, "Adaptive", source="adaptive")
        p = s["refocus_prompt"]
        p.update(automatic=True, expires_ms=s["elapsed_ms"] + EXPIRY)
        e.sql.execute(
            """UPDATE earth_refocus SET baseline_pct=?,threshold_pct=?,prior_pct=?,recent_pct=?
                       WHERE attempt_id=?""",
            (100 * self.shut / BASE_MS, self.threshold, prior, pct, p["id"]),
        )
