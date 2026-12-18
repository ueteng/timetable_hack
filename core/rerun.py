"""Run history and Re-run helpers.

Run history: every finished run is copied to runs/<date-time>_<mode>/ with its
outputs, log, settings and input workbook, so an earlier timetable (for example the
published one) can be found again. A run can be given a label (label.txt).

Re-run: the timetable to stay close to (the "baseline") is chosen from the run
history, or is the current semester_timetable.xlsx. Sessions are matched by Event ID;
sessions whose ID changed (a renamed course alias) are matched by their details where
that is unambiguous, and the rest are reported. Two ways to stay close:
  - "Penalise changes": every moved or re-roomed session costs the stability penalty;
  - "Keep what still fits": every session whose old time and room are still allowed
    and do not clash with another kept session is fixed there (hard); only the rest
    may move (and still pay the penalty for moving).
"""
import json
import os
import re
import shutil
import time

import pandas as pd

from core.events import cohort_key, lock_key
from core.timeparse import DAYS

RUNS_DIR = "runs"
CURRENT = "semester_timetable.xlsx"
MODE_SHORT = {"Brand New Run": "new", "Room Planning": "planning", "Relabelling Mode": "relabel"}


# ------------------------------------------------------------ run history
def save_run(mode, files, extra=None):
    """Copy the given output files plus log, config and workbook into a new run folder."""
    short = MODE_SHORT.get(mode, "rerun" if str(mode).startswith("Re-run") else "run")
    folder = os.path.join(RUNS_DIR, f"{time.strftime('%Y-%m-%d_%H%M%S')}_{short}")
    os.makedirs(folder, exist_ok=True)
    for f in list(files) + ["log.txt", "config.json", "timetable_input.xlsx", "precheck_report.txt"]:
        if os.path.exists(f):
            shutil.copy2(f, os.path.join(folder, os.path.basename(f)))
    info = {"mode": mode, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    info.update(extra or {})
    with open(os.path.join(folder, "run.json"), "w", encoding="utf-8") as fh:
        json.dump(info, fh, indent=2)
    return folder


def list_runs():
    """[{folder, mode, time, label, has_timetable, ...}] newest first."""
    out = []
    if not os.path.isdir(RUNS_DIR):
        return out
    for name in sorted(os.listdir(RUNS_DIR), reverse=True):
        folder = os.path.join(RUNS_DIR, name)
        if not os.path.isdir(folder):
            continue
        info = {"folder": folder, "mode": "?", "time": name[:17]}
        try:
            with open(os.path.join(folder, "run.json"), encoding="utf-8") as fh:
                info.update(json.load(fh))
        except (OSError, ValueError):
            pass
        info["label"] = get_label(folder)
        info["has_timetable"] = os.path.exists(os.path.join(folder, CURRENT))
        out.append(info)
    return out


def get_label(folder):
    try:
        with open(os.path.join(folder, "label.txt"), encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def set_label(folder, label):
    with open(os.path.join(folder, "label.txt"), "w", encoding="utf-8") as fh:
        fh.write(label.strip())


def describe_run(info):
    text = f"{info['time']} · {info['mode']}"
    if info.get("label"):
        text = f"⭐ {info['label']} — {text}"
    return text


# ------------------------------------------------------------ baseline
def baseline_path(settings):
    """The timetable a Re-run stays close to: the chosen run's, else the current file."""
    chosen = getattr(settings, "rerun_baseline", "") or ""
    if chosen:
        path = chosen if chosen.endswith(".xlsx") else os.path.join(chosen, CURRENT)
        if os.path.exists(path):
            return path
        print(f"⚠️ Re-run baseline {path} not found; using {CURRENT} instead.")
    return CURRENT


def _norm(text):
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def load_previous(path, grid, room_names, events):
    """{event id: {"start", "room"}} from the baseline timetable, matched to the current
    sessions. Prints what could not be matched."""
    if not os.path.exists(path):
        print(f"⚠️ Re-run mode: {path} not found, running as a new timetable.")
        return {}
    df = pd.read_excel(path)
    rows = []
    for _, row in df.iterrows():
        m = re.match(r"\s*([A-Za-z]+)\s*\(\s*(\d{1,2}:\d{2})\s*-", str(row.get("Assigned Interval", "")))
        entry = {}
        if m and m.group(1) in DAYS:
            slot = grid.index(m.group(1), m.group(2))
            if slot is not None:
                entry["start"] = slot
        room = str(row.get("Room Assignment", ""))
        if room in room_names:
            entry["room"] = room_names.index(room)
        sess = re.search(r"_sess(\d+)$", str(row.get("Event ID", "")))
        rows.append(dict(id=str(row.get("Event ID", "")), entry=entry, program=str(row.get("Program", "")),
                         semester=str(row.get("Semester", "")).replace("Semester", "").strip(),
                         alias=str(row.get("Course Alias", "")), section=str(row.get("Section", "")),
                         type=str(row.get("Type", "")), teacher=str(row.get("Teacher", "")),
                         duration=int(str(row.get("Class Duration", "0")).split()[0] or 0) // 30,
                         session=int(sess.group(1)) if sess else 1, room_name=room))

    by_id = {r["id"]: r for r in rows}
    current = {e["id"]: e for e in events}
    previous, used = {}, set()
    for eid in current:
        if eid in by_id and by_id[eid]["entry"]:
            previous[eid] = by_id[eid]["entry"]
            used.add(eid)

    # 1) same ID apart from case, spaces and punctuation
    norm_prev = {}
    for r in rows:
        if r["id"] not in used:
            norm_prev.setdefault(_norm(r["id"]), []).append(r)
    renamed = []
    for eid, e in current.items():
        if eid in previous:
            continue
        cands = norm_prev.get(_norm(eid), [])
        if len(cands) == 1 and cands[0]["entry"]:
            previous[eid] = cands[0]["entry"]
            used.add(cands[0]["id"])
            renamed.append((cands[0]["id"], eid, "same name, different spelling"))

    # 2) same program, semester, section, type, session number, teacher and length: only if unique
    left = [r for r in rows if r["id"] not in used]
    for eid, e in current.items():
        if eid in previous:
            continue
        cands = [r for r in left if r["program"] == e["program"] and r["semester"] == str(e["semester"])
                 and r["section"] == str(e["section"]) and r["type"] == e["type"] and r["session"] == e["session"]
                 and r["teacher"] == e["teacher"] and r["duration"] == e["duration"]]
        if len(cands) == 1 and cands[0]["entry"]:
            previous[eid] = cands[0]["entry"]
            used.add(cands[0]["id"])
            left.remove(cands[0])
            renamed.append((cands[0]["id"], eid, "same section, teacher and length"))

    gone = [r["id"] for r in rows if r["id"] not in used]
    new = [eid for eid in current if eid not in previous]
    print(f"💡 Re-run mode: baseline {path}; {len(previous)} of {len(current)} session(s) matched.")
    for old, cur, how in renamed:
        print(f"   ↔ {old} → {cur} (matched by {how})")
    if new:
        print(f"   ⚠️ {len(new)} session(s) have no match in the baseline and are placed freely "
              f"(new course or section, changed session count, or renamed alias): {', '.join(new[:10])}"
              f"{' …' if len(new) > 10 else ''}")
    if gone:
        print(f"   ℹ️ {len(gone)} baseline session(s) no longer exist in the inputs: {', '.join(gone[:10])}"
              f"{' …' if len(gone) > 10 else ''}")
    return previous


# ------------------------------------------------------------ freeze
def freeze_plan(tm, previous):
    """{event id: (start, room)} of sessions that can keep their baseline time and room,
    plus {event id: reason} for those that cannot."""
    p, g, s = tm.problem, tm.grid, tm.s
    by_id = {e["id"]: e for e in tm.events}
    keep, why = {}, {}
    for eid, old in previous.items():
        ev = by_id.get(eid)
        if ev is None:
            continue
        st, room = old.get("start"), old.get("room")
        if st is None or room is None:
            why[eid] = "baseline time or room unreadable"
        elif room >= tm.num_real:
            why[eid] = "was in a virtual room"
        elif st not in tm.domains[eid][0]:
            why[eid] = "its old time is no longer allowed (teacher, cohort, lock or break rules)"
        elif room not in tm.real_rooms_of[eid]:
            why[eid] = f"{tm.room_names[room]} is no longer allowed for it"
        else:
            r = p.rooms[tm.room_names[room]]
            blocked = set()
            for rule in r.unavailable:
                blocked |= g.rule_slots(rule, touching=True)
            day = DAYS[g.day_of(st)]
            if any(t in blocked for t in range(st, st + ev["duration"])):
                why[eid] = f"{r.name} is closed then"
            elif day in ("Saturday", "Sunday") and day not in r.weekend_days:
                why[eid] = f"{r.name} is not open on {day}"
            else:
                keep[eid] = (st, room)

    # Kept sessions must not clash with each other under the current rules
    rest = s.teacher_rest_slots
    pairs = set()
    from core.model import back_to_back_pairs
    b2b = {(a["id"], b["id"]) for _, a, b in back_to_back_pairs(p, tm.events)}
    b2b |= {(y, x) for x, y in b2b}
    for a, b in b2b:
        if a in keep and b in keep and (a, b) in b2b:
            first, second = (a, b) if keep[a][0] < keep[b][0] else (b, a)
            if keep[second][0] != keep[first][0] + by_id[first]["duration"]:
                pairs.add((a, b, "back-to-back lock not met"))
    kept = sorted(keep, key=lambda e: keep[e][0])
    for i, a in enumerate(kept):
        ea, sa = by_id[a], keep[a][0]
        ea_end = sa + ea["duration"]
        for b in kept[i + 1:]:
            eb, sb = by_id[b], keep[b][0]
            if g.day_of(sb) != g.day_of(sa):
                break                       # sorted by start: every later session is on a later day
            overlap = sb < ea_end
            if overlap and keep[a][1] == keep[b][1]:
                pairs.add((a, b, "same room at the same time"))
            if overlap and cohort_key(ea) == cohort_key(eb):
                pairs.add((a, b, "same section at the same time"))
            if ea["teacher"] and ea["teacher"] == eb["teacher"] and (a, b) not in b2b:
                if overlap or (rest > 0 and not p.teacher(ea["teacher"]).is_visiting and sb - ea_end < rest):
                    pairs.add((a, b, f"{ea['teacher']} clash or rest gap"))
            if lock_key(ea) == lock_key(eb) and (a, b) not in b2b:
                pairs.add((a, b, "two sessions of the course on one day"))
    for sc in p.shared_courses:
        src_secs = {x.lower() for x in sc.source_sections}
        tgt_secs = {x.lower() for x in sc.target_sections}
        src = [e for e in kept if by_id[e]["program"] == sc.source_program and by_id[e]["semester"] == sc.source_semester
               and by_id[e]["course_alias"] == sc.alias and (not src_secs or str(by_id[e]["section"]).lower() in src_secs)]
        tgt = [e for e in kept if by_id[e]["program"] == sc.target_program and by_id[e]["semester"] == sc.target_semester
               and str(by_id[e]["section"]).lower() in tgt_secs]
        for a in src:
            for b in tgt:
                if a != b and cohort_key(by_id[a]) != cohort_key(by_id[b]):
                    sa, sb = keep[a][0], keep[b][0]
                    if sa < sb + by_id[b]["duration"] and sb < sa + by_id[a]["duration"]:
                        pairs.add((a, b, "shared course clash"))
    for a, b, reason in pairs:
        for x, y in ((a, b), (b, a)):
            if x in keep:
                del keep[x]
                why[x] = f"{reason} with {y} under the current inputs"
    return keep, why


def apply_freeze(tm, keep):
    for eid, (st, room) in keep.items():
        tm.m.Add(tm.start[eid] == st)
        tm.m.Add(tm.room_lit[eid][room] == 1)
