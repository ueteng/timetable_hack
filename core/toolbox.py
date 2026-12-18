"""Coordinator toolbox: questions answered from a finished timetable.

One place for the logic the app's Toolbox page and the AI assistant both use:

- `clashes`            which classes of one group overlap those of another
- `enrolment_options`  can a student of one section also take courses from other sections or
                       semesters? Every combination of sections that fits, and which of their
                       own courses to drop if nothing fits
- `find_slots`         times when sections, teachers and a suitable room are all free
- `free_rooms`         rooms free over a given time
- `week_of`            the week of a section, teacher or room

A "group" is a program, semester and section: ("BSEE", 3, "A"). A section's week includes the
combined classes it sits in ("A+B+C") and courses it takes with another semester
(SharedCourses sheet). Times are minutes after midnight; days are full names.
"""
import itertools
import os
import re
from dataclasses import dataclass, field

import pandas as pd

from core.timeparse import DAYS, time_to_minutes

TIMETABLE_FILE = "semester_timetable.xlsx"
_INTERVAL = re.compile(r"([A-Za-z]+)\s*\(\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*\)")


def hhmm(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _day(text):
    text = str(text).strip().lower()
    for d in DAYS:
        if d.lower().startswith(text[:3]):
            return d
    raise ValueError(f"unknown day {text!r}")


@dataclass
class Session:
    id: str
    program: str
    semester: int
    alias: str
    section: str                    # as written: "A" or "A+B+C"
    type: str
    teachers: list
    day: str
    start: int
    end: int
    room: str
    sections: set = field(default_factory=set)

    @property
    def when(self):
        return f"{self.day} {hhmm(self.start)}-{hhmm(self.end)}"

    def overlaps(self, other):
        return self.day == other.day and self.start < other.end and other.start < self.end

    def label(self):
        return f"{self.program} S{self.semester} {self.section} {self.alias} ({self.type})"

    def as_dict(self):
        return {"course": self.alias, "program": self.program, "semester": self.semester,
                "section": self.section, "type": self.type, "teacher": "; ".join(self.teachers),
                "day": self.day, "start": hhmm(self.start), "end": hhmm(self.end), "room": self.room}


def _overlap_kind(a, b):
    if a.start <= b.start and a.end >= b.end:
        return "covers"
    if b.start <= a.start and b.end >= a.end:
        return "inside"
    return "partly overlaps"


class Timetable:
    """A finished timetable plus the inputs needed to reason about it."""

    def __init__(self, sessions, problem=None, settings=None):
        self.sessions = sessions
        self.problem = problem
        self.settings = settings or (problem.settings if problem is not None else None)
        # Courses a section takes with another semester: (prog, sem, sec) -> [(src prog, sem, alias, src sections)]
        self.shared_in = {}
        if problem is not None:
            for sc in problem.shared_courses:
                for sec in sc.target_sections:
                    key = (sc.target_program, int(sc.target_semester), sec)
                    self.shared_in.setdefault(key, []).append(
                        (sc.source_program, int(sc.source_semester), sc.alias, list(sc.source_sections)))

    # ------------------------------------------------------------------ loading
    @classmethod
    def load(cls, path=TIMETABLE_FILE, problem=None, with_inputs=True):
        """Reads semester_timetable.xlsx; with_inputs also reads the workbook and settings
        (rooms, teacher availability, shared courses) from the current folder."""
        if not os.path.exists(path):
            raise FileNotFoundError("No timetable yet: run the scheduler first.")
        df = pd.read_excel(path)
        sessions = []
        for _, r in df.iterrows():
            m = _INTERVAL.match(str(r.get("Assigned Interval", "")))
            if not m:
                continue
            day, h1, m1, h2, m2 = m.groups()
            section = str(r["Section"]).strip()
            teachers = [t.strip() for t in str(r.get("Teacher", "") or "").split(";") if t.strip() and t.strip() != "nan"]
            sessions.append(Session(
                id=str(r.get("Event ID", "")), program=str(r["Program"]).strip(),
                semester=int(str(r["Semester"]).replace("Semester", "").strip()),
                alias=str(r["Course Alias"]).strip(), section=section, type=str(r.get("Type", "")),
                teachers=teachers, day=_day(day), start=int(h1) * 60 + int(m1), end=int(h2) * 60 + int(m2),
                room=str(r.get("Room Assignment", "") or ""),
                sections=set(section.split("+"))))
        if problem is None and with_inputs:
            from core.config_loader import load_config
            from core.readers.workbook import load_problem
            from core.settings import settings_from_config
            problem = load_problem(settings_from_config(load_config()))
        return cls(sessions, problem)

    # ------------------------------------------------------------------ lookups
    def programs(self):
        return sorted({s.program for s in self.sessions})

    def groups(self):
        """Every single section: [(program, semester, section)]."""
        out = {(s.program, s.semester, sec) for s in self.sessions for sec in s.sections}
        return sorted(out)

    def teachers(self):
        return sorted({t for s in self.sessions for t in s.teachers})

    def rooms(self):
        if self.problem is not None:
            return sorted(self.problem.rooms)
        return sorted({s.room for s in self.sessions if s.room})

    def courses_of(self, group):
        return sorted({s.alias for s in self.week_of(group=group)})

    def week_of(self, group=None, teacher=None, room=None):
        """Sessions of a section (with its combined and shared classes), a teacher or a room."""
        if group is not None:
            prog, sem, sec = group[0], int(group[1]), group[2]
            out = [s for s in self.sessions if s.program == prog and s.semester == sem and sec in s.sections]
            for sp, ss, alias, src_secs in self.shared_in.get((prog, sem, sec), []):
                out += [s for s in self.sessions if s.program == sp and s.semester == ss and s.alias == alias
                        and (not src_secs or any(x in s.sections or x == s.section for x in src_secs))
                        and s not in out]
        elif teacher is not None:
            t = teacher.strip().lower()
            out = [s for s in self.sessions if any(x.lower() == t for x in s.teachers)]
        elif room is not None:
            out = [s for s in self.sessions if s.room.lower() == room.strip().lower()]
        else:
            out = list(self.sessions)
        return sorted(out, key=lambda s: (DAYS.index(s.day), s.start))

    def offering(self, program, semester, alias):
        """Sections that teach a course: {section as written: [sessions]}. A section variant
        of the course (alias "IC-D" for "IC") counts as the same course."""
        out = {}
        a = alias.lower()
        for s in self.sessions:
            if s.program == program and s.semester == int(semester) and (s.alias.lower() == a or s.alias.lower().startswith(a + "-")):
                out.setdefault(s.section, []).append(s)
        return out

    # ------------------------------------------------------------------ 1. clashes
    def clashes(self, group, other, course=None):
        """Classes of `group` that overlap classes of `other` (a group, or a semester when its
        section is None). `course` limits `other` to one course. A class both groups attend
        together (a combined or shared class) is not a clash."""
        mine = self.week_of(group=group)
        if other[2] is None:
            targets = [g for g in self.groups() if g[0] == other[0] and g[1] == int(other[1]) and g != tuple(group)]
        else:
            targets = [(other[0], int(other[1]), other[2])]
        results = []
        for tg in targets:
            theirs = [s for s in self.week_of(group=tg) if course is None or s.alias.lower() == course.lower()]
            found = []
            for a in mine:
                for b in theirs:
                    if a.id == b.id or not a.overlaps(b):
                        continue
                    found.append({"day": a.day, "mine": a.as_dict(), "theirs": b.as_dict(),
                                  "how": _overlap_kind(a, b)})
            results.append({"group": tg, "clashes": found})
        return results

    # ------------------------------------------------------------------ 2. enrolment
    def enrolment_options(self, group, wanted, drop=(), max_drop=2):
        """Can a student of `group` also take the `wanted` courses [(program, semester, alias)]?

        Returns the choices per course, every combination of sections that fits around the
        student's own classes (minus `drop`), and, if none fits, the smallest sets of their
        own courses whose dropping makes one fit."""
        own_all = self.week_of(group=group)
        wanted = [(p, int(s), a) for p, s, a in wanted]
        choices = []
        for p, s, a in wanted:
            offered = self.offering(p, s, a)
            if not offered:
                raise ValueError(f"No section teaches {a} in {p} semester {s}.")
            choices.append([(sec, sess) for sec, sess in sorted(offered.items())])

        def fitting(dropped):
            own = [x for x in own_all if x.alias not in dropped]
            combos = []
            for pick in itertools.product(*choices):
                chosen = [x for _, sess in pick for x in sess]
                if any(x.overlaps(y) for x in chosen for y in own):
                    continue
                if any(x.overlaps(y) for i, x in enumerate(chosen) for y in chosen[i + 1:]):
                    continue
                combos.append({w[2]: sec for w, (sec, _) in zip(wanted, pick)})
            return combos

        def blockers(dropped):
            """Per wanted course and section: which own courses are in the way."""
            own = [x for x in own_all if x.alias not in dropped]
            out = {}
            for (p, s, a), opts in zip(wanted, choices):
                for sec, sess in opts:
                    hits = sorted({f"{y.alias} ({y.when})" for x in sess for y in own if x.overlaps(y)})
                    out.setdefault(a, {})[sec] = hits
            return out

        dropped = set(drop)
        result = {"group": tuple(group), "wanted": [w[2] for w in wanted], "dropped": sorted(dropped),
                  "fits": fitting(dropped), "blocked_by": blockers(dropped), "drop_to_fit": []}
        if not result["fits"]:
            own_courses = sorted({x.alias for x in own_all} - dropped - {w[2] for w in wanted})
            for k in range(1, max_drop + 1):
                for extra in itertools.combinations(own_courses, k):
                    combos = fitting(dropped | set(extra))
                    if combos:
                        result["drop_to_fit"].append({"drop": list(extra), "fits": combos[:3]})
                if result["drop_to_fit"]:
                    break
        return result

    # ------------------------------------------------------------------ 3/4. free times and rooms
    def _day_window(self):
        s = self.settings
        return (s.start_hour * 60, s.end_hour * 60) if s else (8 * 60, 18 * 60)

    def _busy(self, sessions, day, start, end):
        return any(x.day == day and x.start < end and start < x.end for x in sessions)

    @staticmethod
    def _rule_hits(rule, day, start, end):
        if rule.day != day:
            return False
        if rule.start is None:
            return True
        return time_to_minutes(rule.start) < end and start < time_to_minutes(rule.end)

    @staticmethod
    def _rule_holds(rule, day, start, end):
        if rule.day != day:
            return False
        if rule.start is None:
            return True
        return time_to_minutes(rule.start) <= start and end <= time_to_minutes(rule.end)

    def _room_open(self, room, day, start, end):
        working = self.settings.working_days if self.settings else DAYS[:5]
        if day not in working and day not in room.weekend_days:
            return False
        return not any(self._rule_hits(r, day, start, end) for r in room.unavailable)

    def _teacher_ok(self, name, day, start, end):
        t = self.problem.teachers.get(name) if self.problem is not None else None
        if t is None:
            return True
        if any(self._rule_hits(r, day, start, end) for r in t.unavailable):
            return False
        return not t.available or any(self._rule_holds(r, day, start, end) for r in t.available)

    def _suitable_rooms(self, kind=None, equipment=None, min_capacity=0):
        if self.problem is None:
            return []
        need = {e.strip().lower() for e in (equipment or []) if e.strip()}
        out = []
        for r in self.problem.rooms.values():
            if kind and r.type.lower() != kind.lower():
                continue
            if need and not need <= {e.lower() for e in r.equipment}:
                continue
            if r.capacity < (min_capacity or 0):
                continue
            out.append(r)
        return sorted(out, key=lambda r: r.name)

    def free_rooms(self, day, start, end, kind=None, equipment=None, min_capacity=0):
        """Rooms open and not booked over day start-end (times "HH:MM" or minutes)."""
        day = _day(day)
        start, end = _minutes(start), _minutes(end)
        out = []
        for r in self._suitable_rooms(kind, equipment, min_capacity):
            if self._room_open(r, day, start, end) and not self._busy(self.week_of(room=r.name), day, start, end):
                out.append({"room": r.name, "type": r.type, "capacity": r.capacity,
                            "equipment": ", ".join(sorted(r.equipment))})
        return out

    def find_slots(self, minutes, groups=(), teachers=(), kind=None, equipment=None, min_capacity=0,
                   days=None, step=30, limit=40):
        """Start times where every group and teacher is free (and allowed to teach), no break is
        hit, and at least one suitable room is open and free. Returns [{day, start, end, rooms}]."""
        lo, hi = self._day_window()
        days = [_day(d) for d in days] if days else (self.settings.working_days if self.settings else DAYS[:5])
        breaks = self.settings.breaks if self.settings else []
        busy = [x for g in groups for x in self.week_of(group=g)] + [x for t in teachers for x in self.week_of(teacher=t)]
        rooms = self._suitable_rooms(kind, equipment, min_capacity) if self.problem is not None else []
        room_weeks = {r.name: self.week_of(room=r.name) for r in rooms}
        out = []
        for day in days:
            for start in range(lo, hi - minutes + 1, step):
                end = start + minutes
                if self._busy(busy, day, start, end):
                    continue
                if any(self._rule_hits(b, day, start, end) for b in breaks):
                    continue
                if not all(self._teacher_ok(t, day, start, end) for t in teachers):
                    continue
                free = [r.name for r in rooms if self._room_open(r, day, start, end)
                        and not self._busy(room_weeks[r.name], day, start, end)]
                if self.problem is not None and not free:
                    continue
                out.append({"day": day, "start": hhmm(start), "end": hhmm(end), "rooms": free})
                if len(out) >= limit:
                    return out
        return out

    def busiest_times(self, top=5):
        """Times of the week when the fewest rooms are free (where Free rooms is most useful)."""
        lo, hi = self._day_window()
        working = self.settings.working_days if self.settings else DAYS[:5]
        counts = []
        for day in working:
            for start in range(lo, hi, 30):
                used = sum(1 for s in self.sessions if s.day == day and s.start < start + 30 and start < s.end and s.room)
                counts.append((used, day, hhmm(start)))
        counts.sort(reverse=True)
        return [{"day": d, "start": t, "rooms_in_use": n} for n, d, t in counts[:top]]


def _minutes(value):
    return value if isinstance(value, int) else time_to_minutes(str(value))


def parse_group(text):
    """'BSEE 3 A', 'BSEE S3 A' or 'BSEE-3-A' -> ("BSEE", 3, "A")."""
    parts = [p for p in re.split(r"[\s,/-]+", str(text).strip()) if p]
    if len(parts) != 3:
        raise ValueError(f"write a section as program, semester and section, e.g. 'BSEE 3 A' (got {text!r})")
    return parts[0].upper(), int(parts[1].lstrip("Ss")), parts[2].upper()
