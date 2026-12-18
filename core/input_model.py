"""One in-memory description of a timetabling problem.

The workbook reader fills a ProblemInput, so the pre-check, the solver and the verifier only ever see this
one structure. Times are "HH:MM" strings and days are canonical names
("Monday"), already validated by core.timeparse.
"""
import re
from dataclasses import dataclass, field


def teacher_names(text):
    """'Dr. Sara Khan; Ali Raza' -> ['Dr. Sara Khan', 'Ali Raza'] (one name per session, in order)."""
    return [t.strip() for t in re.split(r"[;\n]", text or "") if t.strip()]


def teacher_for_session(text, n):
    """Teacher of session n (1-based): the n-th name; the last name takes any further sessions."""
    names = teacher_names(text)
    return names[min(n, len(names)) - 1] if names else ""


def equipment_set(text):
    """'IT, general' -> {'it', 'general'} (comma, semicolon or slash separated)."""
    return {t.strip().lower() for t in re.split(r"[,;/]", text or "") if t.strip()}
from typing import Optional


@dataclass
class Issue:
    level: str          # "error" (blocks solving), "warning" or "info"
    where: str          # e.g. "Teachers!C12" or "Curriculum row 40"
    message: str

    def __str__(self):
        icon = {"error": "❌", "warning": "⚠️", "info": "ℹ️"}.get(self.level, "•")
        return f"{icon} [{self.where}] {self.message}"


class Issues(list):
    def add(self, level, where, message):
        self.append(Issue(level, where, message))

    def error(self, where, message):
        self.add("error", where, message)

    def warning(self, where, message):
        self.add("warning", where, message)

    def info(self, where, message):
        self.add("info", where, message)

    @property
    def errors(self):
        return [i for i in self if i.level == "error"]

    @property
    def warnings(self):
        return [i for i in self if i.level == "warning"]


@dataclass
class TimeRule:
    """A day, optionally narrowed to [start, end). start None = whole day."""
    day: str
    start: Optional[str] = None
    end: Optional[str] = None


@dataclass
class Room:
    name: str
    type: str                       # "Theory" or "Lab"
    capacity: int
    lab_type: str = ""              # equipment in this lab, one or several: "circuits" or "IT, general"
    weekend_days: list = field(default_factory=list)   # e.g. ["Saturday", "Sunday"]
    unavailable: list = field(default_factory=list)    # [TimeRule]

    @property
    def equipment(self):
        return equipment_set(self.lab_type)


@dataclass
class Section:
    name: str
    theory_teacher: str = ""
    lab_teacher: str = ""
    capacity: int = 50
    new_theory_teacher: str = ""
    new_lab_teacher: str = ""
    theory_rooms: list = field(default_factory=list)   # this section's allowed rooms; [] = the course's
    lab_rooms: list = field(default_factory=list)


@dataclass
class Course:
    program: str
    semester: int
    code: str
    name: str
    alias: str
    theory_credits: int
    lab_sessions: list              # lab session lengths in 30-min slots, e.g. [6] or [6, 6]
    lab_type: str = ""
    theory_rooms: list = field(default_factory=list)   # allowed rooms for every section (old constraints files);
    lab_rooms: list = field(default_factory=list)      # a section's own list (Curriculum row) wins
    sections: dict = field(default_factory=dict)       # section name -> Section
    where: str = ""
    theory_sessions: list = field(default_factory=list)  # explicit theory lengths in slots; [] = from credits

    @property
    def needs(self):
        """Equipment every lab room of this course must have (all of them)."""
        return equipment_set(self.lab_type)


@dataclass
class Teacher:
    name: str
    status: str = "regular"         # "regular" or "visiting"
    unavailable: list = field(default_factory=list)    # [TimeRule]
    available: list = field(default_factory=list)      # [TimeRule]; if given, only these times may be used
    prefer_morning: bool = False
    avoid_days: list = field(default_factory=list)

    @property
    def is_visiting(self):
        return self.status.lower() == "visiting"


