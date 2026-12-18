"""Row parsing used by the workbook reader."""
from core import timeparse as tp
from core.input_model import Course, Section, TimeRule, CohortWindow, Room, SharedCourse
from core.readers.table import read_table

CURRICULUM_COLUMNS = {
    "program": ["Program"],
    "semester!": ["Semester"],
    "code": ["Course Code", "Code"],
    "name": ["Course Name", "Name"],
    "credits!": ["Theory Credits", "Credits"],
    "lab_hours": ["Lab Contact Hours", "Lab Hours", "Lab Credits"],
    "theory_sessions": ["Theory Sessions", "Theory Session Hours"],
    "alias!": ["Alias", "Course Alias"],
    "lab_type": ["Lab Type", "Lab Equipment", "Equipment"],
    "theory_rooms": ["Theory Rooms", "Allowed Theory Rooms"],
    "lab_rooms": ["Lab Rooms", "Allowed Lab Rooms"],
    "section!": ["Section"],
    "theory_teacher": ["Theory Teacher"],
    "lab_teacher": ["Lab Teacher"],
    "capacity": ["Capacity", "Section Size", "Students"],
    "new_theory_teacher": ["New Theory Teacher Label", "New Theory Teacher"],
    "new_lab_teacher": ["New Lab Teacher Label", "New Lab Teacher"],
}


def parse_lab_hours(value):
    """3 -> [6] slots; "3, 3" -> [6, 6]; 0 / blank -> []."""
    sessions = []
    if tp.is_blank(value):
        return sessions
    for part in str(value).replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        hours = float(part)  # ValueError propagates to the caller
        slots = int(round(hours * 2))
        if abs(hours * 2 - slots) > 1e-6:
            raise ValueError(f"lab length {part}h is not a multiple of 30 minutes")
        if slots > 0:
            sessions.append(slots)
    return sessions


def add_curriculum_row(course_index, courses, program, row, issues):
    """Adds one section row to its course, creating the course if needed.

    course_index maps (program, semester, alias) -> Course.
    """
    try:
        semester = int(float(row.text("semester")))
    except ValueError:
        issues.error(row.where("semester"), f"Semester '{row.get('semester')}' is not a number")
        return
    alias = row.text("alias")
    section_name = row.text("section")
    if not alias or not section_name:
        issues.error(row.where(), "Alias and Section are required")
        return
    try:
        credits = int(float(row.text("credits") or 0))
    except ValueError:
        issues.error(row.where("credits"), f"Theory Credits '{row.get('credits')}' is not a number")
        return
    try:
        lab_sessions = parse_lab_hours(row.get("lab_hours"))
    except ValueError as e:
        issues.error(row.where("lab_hours"), f"Lab Contact Hours: {e}")
        return

    try:
        theory_sessions = parse_lab_hours(row.get("theory_sessions"))
    except ValueError as e:
        issues.error(row.where("theory_sessions"), f"Theory Sessions: {e}")
        return

    key = (program, semester, alias)
    course = course_index.get(key)
    lab_type = row.text("lab_type")
    theory_rooms = tp.split_list(row.get("theory_rooms"))
    lab_rooms = tp.split_list(row.get("lab_rooms"))
    if course is None:
        course = Course(program=program, semester=semester, code=row.text("code"), name=row.text("name") or alias,
                        alias=alias, theory_credits=credits, lab_sessions=lab_sessions, lab_type=lab_type,
                        where=row.where(),
                        theory_sessions=theory_sessions)
        course_index[key] = course
        courses.append(course)
    else:
        # Course-level values are repeated on every section row; they must agree.
        for label, new, old in (("Theory Credits", credits, course.theory_credits),
                                ("Lab Contact Hours", lab_sessions, course.lab_sessions),
                                ("Theory Sessions", theory_sessions, course.theory_sessions),
                                ("Lab Type", lab_type, course.lab_type)):
            if new != old and not (label == "Lab Type" and not new):
                issues.warning(row.where(), f"{program} {alias}: {label} differs from {course.where} "
                                            f"({new} vs {old}); the first row's value is used")
        if not course.lab_type and lab_type:
            course.lab_type = lab_type

    if section_name in course.sections:
        issues.warning(row.where("section"), f"{program} S{semester} {alias} section {section_name} is listed twice; the later row wins")

    capacity = 50
    if not tp.is_blank(row.get("capacity")):
        try:
            capacity = int(float(row.text("capacity")))
        except ValueError:
            issues.error(row.where("capacity"), f"Capacity '{row.get('capacity')}' is not a number")
    course.sections[section_name] = Section(
        name=section_name,
        theory_teacher=row.text("theory_teacher"),
        lab_teacher=row.text("lab_teacher"),
        capacity=capacity,
        new_theory_teacher=row.text("new_theory_teacher"),
        new_lab_teacher=row.text("new_lab_teacher"),
        theory_rooms=theory_rooms,
        lab_rooms=lab_rooms,
    )


