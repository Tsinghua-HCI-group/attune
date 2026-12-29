"""Local-only fatigue charts. Timing excludes pauses, and gaps break the line."""
from io import BytesIO
from statistics import mean
from threading import Lock
from textwrap import wrap

_LOCK = Lock()
INK = "#142e46"
MUTED = "#526b80"
TEAL = "#008479"
SOURCES = {
    "manual": ("Manual", "#7448a4", "^"),
    "ai": ("Ask AI", "#096ac5", "o"),
    "periodic": ("Scheduled", TEAL, "s"),
    "eye": ("Eye-triggered", "#b75e12", "D"),
    "scheduled_control": ("Control", "#5b7390", "o"),
    "end": ("Session end", "#bd5921", "D"),
}


def session(label, active_ms, events, points):
    changes = sorted((e["at_ms"], e["kind"]) for e in events if e["kind"] in ("Pause", "Resume"))
    start = None
    pauses = []
    for t, kind in changes:
        if kind == "Pause":
            start = t
        elif start is not None:
            pauses.append((start, t))
            start = None
    if start is not None:
        pauses.append((start, float("inf")))
    samples = []
    previous = None
    for t, source, value in sorted(points, key=lambda p: p[0]):
        if value is None:
            previous = None
            continue
        active = t - sum(max(0, min(t, b) - a) for a, b in pauses)
        link = previous is not None and source != "end" and not any(previous <= a <= t for a, _ in pauses)
        minute = active_ms if source == "end" else max(0, min(active, active_ms))
        samples.append((minute / 60000, value, source if source in SOURCES else "eye", link))
        previous = t if source != "end" else None
    return label, active_ms / 60000, samples


def describe(minutes, samples):
    ratings = [(x, y) for x, y, src, _ in samples if src != "end"]
    end = next((v for _, v, src, _ in samples if src == "end"), None)
    if not ratings:
        return f"Only the end rating ({end}/100) was recorded. There is no within-session trend."
    first, last = ratings[0], ratings[-1]
    if len(ratings) == 1:
        text = f"One rating of {first[1]} was recorded at minute {first[0]:.1f}. A single rating cannot show a trend."
    else:
        values = [v for _, v in ratings]
        text = (f"The first rating was {first[1]} at minute {first[0]:.1f}. The last was {last[1]} at minute "
                f"{last[0]:.1f}. Scores ranged from {min(values)} to {max(values)}.")
        early = [v for x, v in ratings if x < minutes/2]
        late = [v for x, v in ratings if x >= minutes/2]
        if len(early) >= 2 and len(late) >= 2:
            text += (f" Average fatigue was {mean(early):.1f} in the first half ({len(early)} ratings) "
                     f"and {mean(late):.1f} in the second ({len(late)} ratings).")
        elif minutes - last[0] >= 5:
            text += f" The final {minutes-last[0]:.1f} active minutes had no further check-ins."
    if end is not None:
        text += f" The separate end rating was {end}."
    return text


