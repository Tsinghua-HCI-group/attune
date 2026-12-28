"""One row per suggestion or attempt. Times are elapsed milliseconds in its Earth session."""
from uuid import uuid4

SCHEMA = """
CREATE TABLE IF NOT EXISTS earth_refocus (
    attempt_id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES earth_sessions,
    source TEXT NOT NULL, mark_id INTEGER REFERENCES earth_events,
    retry_of TEXT REFERENCES earth_refocus, offered_ms INTEGER, accepted_ms INTEGER,
    step TEXT, started_ms INTEGER, ended_ms INTEGER, outcome TEXT, action_ms INTEGER,
    recovery TEXT, recovery_ms INTEGER
);
CREATE INDEX IF NOT EXISTS earth_refocus_session ON earth_refocus(session_id, started_ms);
"""


def close(earth, outcome):
    s = earth.current
    prompt = s.get("refocus_prompt")
    attempt = s["refocus"] or prompt
    if not attempt:
        return
    now = s["elapsed_ms"]
    if s["refocus"]:
        end = min(now, attempt["until"])
    else:
        end = None
    earth.sql.execute(
        """UPDATE earth_refocus SET ended_ms=?, outcome=?, action_ms=?
           WHERE attempt_id=? AND outcome IS NULL""", (end, outcome, now, attempt["id"]))
    s["refocus"] = s["refocus_prompt"] = None


def offer(earth, mark_id, tag, source="mark"):
    s = earth.current
    key = uuid4().hex
    earth.sql.execute(
        """INSERT INTO earth_refocus(attempt_id,session_id,source,mark_id,offered_ms)
           VALUES(?,?,?,?,?)""", (key, s["session_id"], source, mark_id, s["elapsed_ms"]))
    s["refocus_prompt"] = {"id": key, "phase": "offer", "tag": tag}


# Only allowlisted instructions can appear in research files.
STEPS = {
    "general": ["Reopen your work", "Name the next action", "Do the first step"],
    "write": ["Write one sentence", "Outline one point", "Edit the last line"],
    "read": ["Read one paragraph", "Find the main claim", "Note one question"],
    "code": ["Open the next function", "Write one test case", "Trace one variable"],
    "study": ["Recall one concept", "Solve the first step", "Check one answer"],
    "zh": ["打开刚才的工作内容", "写下下一步要做的事", "动手完成第一小步"],
    "写作": ["写下下一句话", "列出一个论点", "修改上一句话"],
    "阅读": ["读完当前段落", "标出一句关键结论", "记下一个疑问"],
    "编程": ["找到要改的函数", "写一个测试用例", "跟踪一个变量"],
    "复习": ["回忆一个知识点", "写下解题第一步", "检查一道题的答案"],
}
PRESETS = {"One sentence", "One paragraph", "One idea"} | {v for group in STEPS.values() for v in group}


def suggestions(task):
    text = task.lower()
    zh = any("\u4e00" <= c <= "\u9fff" for c in task)
    for cn, en, words in [
        ("编程", "code", "代码 编程 调试 修复 code coding debug program python bug"),
        ("阅读", "read", "读 文献阅读 看书 read"),
        ("写作", "write", "写 论文 报告 文案 essay writ draft report"),
        ("复习", "study", "复习 学习 备考 考试 刷题 作业 study revis exam homework"),
        ("阅读", "read", "文献 paper article book"),
    ]:
        if any(w in text for w in words.split()):
            return STEPS[cn if zh else en]
    return STEPS["zh" if zh else "general"]


def start(earth, label, retry_of=None):
    s = earth.current
    now = s["elapsed_ms"]
    prompt = s.get("refocus_prompt")
    step = label if label in PRESETS else "Custom"
    if prompt and prompt["phase"] != "rating":
        key = prompt["id"]
        earth.sql.execute(
            """UPDATE earth_refocus SET accepted_ms=COALESCE(accepted_ms,?),started_ms=?,step=?
               WHERE attempt_id=?""", (now, now, step, key))
    else:
        key = uuid4().hex
        earth.sql.execute(
            """INSERT INTO earth_refocus(attempt_id,session_id,source,retry_of,started_ms,step)
               VALUES(?,?,?,?,?,?)""",
            (key, s["session_id"], "retry" if retry_of else "direct", retry_of, now, step))
    s["refocus_prompt"] = None
    s["refocus"] = {"id": key, "label": label, "until": now + 30000}
    earth.event("Refocus", label)


def command(earth, data):
    s = earth.current
    action = data["action"]
    active, prompt = s["refocus"], s.get("refocus_prompt")
    current = active or prompt
    key = current and current["id"]
    # Old clicks from another window must never close a newer attempt.
    if data.get("attempt_id") != key and not (action == "refocus" and "attempt_id" not in data):
        return
    now = s["elapsed_ms"]
    if action == "refocus" and not active:
        label = data["label"].strip()[:240]
        if not label:
            raise ValueError("Enter a small step.")
        start(earth, label)
    elif action == "accept_refocus" and prompt and prompt["phase"] == "offer":
        earth.sql.execute("UPDATE earth_refocus SET accepted_ms=? WHERE attempt_id=?", (now, key))
        prompt["phase"] = "choose"
    elif action == "dismiss_refocus" and prompt:
        if prompt["phase"] == "rating":
            s["refocus_prompt"] = None
        else:
            close(earth, "declined" if data.get("decline") and prompt["phase"] == "offer" else "dismissed")
    elif action == "exit_refocus" and active:
        result = data.get("result", "exit")
        if result not in ("finish", "skip", "continue", "retry", "exit", "mark"):
            raise ValueError("Unknown Refocus action.")
        if result in ("continue", "retry") and now < active["until"]:
            raise ValueError("The 30 seconds are still running.")
        close(earth, result)
        if result == "retry":
            start(earth, active["label"], retry_of=key)
        elif result in ("finish", "continue"):
            s["refocus_prompt"] = {"id": key, "phase": "rating"}
    elif action == "rate_refocus" and prompt and prompt["phase"] == "rating":
        value = data["value"]
        if value not in ("yes", "partly", "no", "skipped"):
            raise ValueError("Invalid recovery rating.")
        earth.sql.execute("UPDATE earth_refocus SET recovery=?,recovery_ms=? WHERE attempt_id=?",
                          (value, now, key))
        s["refocus_prompt"] = None
