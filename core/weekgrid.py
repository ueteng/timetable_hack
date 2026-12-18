"""Timetables as HTML grids with time running left to right.

- week_html: one row per day (a section's, teacher's or room's week);
- day_html: one row per room for one day (the classic "rooms down the side" view).

Each class is a coloured block placed by its start and length; classes that overlap in one
row (a clash) are stacked in separate lanes and outlined in red. Inline CSS only, so the
same HTML works inside the app and in a downloaded file.
"""
import hashlib
import html

from core.timeparse import DAYS

PALETTE = ["#dbeafe", "#dcfce7", "#fef3c7", "#fce7f3", "#e0e7ff", "#ccfbf1", "#ffedd5",
           "#ede9fe", "#fee2e2", "#ecfccb", "#cffafe", "#f5f5f4"]
BORDER = ["#3b82f6", "#22c55e", "#f59e0b", "#ec4899", "#6366f1", "#14b8a6", "#f97316",
          "#8b5cf6", "#ef4444", "#84cc16", "#06b6d4", "#78716c"]
LANE = 58          # px height of one lane of blocks
LABEL = 112        # px width of the row labels

CSS = f"""
<style>
.hg{{font-family:system-ui,-apple-system,Segoe UI,sans-serif;font-size:12px;overflow-x:auto;border:1px solid #334155;border-radius:8px;background:#fff;margin-bottom:14px}}
.hg .in{{min-width:900px}}
.hg .r{{display:flex;border-top:1px solid #e2e8f0}}
.hg .r:first-child{{border-top:none}}
.hg .lab{{flex:0 0 {LABEL}px;padding:6px 8px;background:#f8fafc;color:#0f172a;font-weight:600;border-right:1px solid #e2e8f0;box-sizing:border-box}}
.hg .lab small{{display:block;font-weight:400;color:#64748b;font-size:11px}}
.hg .tr{{position:relative;flex:1}}
.hg .hd .lab,.hg .hd .tr{{background:#1e293b;color:#fff}}
.hg .hd .tr span{{position:absolute;top:0;padding:6px 0 6px 4px;font-weight:600;font-variant-numeric:tabular-nums}}
.hg .gl{{position:absolute;top:0;bottom:0;border-left:1px solid #e2e8f0}}
.hg .gl.h{{border-left-color:#cbd5e1}}
.hg .c{{position:absolute;padding:3px 6px;border-radius:5px;border-left:4px solid;box-sizing:border-box;overflow:hidden;color:#0f172a;line-height:1.25;white-space:nowrap}}
.hg .c b{{display:block;font-size:12px;overflow:hidden;text-overflow:ellipsis}}
.hg .c span{{display:block;color:#334155;font-size:11px;overflow:hidden;text-overflow:ellipsis}}
.hg .x{{outline:2px solid #dc2626}}
.hg .empty{{color:#94a3b8;font-style:italic;padding:8px}}
</style>
"""


def _colour(key):
    i = int(hashlib.md5(key.encode()).hexdigest(), 16) % len(PALETTE)
    return PALETTE[i], BORDER[i]


def _hhmm(m):
    return f"{m // 60:02d}:{m % 60:02d}"


def _lanes(sessions):
    """Greedy lanes: overlapping classes go to different lanes. Returns [(session, lane)], lanes, clashing ids."""
    placed, ends, clash = [], [], set()
    for s in sorted(sessions, key=lambda s: (s.start, -s.end)):
        for i, e in enumerate(ends):
            if e <= s.start:
                ends[i] = s.end
                placed.append((s, i))
                break
        else:
            ends.append(s.end)
            placed.append((s, len(ends) - 1))
    for i, (a, _) in enumerate(placed):
        for b, _ in placed[i + 1:]:
            if a.start < b.end and b.start < a.end:
                clash.update({id(a), id(b)})
    return placed, max(1, len(ends)), clash


