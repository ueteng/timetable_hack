"""Reader for the single-workbook format (timetable_input.xlsx).

Sheets: Settings, Rooms, Curriculum, Teachers, Cohorts, TimeLocks,
SharedCourses (and an optional ReadMe, ignored). See docs/INPUT_FORMAT.md.
"""
import openpyxl

from core import timeparse as tp
from core.input_model import ProblemInput, Teacher, CohortWindow, TimeLock, Issues
from core.readers.common import (CURRICULUM_COLUMNS, add_curriculum_row, add_room, rules_from_spec,
                                 parse_int_cell, parse_type, read_cohorts, read_shared_courses)
from core.readers.table import read_table
from core.settings import apply_sheet_settings

DEFAULT_WORKBOOK = "timetable_input.xlsx"

MODES = {"fixed": "fixed", "fix": "fixed", "lock": "fixed",
         "window": "window", "within": "window",
         "backtoback": "back-to-back", "sequential": "back-to-back", "superlecture": "back-to-back"}


def read_workbook(settings, path=DEFAULT_WORKBOOK):
    issues = Issues()
    rooms, courses, teachers, cohorts, locks = {}, [], {}, [], []
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except FileNotFoundError:
        issues.error(path, f"File '{path}' not found")
        return ProblemInput(settings, rooms, courses, teachers, cohorts, locks, [], issues, source=path)

    rows = read_table(wb, "Settings", {"name!": ["Setting"], "value": ["Value"]}, issues, required=False)
    apply_sheet_settings(settings, [(r.where("value"), r.text("name"), r.get("value")) for r in rows], issues)

    for row in read_table(wb, "Rooms", {
        "name!": ["Room", "Room Name"], "type!": ["Type"], "capacity!": ["Capacity"],
        "lab_type": ["Lab Type"], "weekend": ["Weekend Days", "Weekend"], "unavailable": ["Unavailable"],
    }, issues):
        room = add_room(rooms, row, issues)
        if room is None:
            continue
        weekend = row.get("weekend")
        try:
            if not tp.is_blank(weekend) and str(weekend).strip().lower() in ("yes", "y", "both", "all"):
                room.weekend_days = ["Saturday", "Sunday"]
            else:
                room.weekend_days = tp.parse_days_list(weekend)
        except ValueError as e:
            issues.error(row.where("weekend"), f"Weekend Days: {e}")
        room.unavailable = rules_from_spec(row.get("unavailable"), row.where("unavailable"), issues,
                                           f"Unavailable times of room {room.name}")

    course_index = {}
    columns = dict(CURRICULUM_COLUMNS)
    columns["program!"] = columns.pop("program")
    for row in read_table(wb, "Curriculum", columns, issues):
        program = row.text("program")
        if not program:
            issues.error(row.where("program"), "Program is required")
            continue
        add_curriculum_row(course_index, courses, program, row, issues)

    for row in read_table(wb, "Teachers", {
        "name!": ["Teacher", "Teacher Name"], "status": ["Status"], "unavailable": ["Unavailable"],
        "available": ["Available", "Available Times"], "morning": ["Prefer Morning"], "avoid": ["Avoid Days"],
    }, issues, required=False):
        name = row.text("name")
        if name in teachers:
            issues.warning(row.where("name"), f"Teacher '{name}' is listed twice; the later row wins")
        status = (row.text("status") or "regular").lower()
        if status not in ("regular", "visiting"):
            issues.warning(row.where("status"), f"Status '{row.get('status')}' is not regular/visiting; treated as regular")
            status = "regular"
        t = Teacher(name, status)
        t.unavailable = rules_from_spec(row.get("unavailable"), row.where("unavailable"), issues, f"Unavailable times of {name}")
        t.available = rules_from_spec(row.get("available"), row.where("available"), issues, f"Available times of {name}")
        try:
            t.prefer_morning = tp.parse_bool(row.get("morning"))
            t.avoid_days = tp.parse_days_list(row.get("avoid"))
        except ValueError as e:
            issues.error(row.where(), f"{name}: {e}")
        teachers[name] = t

    cohorts += read_cohorts(wb, issues)

    for row in read_table(wb, "TimeLocks", {
        "program!": ["Program"], "semester!": ["Semester"], "alias!": ["Course Alias", "Alias"],
        "section!": ["Section"], "type!": ["Type"], "session": ["Session"], "mode": ["Mode"],
        "day": ["Day"], "start": ["Start"], "wstart": ["Window Start"], "wend": ["Window End"],
    }, issues, required=False):
        lock = _lock(row, issues)
        if lock:
            locks.append(lock)

    shared = read_shared_courses(wb, issues, required=False)
    kinds = _lab_kinds(wb, issues)
    return ProblemInput(settings, rooms, courses, teachers, cohorts, locks, shared, issues, source=path,
                        lab_kinds=kinds)


