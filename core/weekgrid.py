"""A week as an HTML grid: days across, half-hours down, one coloured block per class.

Used by the app's Timetables page; self-contained (inline CSS only), so the same HTML
also works in a downloaded file.
"""
import hashlib
import html

from core.timeparse import DAYS

PALETTE = ["#dbeafe", "#dcfce7", "#fef3c7", "#fce7f3", "#e0e7ff", "#ccfbf1", "#ffedd5",
           "#ede9fe", "#fee2e2", "#ecfccb", "#cffafe", "#f5f5f4"]
BORDER = ["#3b82f6", "#22c55e", "#f59e0b", "#ec4899", "#6366f1", "#14b8a6", "#f97316",
          "#8b5cf6", "#ef4444", "#84cc16", "#06b6d4", "#78716c"]

CSS = """
<style>
.wg{border-collapse:collapse;width:100%;table-layout:fixed;font-family:system-ui,-apple-system,Segoe UI,sans-serif;font-size:12px}
.wg th{background:#1e293b;color:#fff;padding:6px;font-weight:600;border:1px solid #334155}
.wg td{border:1px solid #e2e8f0;padding:0;height:20px;vertical-align:top;background:#fff}
.wg td.t{width:56px;color:#64748b;text-align:right;padding:2px 6px;background:#f8fafc;font-variant-numeric:tabular-nums}
.wg td.hr{border-top:1px solid #cbd5e1}
.wg .c{margin:1px;padding:3px 5px;border-radius:5px;border-left:4px solid;height:calc(100% - 2px);box-sizing:border-box;overflow:hidden;color:#0f172a;line-height:1.25}
.wg .c b{display:block;font-size:12px}
.wg .c span{display:block;color:#334155;font-size:11px}
.wg .x{outline:2px solid #dc2626}
</style>
"""


def _colour(key):
    i = int(hashlib.md5(key.encode()).hexdigest(), 16) % len(PALETTE)
    return PALETTE[i], BORDER[i]


def _hhmm(m):
    return f"{m // 60:02d}:{m % 60:02d}"


def week_html(sessions, show="section", start=8 * 60, end=18 * 60, days=None, colour_by="course"):
    """sessions: toolbox Session objects. show picks the second line of each block:
    'section' (for teacher/room weeks) or 'teacher' (for section weeks)."""
    used_days = {s.day for s in sessions}
    base = days or DAYS[:5]
    days = [d for d in DAYS if d in base or d in used_days]
    if sessions:
        start = min(start, min(s.start for s in sessions) // 30 * 30)
        end = max(end, max(s.end for s in sessions))
    rows = list(range(start, end, 30))

    # place blocks; sessions that overlap in one column are shown side by side as a clash
    by_day = {d: sorted([s for s in sessions if s.day == d], key=lambda s: s.start) for d in days}
    head = "".join(f"<th>{d}</th>" for d in days)
    out = [CSS, f'<table class="wg"><tr><th style="width:56px"></th>{head}</tr>']
    covered = {d: 0 for d in days}           # minute until which the day's cell is already spanned
    for r in rows:
        cls = ' class="t hr"' if r % 60 == 0 else ' class="t"'
        cells = [f"<td{cls}>{_hhmm(r) if r % 60 == 0 else ''}</td>"]
        for d in days:
            if covered[d] > r:
                continue
            starting = [s for s in by_day[d] if s.start == r or (s.start < r < s.end and covered[d] <= r)]
            if not starting:
                cells.append(f'<td{" class=hr" if r % 60 == 0 else ""}></td>')
                continue
            group_end = max(s.end for s in starting)
            # include anything else overlapping this block so clashes share one cell
            for s in by_day[d]:
                if s not in starting and s.start < group_end and s.end > r:
                    starting.append(s)
                    group_end = max(group_end, s.end)
            span = max(1, -(-(group_end - r) // 30))
            covered[d] = r + span * 30
            clash = len(starting) > 1 and any(a.start < b.end and b.start < a.end
                                              for i, a in enumerate(starting) for b in starting[i + 1:])
            blocks = []
            for s in starting:
                bg, bd = _colour(s.alias if colour_by == "course" else s.section)
                second = "; ".join(s.teachers) if show == "teacher" else f"{s.program} S{s.semester} {s.section}"
                kind = "Lab" if s.type.lower().startswith("lab") else "Theory"
                tip = html.escape(f"{s.alias} ({kind}) {s.day} {_hhmm(s.start)}-{_hhmm(s.end)} | {second} | {s.room}")
                blocks.append(
                    f'<div class="c{" x" if clash else ""}" title="{tip}" style="background:{bg};border-left-color:{bd};'
                    f'flex:1">'
                    f"<b>{html.escape(s.alias)}{' · Lab' if kind == 'Lab' else ''}</b>"
                    f"<span>{html.escape(second)}</span><span>{html.escape(s.room)} · {_hhmm(s.start)}-{_hhmm(s.end)}</span></div>")
            inner = "".join(blocks) if len(blocks) == 1 else f'<div style="display:flex;gap:2px;height:100%">{"".join(blocks)}</div>'
            cells.append(f'<td rowspan="{span}" style="height:{span * 20}px">{inner}</td>')
        out.append("<tr>" + "".join(cells) + "</tr>")
    out.append("</table>")
    return "".join(out)


def page_html(title, subtitle, grid):
    """A whole printable page around a grid, for downloading."""
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'>"
            f"<title>{html.escape(title)}</title></head><body style='margin:24px;font-family:system-ui,sans-serif'>"
            f"<h2 style='margin:0'>{html.escape(title)}</h2><p style='color:#64748b;margin:4px 0 16px'>{html.escape(subtitle)}</p>"
            f"{grid}</body></html>")
