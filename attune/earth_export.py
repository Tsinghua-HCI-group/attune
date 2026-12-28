"""Pseudonymous, bounded-memory export of one Earth profile."""
import csv
import io
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from zipfile import ZipFile, ZIP_DEFLATED

# Explicit field lists keep free text and local identifiers out of study files.
QUERIES = {
    "probes": """SELECT p.* FROM selected s JOIN earth_probes p USING(session_id)
        ORDER BY s.started_ms,p.trigger_ms""",
    "probe_answers": """SELECT p.session_id,a.probe_id,a.question,a.value,a.status,a.answered_ms
        FROM selected s JOIN earth_probes p USING(session_id) JOIN earth_probe_answers a USING(probe_id)
        ORDER BY s.started_ms,p.trigger_ms,a.question""",
    "sessions": """SELECT s.session_id,s.started_ms,s.ended_ms,s.target_ms,s.active_ms,s.paused_ms,s.status,
        s.star,s.reminder_mode,s.interval_min,s.checkins_start,s.control_target_ms, length(s.task)>0 AS task_entered, s.vision_algorithm,s.eye_open,s.eye_closed,
        s.end_attention,s.end_fatigue,s.rated_ms,
        COUNT(e.at_ms) AS samples,COALESCE(SUM(e.valid),0) AS valid_samples,
        ROUND(AVG(CASE WHEN e.valid AND NOT e.paused THEN (e.ear_left+e.ear_right)/2 END),5) AS work_ear,
        SUM(CASE WHEN e.valid AND NOT e.paused THEN e.blink END) AS work_blinks,
        COALESCE(SUM(CASE WHEN e.valid AND NOT e.paused THEN e.interval_ms END),0) AS work_valid_ms,
        ROUND(100.0 * SUM(CASE WHEN e.valid AND NOT e.paused THEN e.closed*e.interval_ms END)
              / NULLIF(SUM(CASE WHEN e.valid AND NOT e.paused THEN e.interval_ms END),0),3) AS work_perclos_pct
        FROM selected s LEFT JOIN earth_eyes e USING(session_id)
        GROUP BY s.session_id ORDER BY s.started_ms""",
    "eyes": """SELECT e.session_id,e.at_ms,e.paused,e.ear_left,e.ear_right,e.valid,e.missing,
        e.closed,e.perclos AS perclos_60s_pct,e.coverage AS coverage_60s,e.idle_ms,e.interval_ms,
        e.blink,e.long_closure,e.blink_rate_60s,e.closure_threshold
        FROM selected s JOIN earth_eyes e USING(session_id) ORDER BY e.session_id,e.at_ms""",
    "events": """SELECT e.session_id,e.id AS event_id,e.pause_id,e.wait_id,e.at_ms,e.kind,
        CASE WHEN e.kind IN ('start','Pause','Mark') THEN e.label END AS label,e.opened_ms,e.reason_ms
        FROM selected s JOIN earth_events e USING(session_id) ORDER BY e.session_id,e.at_ms,e.id""",
    "ratings": """SELECT w.session_id,w.wait_id,w.question,w.request_ms,w.shown_ms,w.answered_ms,
        w.value,w.status,w.reply_ms,
        (w.answered_ms > w.reply_ms) AS answered_after_reply FROM selected s JOIN earth_wait w USING(session_id)
        ORDER BY w.session_id,w.request_ms,w.question""",
}

