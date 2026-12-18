"""Entry point: python core/scheduler.py (the Streamlit app runs it this way).

Steps: read settings and input files -> pre-check -> build model -> solve ->
reports -> export. "Relabelling Mode" skips the solver and only renames
teachers in the existing semester_timetable.xlsx (core.relabel); "Room Planning"
finds the fewest rooms of each kind (core.planning).
"""
import os
import pathlib
import re
import sys

# Allow "python core/scheduler.py" as well as "python -m core.scheduler"
_root = pathlib.Path(__file__).resolve().parent.parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

import pandas as pd

from core.config_loader import load_config
from core.events import VIRTUAL_MARK, room_requirement_text
from core.exporters import export_timetables
from core.precheck import run_precheck
from core.readers.workbook import load_problem
from core.settings import settings_from_config
from core.timeparse import DAYS

TIMETABLE_FILE = "semester_timetable.xlsx"
OUTPUTS = ["semester_timetable.xlsx", "Master_Timeline_Schedule.xlsx", "interactive_timetable.html"]


class Tee:
    """Writes everything printed to the terminal and to log.txt."""

    def __init__(self, filename="log.txt"):
        self.terminal = sys.stdout
        self.log = open(filename, "w", encoding="utf-8")

    def write(self, message):
        # Flush at once: through a pipe (the app) Python would otherwise hold these lines
        # back while the solver engine's own log lines go straight through.
        self.terminal.write(message)
        self.terminal.flush()
        self.log.write(message)
        self.log.flush()

    def flush(self):
        self.terminal.flush()
        self.log.flush()


def _parse_interval(text):
    """'Monday (08:00 - 09:30)' -> ('Monday', '08:00') or None."""
    m = re.match(r"\s*([A-Za-z]+)\s*\(\s*(\d{1,2}:\d{2})\s*-", str(text))
    return (m.group(1), m.group(2)) if m else None


def _semester_number(text):
    return int(str(text).replace("Semester", "").strip())


def _export(problem, grid, events, solution, room_names, room_types, notes):
    s = problem.settings
    start_of = lambda eid: solution[eid]["start_val"]
    room_of = lambda eid: solution[eid]["room_val"]
    sorted_events = sorted(events, key=lambda e: start_of(e["id"]))
    used_days = {grid.slot_info[start_of(e["id"])]["day"] for e in events}
    display_days = [d for d in DAYS if d in s.working_days or d in used_days]
    cohorts = list(dict.fromkeys((e["program"], e["semester"], e["section"]) for e in events))
    order = sorted(range(len(room_names)), key=lambda i: (0 if room_types[i] == "Theory" else 1, room_names[i]))
    export_timetables(sorted_events, display_days, cohorts, order, room_names, room_types, grid.slot_info,
                      events, start_of, room_of, s.working_days, DAYS,
                      department_name=s.department_name, slots_per_day=grid.per_day, notes=notes)


