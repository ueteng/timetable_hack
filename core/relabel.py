"""Relabelling Mode: put new teacher names into the existing timetable without solving.

The New Theory Teacher / New Lab Teacher columns of the Curriculum sheet name the new
teacher(s) of a course section ("A; B" = session 1 by A, session 2 by B, as usual).
Times and rooms stay exactly as they are. Afterwards the timetable is audited, and
every problem the new names cause (a clash with another class of theirs, a time they
are unavailable, too short a rest gap, too many classes a day) is reported.

When the change is final, copy_new_teachers() moves the new names into the Theory
Teacher / Lab Teacher columns and clears the New columns, so the next solve uses them.
"""
import os
import re
import shutil
import time
from collections import defaultdict

import openpyxl
import pandas as pd

from core.input_model import teacher_for_session
from core.timeparse import DAYS

TIMETABLE_FILE = "semester_timetable.xlsx"


def pending_updates(problem):
    """{(program, semester, alias, section, type): new teacher text} from the New columns."""
    updates = {}
    for c in problem.courses:
        for sec in c.sections.values():
            if sec.new_theory_teacher:
                updates[(c.program, c.semester, c.alias, sec.name, "Theory")] = sec.new_theory_teacher
            if sec.new_lab_teacher:
                updates[(c.program, c.semester, c.alias, sec.name, "Lab")] = sec.new_lab_teacher
    return updates


def _semester_number(text):
    return int(str(text).replace("Semester", "").strip())


def _parse_interval(text):
    m = re.match(r"\s*([A-Za-z]+)\s*\(\s*(\d{1,2}:\d{2})\s*-", str(text))
    return (m.group(1), m.group(2)) if m else None