GUIDE = """Attune Earth • 研究数据说明 / Study data v4
probes.csv 每个候选一行。按 study_code、session_id、probe_id 关联 probe_answers.csv。
closure_rise 为两分钟持续闭眼比例升高，visibility_return 为不可见后恢复。blink_rise 只记 shadow。
trigger_ms 是确认时刻，shown_ms 为可见确认，差值为投递延迟。未展示无答案行。closed_ms 为结束时刻。
窗口证据 window_start_ms 到 window_end_ms，prior 和 recent 分别是前后两窗。闭眼率为百分数，眨眼率为次/分。
loss_start_ms 是首次无效，return_ms 是最终连续恢复起点。上述时点均为会话相对毫秒，含暂停。
context_code 为自报 computer 电脑工作、materials 查资料或副屏、waiting_ai 等 AI、phone 手机、away 短暂离开、other 其他。
每个已展示事件两行答案。Q1 注意力 1 在任务上到 6 不在任务上，Q2 脑力疲劳 0–100。未作答留空。
只保存主动提交的分值。展示与缺测不是走神标签。分析时区分 suppressed、not_shown、shadow 和实际展示。
TEST-ONLY 是隔离开发库，必须排除。checkins_start 为开始时的问卷开关，Always passive 和静音优先。
control_target_ms 是可选随机对照的有效工作时长目标。默认不开启。scheduled_control 与其他问卷共享限流。
每次导出包含该档案所有已结束的非演示记录，包括中断记录。重复导出时按 study_code + session_id
以最新包中的整轮数据替换旧记录，不能直接追加。不同设备或重建数据库会生成新编号。
编号为随机代号，精确时间仍可能识别个人，请仅向约定的研究人员分享。
所有 CSV 使用 UTF-8。空白表示缺失或旧版未采集，0 是有效数值。布尔值 1 是，0 否。
started_ms、ended_ms 和 rated_ms 为 Unix 毫秒时间戳。其他事件、评分、采样时间均相对本轮开始，含暂停。
ended_ms 由开始时间和单调计时的实际时长计算。异常关闭或旧版没有可靠结束时间时留空。
events 中 Resume 的 pause_id 指向对应 Pause 的 event_id，wait_id 可关联等待评分。
eye_open 和 eye_closed 是本轮预览的自选校准中位数。校准后闭眼阈值为从睁眼到闭眼变化幅度的 80%。
未校准时按默认 EAR 阈值估算，逐帧以 eyes.csv 的 closure_threshold 为准。闭眼比例包含眨眼。
ratings 中 request 前 60 秒包含暂停观测，仅用采样时刻严格早于请求的有效帧，coverage_60s 分母固定 60000。
valid_ms 为有效时长，paused_valid_ms 为其中暂停的时长。perclos_60s 单位为百分比。没有有效时长则留空。
sessions.csv 每轮一行。target_ms 目标，active_ms 工作，paused_ms 暂停。status 为 complete、stopped
或 interrupted。star 为达成目标，task_entered 为是否填写任务。vision_algorithm 为检测算法。
end_attention 为结束时自评 1 专注至 6 走神，end_fatigue 为 0 不疲劳至 100 非常疲劳。
samples 和 valid_samples 包含暂停。work_ 指标只计工作期间有效样本，ear 为双眼均值的帧平均，
blinks 为检测到的眨眼事件数，valid_ms 为有效采样时长，perclos_pct 为闭眼时长占有效时长百分比。
eyes.csv 每次采样一行。ear_left/right 为左右眼开合比，closed 为低于 closure_threshold，
valid 和 missing 表示有效性和缺失原因。blink、long_closure 是检测到的事件标志。
interval_ms 为计入统计的采样间隔，上限 500 毫秒。perclos_60s_pct、coverage_60s、blink_rate_60s
为滚动闭眼百分比、覆盖比例 0–1 和每分钟眨眼率，可包含暂停。idle_ms 是输入空闲时长，
Mac 和 Windows 仅反映采集页面内的活动，不能当作全系统空闲时长。纯计时没有眼部样本。
events.csv 是行为时间线。label 仅含模式、预设暂停原因或标记。opened_ms 为打开标记面板的时间，
reason_ms 为选择暂停原因的时间。任务、备注、自由文本、对话、视频均不包含在研究包内。
source 为 manual 表示主动评分，periodic 表示按工作分钟定时提问。interval_min 是本轮开始时的定时间隔（0 关闭）。
ratings.csv 只含 Ask AI 问卷。reply_ms 是首段到达时刻，首段后可再答 60 秒。answered_after_reply=1 代表作答时刻晚于首段，未作答或无回复时留空，按 wait_id 关联。question 1 注意力 1–6，2 疲劳 0–100，
3 难度 1–7。request/shown/answered/reply 分别为请求、展示、回答、收到回复时间。缺失请参考 status。
reminder_mode 为开始时的策略，auto 会从 Passive 学习后自动启用，passive 固定关闭。中途切换见 events。
refocus.csv 的 adaptive 来源表示自动提醒。baseline_pct 为前 10 分钟有效工作样本的闭眼百分比，
threshold_pct 取 15 与基线加 10 个百分点的较大者。prior_pct 和 recent_pct 为连续两分钟各自的闭眼百分比。
每分钟至少 48 秒有效。offered_ms 为发出提醒的相对时间。timeout 表示 15 秒无响应，disabled、ai_wait、
disconnected 分别表示关闭自动提醒、等待 AI 或断开。触发不代表走神，用户未必看到提醒。
refocus.csv 每行表示一次建议或尝试。source 为 mark（由 Drifting 或 Stuck 提供建议）、direct（主动）、
retry（重试，retry_of 指向上次 attempt_id）。mark_id 对应 events.csv 的 event_id。mark_opened_ms 为
打开 Mark 的时间，offered_ms 为生成建议的时间，accepted_ms 为接受建议的时间。
step 仅记录类别。started_ms 为开始小步骤，ended_ms 取实际提前结束或 30 秒到期，duration_ms 为两者之差。
action_ms 为最终操作时间，可晚于倒计时到期。outcome 可为 declined（继续工作）、dismissed（关闭）、
finish（主动完成）、skip、continue、retry、exit、mark、paused、complete（主计时结束）、stopped 或 interrupted。
异常退出时未知结束时间留空。recovery 为用户自报 yes、partly、no、skipped 或空白，recovery_ms 为作答时间。
任何操作或眼部变化都不能代替恢复自评。旧版本只有 events 中的 Refocus 开始事件，不回填结果。
pre 和 post 分别为尝试开始前、实际结束后最多 60 秒，按会话边界裁剪。window_ms 为可观察时间跨度，
valid_ms 为其中有效且未暂停的采样时长，coverage_60s 为 valid_ms/60000。ear 和 perclos_pct 按有效时长加权。
blinks_per_min 按有效时长折算，少于 5 秒留空。无有效帧不填生理值。相邻尝试窗口可能重叠，不排除其他干预。
"""