def run_scheduler():
    config = load_config()
    settings = settings_from_config(config)
    problem = load_problem(settings)

    if settings.schedule_mode == "Relabelling Mode":
        from core.events import Grid
        from core.relabel import relabel
        grid = Grid(settings)
        done = relabel(problem, grid, lambda events, solution, rooms, types:
                       _export(problem, grid, events, solution, rooms, types, notes={}))
        return OUTPUTS if done else None

    grid, events, domains, report = run_precheck(problem)
    print("\n".join(report))
    with open("precheck_report.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(report) + "\n")
    if problem.issues.errors:
        print("\n⛔ Solver not started because of pre-check errors (also saved in precheck_report.txt).")
        sys.exit(2)

    if settings.schedule_mode == "Room Planning":
        run_planning(problem, grid, events, domains)
        from core.planning import PLAN_DIR
        return [os.path.join(PLAN_DIR, f) for f in ["room_plan.xlsx"] + OUTPUTS]

    from core.model import TimetableModel, find_first, hint_from, room_layout, solve
    from ortools.sat.python import cp_model

    from core.rerun import apply_freeze, baseline_path, freeze_plan, load_previous
    previous, run_info = {}, {}
    if settings.schedule_mode.startswith("Re-run"):
        base = baseline_path(settings)
        previous = load_previous(base, grid, room_layout(problem)[0], events)
        run_info["baseline"] = base
    print("\n🧩 Building model...")
    tm = TimetableModel(problem, grid, events, domains, previous=previous)
    if previous and settings.rerun_keep:
        keep, why = freeze_plan(tm, previous)
        apply_freeze(tm, keep)
        run_info["kept"] = len(keep)
        print(f"🔒 Keep what still fits: {len(keep)} of {len(events)} session(s) stay exactly where they were; "
              f"{len(events) - len(keep)} may move.")
        for eid, reason in sorted(why.items()):
            print(f"   • {eid} may move: {reason}")
    if tm.floors.get("non_working_day"):
        print(f"ℹ️ At least {tm.floors['non_working_day']} class(es) must be on non-working days (weekend cohorts "
              "have too little weekday time); that part of the penalty can never go down.")
    cap = f", real-time cap {settings.solver_max_minutes:g} min" if settings.solver_max_minutes > 0 else ", no real-time cap (use Stop & Save)"
    print(f"🚀 Starting CP-SAT solver (effort limit {settings.solver_max_time:.0f} units{cap})...")
    used = 0.0
    if not previous and settings.penalties.get("large_gap"):
        import time as _time
        t0 = _time.time()
        print("🔎 Finding a first timetable with a smaller model (the large-gap count is left out)...")
        light = TimetableModel(problem, grid, events, domains, light=True)
        limit = settings.solver_max_minutes * 60 if settings.solver_max_minutes > 0 else 600
        first = find_first(light, limit)
        used = _time.time() - t0
        if first:
            hint_from(tm, first)
            print(f"   ✅ First timetable found after {used:.0f}s; the full model starts from it.")
        else:
            print(f"   ⚠️ None found in {used:.0f}s by the smaller model; the full model searches on its own.")
    status, tracker = solve(tm, seconds_used=used)

    if not tracker.values:
        if status == cp_model.INFEASIBLE and previous and settings.rerun_keep:
            print("\n❌ The sessions that may move cannot be placed around the kept ones. Untick "
                  "'Keep what still fits' (changes are then only penalised) and run again.")
        elif status == cp_model.INFEASIBLE:
            print("\n❌ No timetable satisfies all hard rules. Check the pre-check warnings above, "
                  "and try loosening time locks, cohort rules or teacher unavailability.")
        else:
            print("\n❌ No timetable found within the time limit. Increase 'Solver Effort' in Step 1 and try again.")
        sys.exit(1)

    solution = tracker.values
    notes = _room_needed_report(problem, grid, events, solution, tm)
    if previous:
        _change_report(grid, events, solution, previous, tm.room_names)
    _export(problem, grid, events, solution, tm.room_names, tm.room_types, notes)
    print("✅ All output files saved: semester_timetable.xlsx, Master_Timeline_Schedule.xlsx, interactive_timetable.html, log.txt")
    return OUTPUTS, run_info


def run_planning(problem, grid, events, domains):
    """Room Planning mode (core.planning): fewest rooms of each kind, outputs in room_planning/."""
    from core.planning import PlanningModel, plan_kinds, planning_domains, report_and_export, solve_planning
    kinds, source, notes = plan_kinds(problem, events)
    print(f"\n🏗️ Room Planning: 1 theory room kind and {len(kinds) - 1} lab kind(s) ({source})")
    for k in kinds[1:]:
        print(f"   • {k['name']}: {', '.join(sorted(k['equipment'])) or 'any'}"
              + (f" (weight {k['weight']:g})" if k["weight"] != 1 else ""))
    for n in notes:
        print(f"   ⚠️ {n}")
    print("🧩 Building planning model...")
    tm = PlanningModel(problem, grid, events, planning_domains(problem, grid, events, domains), kinds)
    cap = f", real-time cap {problem.settings.solver_max_minutes:g} min" if problem.settings.solver_max_minutes > 0 else ""
    print(f"🚀 Solver effort {problem.settings.solver_max_time:.0f} units{cap}, shared between the stages.")
    result = solve_planning(tm)
    if not result:
        print("\n❌ No plan found: either the rules about people cannot all hold (check the pre-check), "
              "or the time limit was too short. Increase 'Solver Effort' and try again.")
        sys.exit(1)
    report_and_export(problem, tm, result, source, notes,
                      lambda sol, names, types: _export(problem, grid, events, sol, names, types, notes={}))


def _room_needed_report(problem, grid, events, solution, tm):
    notes = {}
    virtual = [e for e in events if VIRTUAL_MARK in tm.room_names[solution[e["id"]]["room_val"]]]
    print("\n" + "=" * 72)
    if not virtual:
        print("🏢 Every session has a real room.")
        print("=" * 72)
        return notes
    print(f"⚠️ ROOMS NEEDED: {len(virtual)} session(s) could not get a real room and were placed in virtual rooms.")
    print("   Each REQUIRED_NEW room stands for one extra room needed at these times:")
    for e in sorted(virtual, key=lambda e: (solution[e["id"]]["room_val"], solution[e["id"]]["start_val"])):
        eid = e["id"]
        need = room_requirement_text(e)
        if not tm.real_rooms_of[eid]:
            why = "no existing room matches"
        else:
            why = "all matching rooms are busy at every possible time"
        when = grid.describe(solution[eid]["start_val"], e["duration"])
        notes[eid] = f"ROOM NEEDED: {need} ({why})"
        print(f"   • {tm.room_names[solution[eid]['room_val']]} | {when} | {e['program']} S{e['semester']} "
              f"{e['course_alias']} sec {e['section']} {e['type']} → needs {need} ({why})")
    print("=" * 72)
    return notes


def _change_report(grid, events, solution, previous, room_names):
    print("\n" + "=" * 72)
    print("🔄 CHANGES FROM THE PREVIOUS TIMETABLE")
    changed = 0
    for e in events:
        old = previous.get(e["id"])
        if not old:
            continue
        new = solution[e["id"]]
        if old.get("start") != new["start_val"] or old.get("room") != new["room_val"]:
            changed += 1
            old_when = grid.describe(old["start"], e["duration"]) if "start" in old else "?"
            old_room = room_names[old["room"]] if "room" in old else "?"
            print(f"   • {e['id']}: {old_when} ({old_room}) → "
                  f"{grid.describe(new['start_val'], e['duration'])} ({room_names[new['room_val']]})")
    print(f"   {changed} session(s) changed." if changed else "   ✅ No session changed.")
    print("=" * 72)


def main():
    sys.stdout = Tee("log.txt")
    result = run_scheduler()
    if result:
        files, info = result if isinstance(result, tuple) else (result, {})
        from core.rerun import save_run
        mode = settings_from_config(load_config()).schedule_mode
        print(f"🗂️ Run saved in run history: {save_run(mode, files, info)}")


if __name__ == "__main__":
    main()