def render(sessions, participant, fmt):
    from matplotlib.figure import Figure
    from matplotlib.lines import Line2D
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.backends.backend_pdf import PdfPages

    with _LOCK:
        out = BytesIO()
        fig = Figure(figsize=(14, 9), facecolor="white")
        FigureCanvasAgg(fig)
        fig.text(.07, .925, "Mental fatigue", fontsize=24, weight="bold", color=INK)
        fig.text(.07, .883, participant, fontsize=14, color=MUTED)
        handles = [Line2D([], [], marker=m, color=c, ms=8, ls="", label=name)
                   for src, (name,c,m) in SOURCES.items()
                   if any(p[2] == src for _, _, points in sessions for p in points)]
        fig.legend(handles=handles, loc="upper right", bbox_to_anchor=(.965,.952),
                   frameon=False, ncol=3, columnspacing=1.1, handlelength=1.1, labelcolor=INK, fontsize=12)
        n = len(sessions)
        for j,(label,minutes,points) in enumerate(sessions):
            h = .77/n
            ax = fig.add_axes([.087,.838-(j+1)*h+.055,.852,h-.108])
            ax.set_xlim(0,max(minutes, .1))
            ax.set_ylim(-5,108)
            ax.set_yticks([0,50,100])
            ax.set_ylabel("Fatigue", color=MUTED, labelpad=11, fontsize=11)
            ticks = [max(minutes, .1)*i/5 for i in range(6)]
            ax.set_xticks(ticks, [f"{round(x*60)//60:02}:{round(x*60)%60:02}" for x in ticks])
            ax.tick_params(length=0, pad=6, colors=MUTED, labelsize=10.5)
            ax.grid(axis="y", color="#dce6ed")
            for spine in ax.spines.values():
                spine.set_visible(False)
            ax.set_title(label,loc="left",fontsize=14,color=INK,weight="bold",pad=10)
            values = [p[1] for p in points if p[2] != "end"]
            summary = f"{len(values)} check-in{'s' if len(values)!=1 else ''}   /   Mean {mean(values):.1f}" if values else "End rating only"
            ax.set_title(summary,loc="right",fontsize=12,color=MUTED,pad=10)
            labels = []
            for i,(x,y,src,link) in enumerate(points):
                if link:
                    ax.plot([points[i-1][0], x], [points[i-1][1], y], lw=2, color=TEAL, ls=(0,(4,3)))
                _,c,marker = SOURCES[src]
                ax.scatter(x,y,color=c,s=88,edgecolors="white",linewidths=1.2,marker=marker,zorder=3,clip_on=False)
                # Avoid label collisions where check-ins are close together.
                xx = x/max(minutes,.1)
                offset = -15 if y>84 else 14
                scale = (h-.108)*9*72/113
                for dy in (offset,-offset,2*offset,-2*offset):
                    yy = y*scale+dy
                    if -3 < yy < 108*scale+4 and not any(abs(xx-a)<.036 and abs(yy-b)<12 for a,b in labels):
                        ax.annotate(str(y),(x,y),xytext=(0,dy),textcoords="offset points",
                                    ha="center",va="center",color=INK,fontsize=11,weight="bold")
                        labels.append((xx,yy))
                        break
        fig.text(.51,.044,"Active work time (min:sec)",ha="center",fontsize=12,color=INK)
        if fmt == "png":
            fig.savefig(out, format="png", dpi=200)
        else:
            with PdfPages(out) as pdf:
                pdf.savefig(fig)
                page = Figure(figsize=(14,9))
                page.text(.07,.91,"Fatigue report",fontsize=24,weight="bold",color=INK)
                page.text(.07,.865,participant,fontsize=14,color=MUTED)
                all_scores = [y for _,_,p in sessions for _,y,src,_ in p if src!="end"]
                intro = (f"Across {len(all_scores)} in-session ratings, average fatigue was {mean(all_scores):.1f} out of 100."
                         if all_scores else "Only end-of-session ratings are available.")
                page.text(.07,.783,intro,fontsize=16,color=TEAL,weight="bold")
                for i,(label,minutes,points) in enumerate(sessions):
                    y=.70-.154*i
                    page.text(.07,y,label,fontsize=14,weight="bold",color=INK)
                    page.text(.07,y-.042,"\n".join(wrap(describe(minutes,points),110)),va="top",fontsize=13,color=INK,linespacing=1.45)
                page.text(.07,.205,"Reading the curves",fontsize=14,weight="bold",color=INK)
                note=("Fatigue ranges from 0 (none) to 100 (extreme). Each point is a self-report. Dashed lines connect "
                      "successive answers for readability and stop at pauses or unanswered prompts. The mean weights each "
                      "check-in equally and excludes end ratings. Gaps have no estimated scores. These ratings describe how "
                      "you felt and cannot establish whether your attention or performance changed.")
                page.text(.07,.166,"\n".join(wrap(note,119)),va="top",fontsize=12,color=MUTED,linespacing=1.5)
                pdf.savefig(page)
        return out.getvalue()


def recent(earth):
    """Read a compact snapshot on the event-loop thread before rendering."""
    from datetime import datetime

    if earth.demo:
        return []
    rows = earth.rows("""
        SELECT session_id, started_ms, active_ms, paused_ms, end_fatigue
        FROM earth_sessions AS s
        WHERE participant_id=? AND is_demo=0 AND status NOT IN ('running', 'paused')
          AND (end_fatigue IS NOT NULL OR EXISTS (
            SELECT 1 FROM earth_wait w WHERE w.session_id=s.session_id AND question=2 AND value IS NOT NULL
          ) OR EXISTS (
            SELECT 1 FROM earth_probes p JOIN earth_probe_answers a USING(probe_id)
            WHERE p.session_id=s.session_id AND p.shown_ms IS NOT NULL AND a.question=2 AND a.value IS NOT NULL
          ))
        ORDER BY started_ms DESC, s.rowid DESC LIMIT 3""", (earth.participant(),))
    result = []
    for s in reversed(rows):
        sid = s["session_id"]
        points = list(earth.sql.execute("""
            SELECT request_ms, 'ai', value FROM earth_wait WHERE session_id=? AND question=2
            UNION ALL
            SELECT p.shown_ms, p.source, a.value FROM earth_probes p
            JOIN earth_probe_answers a USING(probe_id)
            WHERE p.session_id=? AND a.question=2 AND p.shown_ms IS NOT NULL""", (sid, sid)))
        if s["end_fatigue"] is not None:
            points.append((s["active_ms"] + s["paused_ms"], "end", s["end_fatigue"]))
        events = earth.rows("SELECT at_ms, kind FROM earth_events WHERE session_id=?", (sid,))
        label = datetime.fromtimestamp(s["started_ms"]/1000).strftime("%Y-%m-%d    /    %H:%M")
        result.append(session(label, s["active_ms"], events, points))
    return result


def html_report(sessions, participant="Your sessions"):
    """Render a self-contained view without task text, raw signals or profile IDs."""
    import json
    from .config import STATIC_DIR

    payload = json.dumps([participant, sessions], allow_nan=False).replace("<", r"\u003c")
    page = (STATIC_DIR / "fatigue.html").read_text(encoding="utf-8")
    return page.replace("/*REPORT*/null", payload)
