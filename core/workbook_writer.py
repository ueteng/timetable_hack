"""Writes the input workbook (timetable_input.xlsx format).

    python -m core.workbook_writer --blank out.xlsx   # empty template with the ReadMe and Settings

write_workbook(problem, path) writes a ProblemInput back to a workbook, e.g. after editing
it in a script.
"""
import argparse
import os
from collections import defaultdict

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from core.settings import sheet_setting_defaults
from core.timeparse import DAYS

HEADERS = {
    "Settings": ["Setting", "Value", "Description"],
    "Rooms": ["Room", "Type", "Capacity", "Lab Type", "Weekend Days", "Unavailable"],
    "Curriculum": ["Program", "Semester", "Course Code", "Course Name", "Alias", "Theory Credits",
                   "Lab Contact Hours", "Lab Type", "Theory Rooms", "Lab Rooms", "Section",
                   "Theory Teacher", "Lab Teacher", "Capacity", "New Theory Teacher", "New Lab Teacher",
                   "Theory Sessions"],
    "Teachers": ["Teacher", "Status", "Unavailable", "Available", "Prefer Morning", "Avoid Days"],
    "Cohorts": ["Program", "Semester", "Section", "Allowed Times"],
    "TimeLocks": ["Program", "Semester", "Course Alias", "Section", "Type", "Session", "Mode",
                  "Day", "Start", "Window Start", "Window End"],
    "SharedCourses": ["Source Program", "Source Semester", "Course Alias", "Source Sections",
                      "Target Program", "Target Semester", "Target Sections"],
    "LabKinds": ["Kind", "Equipment", "Weight", "Notes"],
}

README = [
    ("How to use this workbook", ""),
    ("", "Each fact is entered once. Column order does not matter and extra columns are ignored; "
         "header names do. Run the pre-check (app Step 1, or it runs automatically before solving) "
         "to see every unknown name or bad value with its cell address."),
    ("Times", "Write times as HH:MM (08:30). Days as Monday or Mon."),
    ("Time lists", "Unavailable / Allowed Times use a compact list: 'Mon-Fri 08:00-12:00; Sun' = Monday to "
                   "Friday 8-12 plus all of Sunday. Separate entries with ';' or new lines."),
    ("Settings", "Institution rules: department name, breaks (e.g. Friday prayer), teacher daily caps, "
                 "morning cut-off. Hours, working days and penalty weights are set in the app."),
    ("Rooms", "Type is Theory or Lab. Lab Type: the equipment in a lab, one or several ('IT, general'). "
              "Weekend Days: which of Sat/Sun the room may be used ('Sat, Sun', blank = neither). "
              "Unavailable: times the room is closed."),
    ("Curriculum", "One row per course section. Lab Contact Hours: '3' = one 3-hour lab, '3, 3' = two. "
                   "Lab Type: equipment the lab needs; any lab with it may be used. Theory Rooms / Lab Rooms: "
                   "allowed rooms for this row's section, overrides the type (may name a lab for theory). Leave both blank for any room of the right kind. "
                   "Theory Sessions: exact theory lengths in hours ('1.5, 1') when not the standard credit split. "
                   "Two teachers sharing a course: 'Teacher A; Teacher B' = session 1 by A, session 2 by B."),
    ("Teachers", "One row per teacher. Status regular or visiting (visiting: no rest gap, higher daily cap). "
                 "Unavailable: times they cannot teach ('Mon; Sun', 'Mon-Fri 08:00-12:00'). Available: if filled, "
                 "the only times they may teach ('Mon-Wed 12:00-14:00'). Both blank (or not listed) = any time. "
                 "Prefer Morning: yes. Avoid Days: 'Fri, Sat'."),
    ("Cohorts", "Restricts all classes of a section to the given times, e.g. weekend section D: "
                "Program BSEE, Semester * (all), Section D, Allowed Times 'Fri 14:00-17:00; Sat; Sun'."),
    ("TimeLocks", "Mode Fixed: session starts at Day/Start. Mode Window: session lies in Day between "
                  "Window Start and End (blank times = whole day); several Window rows for the same session "
                  "mean 'any of these'. Mode Back-to-back: sessions 1 and 2 on the same day, one after the "
                  "other (optionally Day/Start or a Window for the pair). Session blank = every session."),
    ("SharedCourses", "A course taken by students of other sections: its classes must not clash with the "
                      "target sections' classes. Source Sections blank = all sections of that course."),
    ("LabKinds", "Optional, used only by Room Planning mode: the kinds of lab that may be built, each with its "
                 "equipment ('IT lab' = 'IT, general'). A lab session may use any kind that has everything its "
                 "Lab Type needs. Weight: how much one lab of this kind counts (default 1; e.g. 3 for an "
                 "expensive lab). Leave the sheet empty to use the kinds of the labs in the Rooms sheet."),
]


