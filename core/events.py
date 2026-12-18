"""Turns a ProblemInput into schedulable events and works out, for each
event, which start slots and rooms are possible before the solver runs.

Doing the time filtering here (instead of inside the CP-SAT model) keeps the
model small and lets the pre-check say exactly *why* an event has nowhere to go.
"""
from core.input_model import teacher_for_session
from core.timeparse import DAYS, time_to_minutes

VIRTUAL_MARK = "⚠️"


class Grid:
    """30-minute slots for all 7 days. Slot index = day_index * per_day + n."""

    def __init__(self, settings):
        self.settings = settings
        self.start_hour = settings.start_hour
        self.per_day = settings.slots_per_day
        self.slot_info = []
        for day in DAYS:
            for n in range(self.per_day):
                start = settings.start_hour * 60 + n * 30
                self.slot_info.append({"day": day, "start": _hhmm(start), "end": _hhmm(start + 30)})
        self.num = len(self.slot_info)

    def index(self, day, hhmm):
        """Slot starting at day/hhmm, or None if it is off the grid or not on a :00/:30 boundary."""
        minutes = time_to_minutes(hhmm) - self.start_hour * 60
        if minutes < 0 or minutes % 30 or minutes // 30 >= self.per_day:
            return None
        return DAYS.index(day) * self.per_day + minutes // 30

    def rule_slots(self, rule, touching=False):
        """Set of slots covered by a TimeRule (whole day when start is None).

        touching=False: only slots fully inside the rule (for allowed windows).
        touching=True: every slot the rule overlaps (for unavailability/breaks),
        so an odd time like 16:45 still blocks the 16:30 slot."""
        d = DAYS.index(rule.day)
        lo, hi = 0, self.per_day
        if rule.start is not None:
            a = time_to_minutes(rule.start) - self.start_hour * 60
            b = time_to_minutes(rule.end) - self.start_hour * 60
            lo, hi = ((a // 30, (b + 29) // 30) if touching else ((a + 29) // 30, b // 30))
        lo, hi = max(lo, 0), min(hi, self.per_day)
        return {d * self.per_day + n for n in range(lo, hi)}

    def teacher_blocked(self, teacher):
        """Slots a teacher cannot teach in: their Unavailable times, plus everything
        outside their Available times when they have any."""
        blocked = set()
        for r in teacher.unavailable:
            blocked |= self.rule_slots(r, touching=True)
        if teacher.available:
            allowed = set()
            for r in teacher.available:
                allowed |= self.rule_slots(r)
            blocked |= set(range(self.num)) - allowed
        return blocked

    def day_of(self, slot):
        return slot // self.per_day

    def describe(self, start, duration):
        s = self.slot_info[start]
        return f"{s['day']} {s['start']}-{self.slot_info[start + duration - 1]['end']}"


def _hhmm(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def build_events(problem):
    """One event per teaching session. Event IDs keep the old format
    (BSEE_S1_Calculus_SecA_theory_sess1) so re-run mode and old timetables still match."""
    s = problem.settings
    events = []
    for c in problem.courses:
        if c.theory_sessions:
            theory_split = c.theory_sessions       # explicit lengths override the credit rule
        elif c.theory_credits > 0:
            theory_split = s.theory_splits.get(c.theory_credits)
            if theory_split is None:
                theory_split = s.theory_splits[3] if c.theory_credits > 3 else s.theory_splits[1]
        else:
            theory_split = []
        for sec in c.sections.values():
            for etype, split, teacher in (("Theory", theory_split, sec.theory_teacher),
                                          ("Lab", c.lab_sessions, sec.lab_teacher)):
                if not teacher or not split:
                    continue
                for n, duration in enumerate(split, 1):
                    suffix = f"_sess{n}" if len(split) > 1 else ""
                    events.append({
                        "id": f"{c.program}_S{c.semester}_{c.alias}_Sec{sec.name}_{etype.lower()}{suffix}",
                        "program": c.program, "semester": c.semester, "course_alias": c.alias,
                        "course_name": c.name, "section": sec.name, "type": etype,
                        "teacher": teacher_for_session(teacher, n),
                        "duration": duration, "capacity": sec.capacity, "session": n,
                        "n_sessions": len(split), "course": c,
                        "rooms": (sec.theory_rooms if etype == "Theory" else sec.lab_rooms)
                                 or (c.theory_rooms if etype == "Theory" else c.lab_rooms),
                    })
    return events


def cohort_key(ev):
    return (ev["program"], ev["semester"], ev["section"])


def lock_key(ev):
    return (ev["program"], ev["semester"], ev["course_alias"], ev["section"], ev["type"])


def matching_cohort_windows(problem, ev):
    return [w for w in problem.cohort_windows
            if w.program == ev["program"] and w.section == ev["section"]
            and (w.semester is None or w.semester == ev["semester"])]


def locks_for(problem, ev):
    key = lock_key(ev)
    return [l for l in problem.time_locks
            if (l.program, l.semester, l.alias, l.section, l.type) == key
            and l.mode != "back-to-back" and (l.session is None or l.session == ev["session"])]


def back_to_back_locks(problem):
    return [l for l in problem.time_locks if l.mode == "back-to-back"]


def start_domain(problem, grid, ev, extra_len=0):
    """Possible start slots for an event, plus a trace of how each filter
    narrowed them: [(filter name, remaining count)]. extra_len extends the
    block (used for the first half of a back-to-back pair)."""
    s = problem.settings
    dur = ev["duration"] + extra_len
    trace = []

    def fits(t, allowed):
        return all((t + k) in allowed for k in range(dur))

    starts = [t for t in range(grid.num) if (t % grid.per_day) + dur <= grid.per_day]
    trace.append(("fits in the day", len(starts)))

    for brk in s.breaks:
        blocked = grid.rule_slots(brk, touching=True)
        if not blocked:
            continue
        brk_end = max(blocked) + 1
        kept = []
        for t in starts:
            covered = set(range(t, t + dur))
            if t in blocked:
                continue
            if covered & blocked:
                if not (ev["type"] == "Lab" and s.labs_may_span_break and t + dur <= brk_end):
                    continue
            kept.append(t)
        starts = kept
    if s.breaks:
        trace.append(("breaks", len(starts)))

    windows = matching_cohort_windows(problem, ev)
    if windows:
        allowed = set()
        for w in windows:
            for r in w.allowed:
                allowed |= grid.rule_slots(r)
        starts = [t for t in starts if fits(t, allowed)]
        trace.append(("cohort allowed times", len(starts)))

    teacher = problem.teachers.get(ev["teacher"])
    if teacher and (teacher.unavailable or teacher.available):
        blocked = grid.teacher_blocked(teacher)
        starts = [t for t in starts if not any((t + k) in blocked for k in range(dur))]
        trace.append((f"teacher {ev['teacher']} unavailable", len(starts)))

    locks = locks_for(problem, ev)
    fixed = [l for l in locks if l.mode == "fixed"]
    windows = [l for l in locks if l.mode == "window"]
    for l in fixed:
        slot = grid.index(l.day, l.start)
        starts = [t for t in starts if t == slot]
        trace.append((f"fixed at {l.day} {l.start}", len(starts)))
    if windows:
        allowed = set()
        for l in windows:
            allowed |= grid.rule_slots(_window_rule(l))
        starts = [t for t in starts if fits(t, allowed)]
        trace.append(("time-lock windows", len(starts)))
    return starts, trace


def _window_rule(lock):
    from core.input_model import TimeRule
    return TimeRule(lock.day, lock.window_start, lock.window_end)


def allowed_rooms(problem, ev, room_names, room_types, num_real):
    """Indices into room_names this event may use. Real rooms first; the
    virtual rooms of the event's type are always allowed as a last resort."""
    course = ev["course"]
    explicit = ev.get("rooms") or []
    needs = course.needs if ev["type"] == "Lab" else set()
    real = []
    for i in range(num_real):
        room = problem.rooms[room_names[i]]
        if room.capacity < ev["capacity"]:
            continue
        if explicit:
            ok = room.name in explicit
        elif needs:
            ok = room.type == "Lab" and needs <= room.equipment
        else:
            ok = room.type == ev["type"]
        if ok:
            real.append(i)
    virtual = [i for i in range(num_real, len(room_names)) if room_types[i] == ev["type"]]
    return real, virtual


def room_requirement_text(ev):
    """Plain description of what kind of room an event needs, for reports."""
    course = ev["course"]
    explicit = ev.get("rooms") or []
    if explicit:
        return f"one of {', '.join(explicit)}"
    if ev["type"] == "Lab" and course.lab_type:
        return f"a lab with '{course.lab_type}' equipment for {ev['capacity']} students"
    return f"a {ev['type'].lower()} room for {ev['capacity']} students"