def relabel(problem, grid, export):
    """export(events, solution, room_names, room_types) writes the output files."""
    print("🔄 Relabelling Mode: updating teacher names in the existing timetable without solving...")
    if not os.path.exists(TIMETABLE_FILE):
        print(f"❌ {TIMETABLE_FILE} not found. Run the scheduler once first.")
        return False
    updates = pending_updates(problem)
    if not updates:
        print("ℹ️ No New Theory Teacher / New Lab Teacher entries in the Curriculum sheet; nothing to change.")
        return False

    df = pd.read_excel(TIMETABLE_FILE)
    events, solution, rooms = [], {}, []
    changes, matched = [], set()
    for idx, row in df.iterrows():
        key = (str(row["Program"]), _semester_number(row["Semester"]), str(row["Course Alias"]),
               str(row["Section"]), str(row["Type"]))
        if key in updates:
            matched.add(key)
            m = re.search(r"_sess(\d+)$", str(row["Event ID"]))
            new = teacher_for_session(updates[key], int(m.group(1)) if m else 1)
            old = "" if pd.isna(row["Teacher"]) else str(row["Teacher"])
            if new != old:
                df.at[idx, "Teacher"] = new
                changes.append((str(row["Event ID"]), old, new, str(row["Assigned Interval"])))
        room = str(row["Room Assignment"])
        if room not in rooms:
            rooms.append(room)
        parsed = _parse_interval(row["Assigned Interval"]) or ("Monday", f"{grid.start_hour:02d}:00")
        eid = str(row["Event ID"])
        events.append({"id": eid, "program": key[0], "semester": key[1], "course_alias": key[2],
                       "course_name": key[2], "section": key[3], "type": key[4], "teacher": str(df.at[idx, "Teacher"]),
                       "duration": int(str(row["Class Duration"]).split()[0]) // 30})
        solution[eid] = {"start_val": grid.index(*parsed) or 0, "room_val": rooms.index(room)}

    print(f"✅ {len(changes)} session(s) relabelled:")
    for eid, old, new, when in changes:
        print(f"   • {eid} ({when}): {old or '(none)'} → {new}")
    for key in sorted(set(updates) - matched):
        print(f"   ⚠️ Not applied: {key[0]} S{key[1]} {key[2]} sec {key[3]} {key[4]} has no sessions in "
              f"{TIMETABLE_FILE} (course or section renamed since the timetable was made?).")

    # Room types from the Rooms sheet; virtual rooms carry their type in the name
    room_types = []
    for r in rooms:
        room = problem.rooms.get(r)
        room_types.append(room.type if room else ("Lab" if "lab" in r.lower() else "Theory"))
    export(events, solution, rooms, room_types)
    check_new_teachers(problem, changes)
    print("🎉 Relabelling complete.")
    return True


def check_new_teachers(problem, changes):
    """Audit the relabelled timetable; report what the new names cause."""
    from core.verifier import run_constraint_audit
    s = problem.settings
    new_names = {new for _, _, new, _ in changes if new}
    changed_ids = {eid for eid, *_ in changes}
    print("\n" + "=" * 72)
    print("🔍 CHECKING THE NEW TEACHERS")
    for name in sorted(new_names):
        if name not in problem.teachers:
            print(f"   ℹ️ {name} is not in the Teachers sheet: treated as a regular teacher available at any time. "
                  "Add a row if they have times they cannot teach.")
    r = run_constraint_audit(TIMETABLE_FILE)
    caused, other = [], []
    for v in r["hard_violations"]:
        ids = set(re.findall(r"'([^']+)'", v))
        (caused if ids & changed_ids else other).append(v)
    if caused:
        print(f"   ❌ {len(caused)} problem(s) with the new teachers. The timetable is saved, but fix these "
              "(another teacher, or a Brand New Run / Re-run) before publishing:")
        for v in caused:
            print(f"      - {v}")
    else:
        print("   ✅ No clashes, unavailable times or rest-gap problems for the new teachers.")

    # Daily load against the caps (soft rule)
    df = pd.read_excel(TIMETABLE_FILE)
    per_day = defaultdict(lambda: defaultdict(int))
    for _, row in df.iterrows():
        t = str(row["Teacher"])
        if t in new_names:
            per_day[t][str(row["Assigned Interval"]).split(" ")[0]] += 1
    for name, days in sorted(per_day.items()):
        total = sum(days.values())
        teacher = problem.teacher(name)
        cap = (s.visiting_daily_cap if teacher.is_visiting
               else s.heavy_load_daily_cap if total >= s.heavy_load_sessions else s.regular_daily_cap)
        busy = [f"{d} ({n})" for d, n in sorted(days.items(), key=lambda kv: DAYS.index(kv[0]) if kv[0] in DAYS else 9)
                if n > cap]
        if busy:
            print(f"   ⚠️ {name} has more than {cap} classes a day on {', '.join(busy)} (soft rule).")
    if other:
        print(f"   ℹ️ {len(other)} other audit problem(s) not caused by relabelling (see the Step 3 audit).")
    print("   When the change is final, copy the new names into the Theory/Lab Teacher columns "
          "(app Step 3, or: python -m core.relabel --copy) so the next solve uses them.")
    print("=" * 72)
    return caused


def copy_new_teachers(path, backup=True):
    """Move New Theory/Lab Teacher into Theory/Lab Teacher in the Curriculum sheet and clear
    the New columns, editing the workbook in place (formatting kept). A dated copy of the
    workbook is saved first. Returns [(cell, old, new)]."""
    wb = openpyxl.load_workbook(path)
    if "Curriculum" not in wb.sheetnames:
        raise ValueError(f"{path} has no Curriculum sheet")
    ws = wb["Curriculum"]
    head = {str(c.value).strip().lower(): c.column for c in ws[1] if c.value}
    pairs = []
    for cur, new in (("theory teacher", ("new theory teacher", "new theory teacher label")),
                     ("lab teacher", ("new lab teacher", "new lab teacher label"))):
        new_col = next((head[n] for n in new if n in head), None)
        if cur in head and new_col:
            pairs.append((head[cur], new_col))
    done = []
    for row in range(2, ws.max_row + 1):
        for cur_col, new_col in pairs:
            new = ws.cell(row, new_col).value
            if new is None or not str(new).strip():
                continue
            cell = ws.cell(row, cur_col)
            done.append((cell.coordinate, cell.value, str(new).strip()))
            cell.value = str(new).strip()
            ws.cell(row, new_col).value = None
    if done:
        if backup:
            stem, ext = os.path.splitext(path)
            shutil.copy2(path, f"{stem}_before_relabel_{time.strftime('%Y%m%d-%H%M%S')}{ext}")
        wb.save(path)
    return done


def main():
    import argparse
    ap = argparse.ArgumentParser(description="Relabelling helpers")
    ap.add_argument("--copy", action="store_true",
                    help="move New Theory/Lab Teacher into Theory/Lab Teacher in the workbook")
    ap.add_argument("--workbook", default="timetable_input.xlsx")
    args = ap.parse_args()
    if args.copy:
        done = copy_new_teachers(args.workbook)
        for cell, old, new in done:
            print(f"Curriculum!{cell}: {old or '(none)'} → {new}")
        print(f"{len(done)} cell(s) updated in {args.workbook}" if done else "No New teacher entries found.")
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