# ------------------------------------------------------------------ helpers
def _compress(rules, settings=None):
    """[TimeRule] -> 'Mon-Fri 08:00-12:00; Sun' (days with equal times merged
    into ranges; a rule covering the whole teaching day is written as the day)."""
    by_times = defaultdict(list)
    for r in rules:
        start, end = r.start, r.end
        if settings and start is not None and start <= f"{settings.start_hour:02d}:00" and end >= f"{settings.end_hour:02d}:00":
            start = end = None
        by_times[(start, end)].append(DAYS.index(r.day))
    parts = []
    for (start, end), idxs in sorted(by_times.items(), key=lambda kv: (min(kv[1]), kv[0][0] or "")):
        idxs = sorted(set(idxs))
        runs, run = [], [idxs[0]]
        for i in idxs[1:]:
            if i == run[-1] + 1:
                run.append(i)
            else:
                runs.append(run)
                run = [i]
        runs.append(run)
        days = ", ".join(DAYS[r[0]][:3] if len(r) == 1 else f"{DAYS[r[0]][:3]}-{DAYS[r[-1]][:3]}" for r in runs)
        parts.append(days if start is None else f"{days} {start}-{end}")
    return "; ".join(parts)


def _hours(slots):
    return ", ".join(f"{s / 2:g}" for s in slots)


def _style_sheet(ws, headers, widths=None):
    ws.append(headers)
    for i, _ in enumerate(headers, 1):
        cell = ws.cell(row=1, column=i)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", start_color="1E293B")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = (widths or {}).get(headers[i - 1], max(12, len(headers[i - 1]) + 4))
    ws.freeze_panes = "A2"