@dataclass
class CohortWindow:
    """Restricts every class of matching cohorts to the listed times."""
    program: str
    semester: Optional[int]         # None = every semester
    section: str
    allowed: list                   # [TimeRule]
    where: str = ""


@dataclass
class TimeLock:
    """Pins or bounds the sessions of one course section.

    mode:
      "fixed"        session starts exactly at day/start
      "window"       session lies inside day [window_start, window_end);
                     several window rows for the same session mean "any of these"
      "back-to-back" sessions 1 and 2 on the same day, 2 starting when 1 ends,
                     optionally with day/start or a window for the pair
    session: None = applies to every session of that type.
    """
    program: str
    semester: int
    alias: str
    section: str
    type: str                       # "Theory" or "Lab"
    mode: str
    session: Optional[int] = None
    day: Optional[str] = None
    start: Optional[str] = None
    window_start: Optional[str] = None
    window_end: Optional[str] = None
    where: str = ""


@dataclass
class SharedCourse:
    source_program: str
    source_semester: int
    alias: str
    source_sections: list           # empty = all sections of that course
    target_program: str
    target_semester: int
    target_sections: list
    where: str = ""


@dataclass
class Settings:
    """Run settings. Defaults here; config.json and the workbook's
    Settings sheet override them (see core.settings)."""
    schedule_mode: str = "Brand New Run"
    start_hour: int = 8
    end_hour: int = 17
    working_days: list = field(default_factory=lambda: ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"])
    theory_splits: dict = field(default_factory=lambda: {1: [2], 2: [4], 3: [3, 3]})
    teacher_rest_slots: int = 2
    max_virtual: int = 5
    gap_threshold_slots: int = 4
    solver_max_time: float = 300.0          # CP-SAT deterministic effort units
    solver_max_minutes: float = 0.0         # real-time cap; 0 = none
    solver_workers: int = 0                 # CP-SAT search workers; 0 = one per CPU core
    planning_spare_check: bool = False      # Room Planning: also try one spare room of each kind
    rerun_baseline: str = ""                # Re-run: run folder (or .xlsx) to stay close to; "" = current file
    rerun_keep: bool = False                # Re-run: keep every session that still fits (hard)
    penalties: dict = field(default_factory=lambda: {
        "virtual_room": 10000,
        "non_working_day": 100,
        "isolated_day": 50,
        "large_gap": 20,
        "teacher_daily_limit": 100,
        "room_capacity": 10,
        "consecutive_classes": 15,
        "teacher_preference": 50,
        "stability": 5000,
        "room_under_utilization": 500,
    })
    # Institutional rules (Settings sheet of the new workbook)
    department_name: str = "DEPARTMENT TIMETABLE"
    breaks: list = field(default_factory=lambda: [TimeRule("Friday", "13:00", "14:00")])
    labs_may_span_break: bool = True
    regular_daily_cap: int = 2
    visiting_daily_cap: int = 3
    heavy_load_sessions: int = 11
    heavy_load_daily_cap: int = 3
    morning_cutoff: str = "13:00"
    oversize_factor: float = 2.0

    @property
    def slots_per_day(self):
        return (self.end_hour - self.start_hour) * 2


@dataclass
class LabKind:
    """A kind of lab for Room Planning (LabKinds sheet): a name and the equipment it has.
    Weight: how much one lab of this kind counts against the others (default 1)."""
    name: str
    equipment: set
    weight: float = 1.0
    where: str = ""


@dataclass
class ProblemInput:
    settings: Settings
    rooms: dict                     # name -> Room
    courses: list                   # [Course]
    teachers: dict                  # name -> Teacher
    cohort_windows: list            # [CohortWindow]
    time_locks: list                # [TimeLock]
    shared_courses: list            # [SharedCourse]
    issues: Issues
    source: str = ""                # description of where this came from
    lab_kinds: list = field(default_factory=list)   # [LabKind], optional (Room Planning)

    def teacher(self, name):
        return self.teachers.get(name) or Teacher(name)