def eye_window(db, sid, start, stop):
    """Clip non-paused valid frame intervals to [start, stop), counting events once."""
    if start is None or stop is None:
        return (None,) * 6
    duration = max(0, stop - start)
    valid = closed = blinks = ear_time = 0
    ear_sum = 0.0
    for at, dt, left, right, shut, blink in db.execute(
        """SELECT at_ms,interval_ms,ear_left,ear_right,closed,blink FROM earth_eyes
           WHERE session_id=? AND at_ms>=? AND at_ms<? AND valid=1 AND paused=0""",
        (sid, start, stop + 500),
    ):
        overlap = max(0, min(at, stop) - max(at - (dt or 0), start))
        valid += overlap
        if shut:
            closed += overlap
        if blink and at < stop:
            blinks += 1
        if left is not None and right is not None:
            ear_sum += (left + right) * 0.5 * overlap
            ear_time += overlap
    return (duration, valid, round(valid / 60000, 5),
            round(ear_sum / ear_time, 5) if ear_time else None,
            round(100 * closed / valid, 3) if valid else None,
            round(60000 * blinks / valid, 3) if valid >= 5000 else None)


def refocus_rows(db):
    cursor = db.execute("""
        SELECT r.session_id,r.attempt_id,r.source,r.retry_of,r.mark_id,m.label AS mark,
               m.opened_ms AS mark_opened_ms,r.offered_ms,r.accepted_ms,r.step,
               r.started_ms,r.ended_ms,r.ended_ms-r.started_ms AS duration_ms,
               r.outcome,r.action_ms,r.recovery,r.recovery_ms,r.baseline_pct,r.threshold_pct,r.prior_pct,r.recent_pct,r.shown_ms,s.active_ms+s.paused_ms AS session_ms
        FROM selected s JOIN earth_refocus r USING(session_id)
        LEFT JOIN earth_events m ON m.id=r.mark_id AND m.session_id=s.session_id
        ORDER BY s.started_ms,r.rowid""")
    fields = ("window_ms", "valid_ms", "coverage_60s", "ear", "perclos_pct", "blinks_per_min")
    yield [c[0] for c in cursor.description[:-1]] + [
        prefix + field for prefix in ("pre_", "post_") for field in fields]
    for row in cursor:
        sid, start, end, total = row[0], row[10], row[11], row[-1]
        pre = eye_window(db, sid, max(0, start - 60000) if start is not None else None, start)
        post = eye_window(db, sid, end, min(total, end + 60000) if end is not None else None)
        yield (*row[:-1], *pre, *post)


def before_request(db, sid, request):
    # Timestamp, not insertion order, determines eligibility. Never include the reply interval.
    start = request - 60000
    valid, closed, paused = db.execute(
        """SELECT SUM(dt), SUM(dt * closed), SUM(dt * paused) FROM (
           SELECT MIN(interval_ms, at_ms - ?) AS dt, closed, paused FROM earth_eyes
           WHERE session_id=? AND valid=1 AND at_ms>=? AND at_ms<?)""",
        (start, sid, start, request),
    ).fetchone()
    return dict(valid_ms=valid or 0, paused_valid_ms=paused or 0, coverage_60s=(valid or 0) / 60000,
                perclos_60s=100 * (closed or 0) / valid if valid else None)


def rating_rows(db):
    rows = csv_rows(db, QUERIES["ratings"])
    yield [*next(rows), "valid_ms", "paused_valid_ms", "coverage_60s", "perclos_60s"]
    previous = None
    for row in rows:
        if row[:2] != previous:
            stats = before_request(db, row[0], row[3])
            previous = row[:2]
        yield (*row, *stats.values())


def csv_rows(db, query):
    cursor = db.execute(query)
    yield [c[0] for c in cursor.description]
    yield from cursor


def write_study_zip(path, participant, code, file):
    counts = {}
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db, \
            ZipFile(file, "w", compression=ZIP_DEFLATED, compresslevel=4) as archive:
        db.execute("BEGIN")
        db.execute("""CREATE TEMP TABLE selected AS SELECT * FROM earth_sessions
                      WHERE participant_id=? AND is_demo=0 AND status NOT IN ('running','paused')""",
                   (participant,))
        db.execute("CREATE INDEX selected_sid ON selected(session_id)")
        for name, query in {**QUERIES, "refocus": None}.items():
            if name == "ratings":
                rows = rating_rows(db)
            elif name == "refocus":
                rows = refocus_rows(db)
            else:
                rows = csv_rows(db, query)
            with archive.open(name + ".csv", "w", force_zip64=True) as output, \
                    io.TextIOWrapper(output, encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(["study_code", *next(rows)])
                counts[name] = 0
                for row in rows:
                    writer.writerow((code, *row))
                    counts[name] += 1
        archive.writestr("README.txt", GUIDE)
        archive.writestr("manifest.json", json.dumps({
            "schema": "attune-earth-v4", "study_code": code,
            "exported_utc": datetime.now(timezone.utc).isoformat(), "rows": counts,
        }, indent=2))