def _dropdown(ws, header, options):
    """Yes/No-style list on the column with this header (found by name, so adding a
    column can never leave a dropdown on the wrong one)."""
    headers = [c.value for c in ws[1]]
    letter = get_column_letter(headers.index(header) + 1)
    dv = DataValidation(type="list", formula1='"' + ",".join(options) + '"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"{letter}2:{letter}2000")


def write_workbook(problem, path, notes=None):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "ReadMe"
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 120
    for a, b in README:
        ws.append([a, b])
        ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
        ws.cell(row=ws.max_row, column=2).alignment = Alignment(wrap_text=True, vertical="top")
    if notes:
        ws.append([])
        ws.append(["Notes", ""])
        ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
        for n in notes:
            ws.append(["", n])
            ws.cell(row=ws.max_row, column=2).alignment = Alignment(wrap_text=True)

    s = problem.settings
    ws = wb.create_sheet("Settings")
    _style_sheet(ws, HEADERS["Settings"], {"Setting": 24, "Value": 26, "Description": 100})
    values = {
        "Department Name": s.department_name,
        "Breaks": _compress(s.breaks),
        "Labs May Span Break": "Yes" if s.labs_may_span_break else "No",
        "Regular Daily Cap": s.regular_daily_cap, "Visiting Daily Cap": s.visiting_daily_cap,
        "Heavy Load Sessions": s.heavy_load_sessions, "Heavy Load Daily Cap": s.heavy_load_daily_cap,
        "Morning Cutoff": s.morning_cutoff, "Oversize Factor": s.oversize_factor,
    }
    for name, _, desc in sheet_setting_defaults():
        ws.append([name, values[name], desc])

    ws = wb.create_sheet("Rooms")
    _style_sheet(ws, HEADERS["Rooms"], {"Room": 18, "Unavailable": 40, "Weekend Days": 16})
    for r in problem.rooms.values():
        ws.append([r.name, r.type, r.capacity, r.lab_type or None,
                   ", ".join(d[:3] for d in r.weekend_days) or None, _compress(r.unavailable, s) or None])
    _dropdown(ws, "Type", ["Theory", "Lab"])

    ws = wb.create_sheet("Curriculum")
    _style_sheet(ws, HEADERS["Curriculum"], {"Course Name": 36, "Theory Rooms": 24, "Lab Rooms": 24,
                                              "Theory Teacher": 22, "Lab Teacher": 22})
    for c in problem.courses:
        for sec in c.sections.values():
            ws.append([c.program, c.semester, c.code, c.name, c.alias, c.theory_credits, _hours(c.lab_sessions) or 0,
                       c.lab_type or None, ", ".join(sec.theory_rooms or c.theory_rooms) or None,
                       ", ".join(sec.lab_rooms or c.lab_rooms) or None,
                       sec.name, sec.theory_teacher or None, sec.lab_teacher or None, sec.capacity,
                       sec.new_theory_teacher or None, sec.new_lab_teacher or None,
                       _hours(c.theory_sessions) or None])

    ws = wb.create_sheet("Teachers")
    _style_sheet(ws, HEADERS["Teachers"], {"Teacher": 26, "Unavailable": 40, "Available": 30})
    for t in sorted(problem.teachers.values(), key=lambda t: t.name.lower()):
        ws.append([t.name, t.status, _compress(t.unavailable, s) or None, _compress(t.available, s) or None, "Yes" if t.prefer_morning else None,
                   ", ".join(d[:3] for d in t.avoid_days) or None])
    _dropdown(ws, "Status", ["regular", "visiting"])
    _dropdown(ws, "Prefer Morning", ["Yes", "No"])

    ws = wb.create_sheet("Cohorts")
    _style_sheet(ws, HEADERS["Cohorts"], {"Allowed Times": 50})
    for w in problem.cohort_windows:
        ws.append([w.program, "*" if w.semester is None else w.semester, w.section, _compress(w.allowed, s)])

    ws = wb.create_sheet("TimeLocks")
    _style_sheet(ws, HEADERS["TimeLocks"])
    mode_names = {"fixed": "Fixed", "window": "Window", "back-to-back": "Back-to-back"}
    for l in problem.time_locks:
        ws.append([l.program, l.semester, l.alias, l.section, l.type, l.session, mode_names[l.mode],
                   l.day, l.start, l.window_start, l.window_end])
    _dropdown(ws, "Type", ["Theory", "Lab"])
    _dropdown(ws, "Mode", ["Fixed", "Window", "Back-to-back"])

    ws = wb.create_sheet("SharedCourses")
    _style_sheet(ws, HEADERS["SharedCourses"])
    for sc in problem.shared_courses:
        ws.append([sc.source_program, sc.source_semester, sc.alias, ", ".join(sc.source_sections) or None,
                   sc.target_program, sc.target_semester, ", ".join(sc.target_sections)])

    ws = wb.create_sheet("LabKinds")
    _style_sheet(ws, HEADERS["LabKinds"], {"Kind": 22, "Equipment": 30, "Notes": 40})
    for k in getattr(problem, "lab_kinds", []):
        ws.append([k.name, ", ".join(sorted(k.equipment)) or None, k.weight if k.weight != 1 else None, None])

    wb.save(path)


def write_blank(out_path):
    from core.input_model import ProblemInput, Issues, Settings
    write_workbook(ProblemInput(Settings(), {}, [], {}, [], [], [], Issues()), out_path)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--blank", metavar="PATH", default="timetable_input_blank.xlsx",
                    help="where to write the empty template (default: timetable_input_blank.xlsx)")
    args = ap.parse_args()
    if os.path.exists(args.blank):
        raise SystemExit(f"{args.blank} already exists; choose another path or delete it first.")
    write_blank(args.blank)
    print(f"Blank template written to {args.blank}")


if __name__ == "__main__":
    main()