def _lab_kinds(wb, issues):
    """Optional LabKinds sheet (Room Planning): Kind, Equipment, Weight."""
    from core.input_model import LabKind, equipment_set
    kinds, seen = [], set()
    for row in read_table(wb, "LabKinds", {"name!": ["Kind", "Lab Kind"], "equipment": ["Equipment", "Lab Type"],
                                           "weight": ["Weight"]}, issues, required=False):
        name = row.text("name")
        if not name:
            continue
        if name.lower() in seen:
            issues.error(row.where("name"), f"Lab kind '{name}' is listed twice")
            continue
        seen.add(name.lower())
        weight = 1.0
        if not tp.is_blank(row.get("weight")):
            try:
                weight = float(row.get("weight"))
                if weight <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                issues.error(row.where("weight"), f"Weight of lab kind '{name}' must be a number above 0")
        kinds.append(LabKind(name, equipment_set(row.text("equipment")), weight, row.where("name")))
    return kinds


def _lock(row, issues):
    semester = parse_int_cell(row, "semester", issues, "Semester")
    etype = parse_type(row, "type", issues)
    if semester is None or etype is None:
        return None
    try:
        day = tp.parse_day(row.get("day")) if not tp.is_blank(row.get("day")) else None
        start = tp.parse_time(row.get("start")) if not tp.is_blank(row.get("start")) else None
        ws = tp.parse_time(row.get("wstart")) if not tp.is_blank(row.get("wstart")) else None
        we = tp.parse_time(row.get("wend")) if not tp.is_blank(row.get("wend")) else None
    except ValueError as e:
        issues.error(row.where(), f"TimeLocks: {e}")
        return None
    mode_text = "".join(ch for ch in row.text("mode").lower() if ch.isalnum())
    if mode_text:
        mode = MODES.get(mode_text)
        if mode is None:
            issues.error(row.where("mode"), f"Mode '{row.get('mode')}' must be Fixed, Window or Back-to-back")
            return None
    else:
        mode = "fixed" if start else "window"
    if (ws is None) != (we is None):
        issues.error(row.where("wstart"), "Give both Window Start and Window End, or neither")
        return None
    if mode == "fixed" and (day is None or start is None):
        issues.error(row.where(), "Mode Fixed needs a Day and a Start")
        return None
    if mode == "window" and day is None:
        issues.error(row.where("day"), "Mode Window needs a Day (and optionally Window Start/End)")
        return None
    if (start or ws) and day is None:
        issues.error(row.where("day"), "A Start or Window needs a Day")
        return None
    return TimeLock(program=row.text("program"), semester=semester, alias=row.text("alias"), section=row.text("section"),
                    type=etype, mode=mode, session=parse_int_cell(row, "session", issues, "Session"),
                    day=day, start=start, window_start=ws, window_end=we, where=row.where())


def load_problem(settings, workbook_path=DEFAULT_WORKBOOK):
    """Read the input workbook (the only input format)."""
    return read_workbook(settings, workbook_path)