def _grid(rows, start, end, line2, colour_by="course"):
    """rows: [(label, sublabel, sessions)]; line2(session) -> second line of a block."""
    span = end - start
    pct = lambda m: (m - start) * 100 / span
    hours = range(start - start % 60 + (60 if start % 60 else 0), end, 60)
    ticks = "".join(f'<span style="left:{pct(h):.3f}%">{_hhmm(h)}</span>' for h in hours)
    lines = "".join(f'<div class="gl{" h" if m % 60 == 0 else ""}" style="left:{pct(m):.3f}%"></div>'
                    for m in range(start, end, 30) if m > start)
    out = [CSS, '<div class="hg"><div class="in">',
           f'<div class="r hd"><div class="lab"></div><div class="tr" style="height:30px">{ticks}</div></div>']
    for label, sub, sessions in rows:
        placed, n, clash = _lanes(sessions)
        blocks = []
        for s, lane in placed:
            bg, bd = _colour(s.alias if colour_by == "course" else s.section)
            kind = "Lab" if s.type.lower().startswith("lab") else "Theory"
            second = line2(s)
            tip = html.escape(f"{s.alias} ({kind}) {s.day} {_hhmm(s.start)}-{_hhmm(s.end)} | {second}")
            blocks.append(
                f'<div class="c{" x" if id(s) in clash else ""}" title="{tip}" style="left:calc({pct(s.start):.3f}% + 1px);'
                f'width:calc({(s.end - s.start) * 100 / span:.3f}% - 2px);top:{lane * LANE + 2}px;height:{LANE - 4}px;'
                f'background:{bg};border-left-color:{bd}">'
                f"<b>{html.escape(s.alias)}{' · Lab' if kind == 'Lab' else ''}</b>"
                f"<span>{html.escape(second)}</span><span>{_hhmm(s.start)}-{_hhmm(s.end)}</span></div>")
        subl = f"<small>{html.escape(sub)}</small>" if sub else ""
        out.append(f'<div class="r"><div class="lab">{html.escape(label)}{subl}</div>'
                   f'<div class="tr" style="height:{n * LANE}px">{lines}{"".join(blocks)}</div></div>')
    out.append("</div></div>")
    return "".join(out)


def _bounds(sessions, start, end):
    if sessions:
        start = min(start, min(s.start for s in sessions) // 60 * 60)
        end = max(end, -(-max(s.end for s in sessions) // 60) * 60)
    return start, end


def week_html(sessions, show="section", start=8 * 60, end=18 * 60, days=None, colour_by="course"):
    """A week: one row per day, time across. show picks the block's second line:
    'teacher' (for a section's week) or 'section' (for a teacher's or room's week; adds the room)."""
    used = {s.day for s in sessions}
    base = days or DAYS[:5]
    days = [d for d in DAYS if d in base or d in used]
    start, end = _bounds(sessions, start, end)
    if show == "teacher":
        line2 = lambda s: f"{'; '.join(s.teachers)} · {s.room}"
    else:
        line2 = lambda s: f"{s.program} S{s.semester} {s.section} · {s.room}"
    rows = [(d, "", [s for s in sessions if s.day == d]) for d in days]
    return _grid(rows, start, end, line2, colour_by)


def day_html(sessions, day, rooms, start=8 * 60, end=18 * 60):
    """One day: one row per room, time across. rooms: [(name, kind)] in display order."""
    todays = [s for s in sessions if s.day == day]
    start, end = _bounds(todays, start, end)
    line2 = lambda s: f"{s.program} S{s.semester} {s.section} · {'; '.join(s.teachers)}"
    rows = [(name, kind, [s for s in todays if s.room == name]) for name, kind in rooms]
    extra = sorted({s.room for s in todays} - {r for r, _ in rooms})
    rows += [(name, "", [s for s in todays if s.room == name]) for name in extra]
    return _grid(rows, start, end, line2)


def page_html(title, subtitle, grid):
    """A whole printable page around a grid, for downloading."""
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'>"
            f"<title>{html.escape(title)}</title></head><body style='margin:24px;font-family:system-ui,sans-serif'>"
            f"<h2 style='margin:0'>{html.escape(title)}</h2><p style='color:#64748b;margin:4px 0 16px'>{html.escape(subtitle)}</p>"
            f"{grid}</body></html>")