def rules_from_spec(value, where, issues, label):
    try:
        return [TimeRule(r["day"], r["start"], r["end"]) for r in tp.parse_time_spec(value)]
    except ValueError as e:
        issues.error(where, f"{label}: {e}")
        return []


def parse_int_cell(row, key, issues, label, default=None):
    if tp.is_blank(row.get(key)):
        return default
    try:
        return int(float(row.text(key)))
    except ValueError:
        issues.error(row.where(key), f"{label} '{row.get(key)}' is not a number")
        return default


def parse_type(row, key, issues):
    text = row.text(key).lower()
    if text in ("theory", "lecture", "t"):
        return "Theory"
    if text in ("lab", "laboratory", "l", "practical"):
        return "Lab"
    issues.error(row.where(key), f"Type '{row.get(key)}' must be Theory or Lab")
    return None


def read_cohorts(wb, issues):
    """Optional 'Cohorts' sheet: Program, Semester (blank/* = all), Section, Allowed Times."""
    cohorts = []
    for row in read_table(wb, "Cohorts", {
        "program!": ["Program"], "semester": ["Semester"], "section!": ["Section"],
        "allowed!": ["Allowed Times", "Allowed"],
    }, issues, required=False):
        sem_text = row.text("semester")
        semester = None if sem_text in ("", "*", "all", "All", "ALL") else parse_int_cell(row, "semester", issues, "Semester")
        allowed = rules_from_spec(row.get("allowed"), row.where("allowed"), issues, "Allowed Times")
        if not allowed:
            issues.error(row.where("allowed"), "Allowed Times is empty")
            continue
        cohorts.append(CohortWindow(row.text("program"), semester, row.text("section"), allowed, where=row.where()))
    return cohorts


def add_room(rooms, row, issues):
    name = row.text("name")
    rtype = parse_type(row, "type", issues)
    try:
        capacity = int(float(row.text("capacity")))
    except ValueError:
        issues.error(row.where("capacity"), f"Capacity '{row.get('capacity')}' of room {name} is not a number")
        return None
    if not rtype:
        return None
    if name in rooms:
        issues.warning(row.where("name"), f"Room '{name}' is listed twice; the later row wins")
    rooms[name] = Room(name, rtype, capacity, lab_type=row.text("lab_type") if rtype == "Lab" else "")
    return rooms[name]


def read_shared_courses(wb, issues, required):
    shared = []
    for row in read_table(wb, "SharedCourses", {
        "sprog!": ["Source Program"], "ssem!": ["Source Semester"], "alias!": ["Course Alias", "Alias"],
        "ssecs": ["Source Sections"], "tprog!": ["Target Program"], "tsem!": ["Target Semester"],
        "tsecs!": ["Target Sections"],
    }, issues, required=required):
        ssem = parse_int_cell(row, "ssem", issues, "Source Semester")
        tsem = parse_int_cell(row, "tsem", issues, "Target Semester")
        if ssem is None or tsem is None:
            continue
        shared.append(SharedCourse(row.text("sprog"), ssem, row.text("alias"), tp.split_list(row.get("ssecs")),
                                   row.text("tprog"), tsem, tp.split_list(row.get("tsecs")), where=row.where()))
    return shared
