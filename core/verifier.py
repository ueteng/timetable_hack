"""Post-generation audit of semester_timetable.xlsx against the same inputs
the scheduler used. Independent of the solver: it re-reads the timetable and
checks every hard rule, then counts the soft ones.
"""
import itertools
import os
import re

import pandas as pd

from core.config_loader import load_config
from core.events import Grid, VIRTUAL_MARK, build_events, allowed_rooms, matching_cohort_windows, locks_for
from core.input_model import TimeRule
from core.readers.workbook import load_problem
from core.settings import settings_from_config
from core.timeparse import DAYS


def run_constraint_audit(timetable_path="semester_timetable.xlsx"):
    results = {"passed_hard": True, "hard_violations": [], "soft_metrics": {}, "audit_logs": []}
    log = results["audit_logs"].append

    def violation(msg):
        results["passed_hard"] = False
        results["hard_violations"].append(msg)

    if not os.path.exists(timetable_path):
        return {"passed_hard": False, "hard_violations": ["Timetable output file not found."], "soft_metrics": {}, "audit_logs": []}
    df = pd.read_excel(timetable_path)
    if df.empty:
        return {"passed_hard": False, "hard_violations": ["Timetable output file is empty."], "soft_metrics": {}, "audit_logs": []}

    config = load_config()
    settings = settings_from_config(config)
    problem = load_problem(settings)
    grid = Grid(settings)
    expected = {e["id"]: e for e in build_events(problem)}
    if problem.issues.errors:
        log(f"⚠️ Inputs have {len(problem.issues.errors)} error(s); checks that depend on them may be incomplete:")
        for issue in problem.issues.errors[:10]:
            log(f"   {issue}")
        if not problem.courses:
            violation(f"Could not read the input files ({problem.issues.errors[0].message}), so the timetable "
                      "cannot be checked against them. Check the input format chosen in Step 1.")

    # ---------------- Parse the timetable ----------------
    events = []
    for _, row in df.iterrows():
        eid = str(row["Event ID"])
        interval = str(row["Assigned Interval"])
        m = re.match(r"\s*([A-Za-z]+)\s*\(\s*(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})", interval)
        start = grid.index(m.group(1), m.group(2)) if m and m.group(1) in DAYS else None
        if start is None:
            violation(f"Unreadable or off-grid time '{interval}' for '{eid}'.")
            continue
        ev = dict(expected.get(eid) or {})
        ev.update({"id": eid, "program": str(row["Program"]), "course_alias": str(row["Course Alias"]),
                   "section": str(row["Section"]), "type": str(row["Type"]), "teacher": str(row["Teacher"]),
                   "duration": int(str(row["Class Duration"]).split()[0]) // 30, "room": str(row["Room Assignment"]),
                   "start": start, "end": start + int(str(row["Class Duration"]).split()[0]) // 30,
                   "day": m.group(1), "start_str": m.group(2), "end_str": m.group(3), "known": eid in expected})
        ev.setdefault("semester", int(str(row["Semester"]).replace("Semester", "").strip()))
        events.append(ev)
    log(f"📥 Parsed {len(events)} scheduled sessions from {timetable_path}.")

    missing = sorted(set(expected) - {e["id"] for e in events})
    unknown = [e["id"] for e in events if not e["known"]]
    if missing:
        violation(f"{len(missing)} session(s) required by the curriculum are missing from the timetable: {', '.join(missing[:10])}")
    if unknown:
        log(f"⚠️ {len(unknown)} session(s) in the timetable are not in the current curriculum (inputs changed?): {', '.join(unknown[:10])}")
    other_len = [e for e in events if e["known"] and e["duration"] != expected[e["id"]]["duration"]]
    if other_len:
        log(f"ℹ️ {len(other_len)} session(s) have a different length than the curriculum says "
            f"(checks use the length in the timetable): "
            + ", ".join(f"{e['id']} {e['duration'] * 30} vs {expected[e['id']]['duration'] * 30} min" for e in other_len[:5]))

    def overlap(a, b):
        return a["start"] < b["end"] and b["start"] < a["end"]

    # ---------------- Clashes ----------------
    for label, key in (("Room", lambda e: e["room"]), ("Teacher", lambda e: e["teacher"]),
                       ("Section", lambda e: (e["program"], e["semester"], e["section"]))):
        groups = {}
        for e in events:
            if label == "Teacher" and e["teacher"] in ("", "nan"):
                continue
            groups.setdefault(key(e), []).append(e)
        count = 0
        for k, evs in groups.items():
            for a, b in itertools.combinations(evs, 2):
                if overlap(a, b):
                    count += 1
                    violation(f"{label} clash for {k}: '{a['id']}' and '{b['id']}' overlap on {a['day']}.")
        log(f"   {'✅' if not count else '❌'} {label} double-booking: {count} clash(es) across {len(groups)} {label.lower()}s.")

    # ---------------- Per-session rules ----------------
    counts = {k: 0 for k in ("room", "time", "teacher", "window", "lock", "weekend", "roomunav")}
    room_names = list(problem.rooms)
    room_types = [problem.rooms[n].type for n in room_names]
    for e in events:
        if not e["known"]:
            continue
        span = set(range(e["start"], e["end"]))
        room = problem.rooms.get(e["room"])
        if VIRTUAL_MARK not in e["room"]:
            if room is None:
                counts["room"] += 1
                violation(f"'{e['id']}' is in unknown room '{e['room']}'.")
            else:
                real, _ = allowed_rooms(problem, e, room_names, room_types, len(room_names))
                if room_names.index(e["room"]) not in real:
                    counts["room"] += 1
                    violation(f"'{e['id']}' is in {e['room']}, which is not allowed for it (type, lab type, room list or capacity).")
                blocked = set()
                for r in room.unavailable:
                    blocked |= grid.rule_slots(r, touching=True)
                if span & blocked:
                    counts["roomunav"] += 1
                    violation(f"'{e['id']}' uses {e['room']} while it is unavailable ({e['day']} {e['start_str']}).")
                if e["day"] in ("Saturday", "Sunday") and e["day"] not in room.weekend_days:
                    counts["weekend"] += 1
                    violation(f"'{e['id']}' uses {e['room']} on {e['day']}, but that room is not open on {e['day']}.")
        for brk in settings.breaks:
            blocked = grid.rule_slots(brk, touching=True)
            if e["start"] in blocked or (span & blocked and not (e["type"] == "Lab" and settings.labs_may_span_break
                                                                 and e["end"] <= max(blocked) + 1)):
                counts["time"] += 1
                violation(f"'{e['id']}' ({e['day']} {e['start_str']}-{e['end_str']}) runs into the break {brk.day} {brk.start}-{brk.end}.")
        t = problem.teachers.get(e["teacher"])
        if t:
            blocked = grid.teacher_blocked(t)
            if span & blocked:
                counts["teacher"] += 1
                violation(f"'{e['id']}': {e['teacher']} is unavailable on {e['day']} {e['start_str']}-{e['end_str']}.")
        windows = matching_cohort_windows(problem, e)
        if windows:
            allowed = set()
            for w in windows:
                for r in w.allowed:
                    allowed |= grid.rule_slots(r)
            if not span <= allowed:
                counts["window"] += 1
                violation(f"'{e['id']}' at {e['day']} {e['start_str']} is outside its section's allowed times.")
        locks = locks_for(problem, e)
        for l in locks:
            if l.mode == "fixed" and grid.index(l.day, l.start) != e["start"]:
                counts["lock"] += 1
                violation(f"'{e['id']}' should start {l.day} {l.start} but starts {e['day']} {e['start_str']} ({l.where}).")
        wlocks = [l for l in locks if l.mode == "window"]
        if wlocks:
            allowed = set()
            for l in wlocks:
                allowed |= grid.rule_slots(TimeRule(l.day, l.window_start, l.window_end))
            if not span <= allowed:
                counts["lock"] += 1
                violation(f"'{e['id']}' at {e['day']} {e['start_str']} is outside its time-lock window(s).")
    log(f"   {'✅' if not counts['room'] else '❌'} Room type / lab type / capacity / room lists: {counts['room']} violation(s).")
    log(f"   {'✅' if not counts['roomunav'] else '❌'} Room unavailability: {counts['roomunav']} violation(s).")
    log(f"   {'✅' if not counts['weekend'] else '❌'} Weekend rooms: {counts['weekend']} violation(s).")
    log(f"   {'✅' if not counts['time'] else '❌'} Breaks: {counts['time']} violation(s).")
    log(f"   {'✅' if not counts['teacher'] else '❌'} Teacher unavailability: {counts['teacher']} violation(s).")
    log(f"   {'✅' if not counts['window'] else '❌'} Section allowed times (cohort rules): {counts['window']} violation(s).")
    log(f"   {'✅' if not counts['lock'] else '❌'} Time locks: {counts['lock']} violation(s).")

    by_id = {e["id"]: e for e in events}
    b2b_bad = 0
    for l in problem.time_locks:
        if l.mode != "back-to-back":
            continue
        pair = sorted([e for e in events if (e["program"], e["semester"], e["course_alias"], e["section"], e["type"])
                       == (l.program, l.semester, l.alias, l.section, l.type)], key=lambda e: e.get("session", 0))
        if len(pair) >= 2 and not (pair[0]["day"] == pair[1]["day"] and pair[1]["start"] == pair[0]["end"]):
            b2b_bad += 1
            violation(f"'{pair[0]['id']}' and '{pair[1]['id']}' should be back-to-back ({l.where}).")
    log(f"   {'✅' if not b2b_bad else '❌'} Back-to-back locks: {b2b_bad} violation(s).")

    # Same course section: sessions on different days (unless back-to-back)
    same_day_bad = 0
    groups = {}
    for e in events:
        groups.setdefault((e["program"], e["semester"], e["course_alias"], e["section"], e["type"]), []).append(e)
    b2b_keys = {(l.program, l.semester, l.alias, l.section, l.type) for l in problem.time_locks if l.mode == "back-to-back"}
    for k, evs in groups.items():
        if k in b2b_keys:
            continue
        for a, b in itertools.combinations(evs, 2):
            if a["day"] == b["day"]:
                same_day_bad += 1
                violation(f"'{a['id']}' and '{b['id']}' are sessions of the same course on the same day.")
    log(f"   {'✅' if not same_day_bad else '❌'} Sessions of a course on different days: {same_day_bad} violation(s).")

    # Teacher rest gap
    rest_bad = 0
    rest = settings.teacher_rest_slots
    by_teacher = {}
    for e in events:
        by_teacher.setdefault(e["teacher"], []).append(e)
    for name, evs in by_teacher.items():
        if problem.teacher(name).is_visiting or rest <= 0:
            continue
        for a, b in itertools.combinations(evs, 2):
            if a["day"] != b["day"] or overlap(a, b):
                continue
            first, second = (a, b) if a["start"] < b["start"] else (b, a)
            key = (first["program"], first["semester"], first["course_alias"], first["section"], first["type"])
            if key in b2b_keys and second["course_alias"] == first["course_alias"] and second["section"] == first["section"]:
                continue
            if second["start"] - first["end"] < rest:
                rest_bad += 1
                violation(f"{name} has less than {rest * 30} min between '{first['id']}' and '{second['id']}' on {a['day']}.")
    log(f"   {'✅' if not rest_bad else '❌'} Teacher rest gap ({rest * 30} min, regular teachers): {rest_bad} violation(s).")

    # Shared courses
    shared_bad = 0
    for sc in problem.shared_courses:
        src_secs = {x.lower() for x in sc.source_sections}
        tgt_secs = {x.lower() for x in sc.target_sections}
        src = [e for e in events if e["program"] == sc.source_program and e["semester"] == sc.source_semester
               and e["course_alias"] == sc.alias and (not src_secs or e["section"].lower() in src_secs)]
        tgt = [e for e in events if e["program"] == sc.target_program and e["semester"] == sc.target_semester
               and e["section"].lower() in tgt_secs]
        for a in src:
            for b in tgt:
                if a["id"] != b["id"] and overlap(a, b):
                    shared_bad += 1
                    violation(f"Shared course '{a['id']}' clashes with '{b['id']}'.")
    log(f"   {'✅' if not shared_bad else '❌'} Shared courses: {shared_bad} clash(es).")

    # ---------------- Soft metrics ----------------
    cohorts = {}
    for e in events:
        cohorts.setdefault((e["program"], e["semester"], e["section"]), []).append(e)
    isolated = gaps = 0
    friday_issues = []
    for ck, evs in cohorts.items():
        by_day = {}
        for e in evs:
            by_day.setdefault(e["day"], []).append(e)
        for d, d_evs in by_day.items():
            if len(d_evs) == 1:
                isolated += 1
            d_evs.sort(key=lambda e: e["start"])
            for a, b in zip(d_evs, d_evs[1:]):
                if b["start"] - a["end"] > settings.gap_threshold_slots:
                    gaps += 1
        # Friday 11:00-14:00 lab preceded by a class at 10:30-11:00
        pre = grid.index("Friday", "10:30")
        for e in by_day.get("Friday", []):
            if e["type"] == "Lab" and "11:00" <= e["start_str"] < "14:00" and pre is not None:
                for o in by_day["Friday"]:
                    if o["id"] != e["id"] and o["start"] <= pre < o["end"]:
                        friday_issues.append({"cohort": f"{ck[0]} Sem {ck[1]} Sec {ck[2]}",
                                              "lab_session": f"{e['course_alias']} ({e['start_str']} - {e['end_str']})",
                                              "previous_session": f"{o['course_alias']} ({o['start_str']} - {o['end_str']})"})
    if friday_issues:
        log(f"⚠️ {len(friday_issues)} section(s) have a Friday 11:00-14:00 lab right after a 10:30-11:00 class.")
    virtual = sorted({e["room"] for e in events if VIRTUAL_MARK in e["room"]})
    results["soft_metrics"] = {
        "total_events_checked": len(events),
        "non_working_day_sessions": sum(1 for e in events if e["day"] not in settings.working_days),
        "virtual_rooms_count": len(virtual),
        "virtual_rooms_list": virtual,
        "virtual_room_sessions": [e["id"] for e in events if VIRTUAL_MARK in e["room"]],
        "isolated_day_instances": isolated,
        "large_gap_instances": gaps,
        "friday_lab_preceding_issues": friday_issues,
    }
    log("🎯 Audit complete.")
    return results


if __name__ == "__main__":
    r = run_constraint_audit()
    print("\n".join(r["audit_logs"]))
    print("PASSED" if r["passed_hard"] else "FAILED")
    for v in r["hard_violations"][:50]:
        print("  -", v)
    print(r["soft_metrics"])
