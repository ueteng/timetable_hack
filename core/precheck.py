"""Pre-check: finds input problems before the solver runs.

Everything is reported as an Issue (error / warning / info). Errors mean the
solver cannot succeed (e.g. a session with no possible start time), so the
scheduler stops and shows the report instead of running for minutes and
answering "infeasible".
"""
from collections import defaultdict

from core.input_model import teacher_names
from core.events import Grid, build_events, cohort_key, lock_key, matching_cohort_windows, room_requirement_text
from core.model import compute_domains
from core.timeparse import DAYS


def run_precheck(problem):
    """Returns (grid, events, domains, report_lines). Adds issues to problem.issues."""
    s, issues = problem.settings, problem.issues
    grid = Grid(s)
    events = build_events(problem)  # checked even after reader errors, so one pass shows everything
    domains = compute_domains(problem, grid, events) if events else {}
    lines = []
    add = lines.append

    add("=" * 72)
    add("PRE-CHECK REPORT")
    add("=" * 72)
    add(f"Input: {problem.source}")
    add(f"Hours {s.start_hour:02d}:00-{s.end_hour:02d}:00 ({grid.per_day} slots/day), working days: {', '.join(s.working_days)}")
    add(f"{len(problem.rooms)} rooms, {len(problem.courses)} courses, "
        f"{sum(len(c.sections) for c in problem.courses)} course sections, {len(events)} sessions to schedule, "
        f"{len(problem.teachers)} teachers listed, {len(problem.cohort_windows)} cohort rules, "
        f"{len(problem.time_locks)} time locks, {len(problem.shared_courses)} shared courses")

    if events:
        _reference_checks(problem, events)
        _domain_checks(problem, grid, events, domains)
        _room_checks(problem, grid, events, domains, lines)
        _load_checks(problem, grid, events, domains, lines)
        _planning_estimate(problem, grid, events, domains, lines)

    for level, title in (("error", "ERRORS (must be fixed before solving)"),
                         ("warning", "WARNINGS (solver will run, but check these)"),
                         ("info", "NOTES")):
        items = [i for i in issues if i.level == level]
        if items:
            add("")
            add(f"--- {title}: {len(items)} ---")
            lines.extend(f"  {i}" for i in items)
    add("")
    if issues.errors:
        add(f"❌ Pre-check found {len(issues.errors)} error(s). Fix them and run again.")
    else:
        add(f"✅ Pre-check passed ({len(issues.warnings)} warning(s)).")
    add("=" * 72)
    return grid, events, domains, lines


def _reference_checks(problem, events):
    issues = problem.issues
    by_key = defaultdict(list)
    for ev in events:
        by_key[lock_key(ev)].append(ev)
    teaching = {ev["teacher"] for ev in events}

    # Courses
    for c in problem.courses:
        if c.theory_credits not in problem.settings.theory_splits and c.theory_credits != 0 and not c.theory_sessions:
            issues.warning(c.where, f"{c.program} {c.alias}: {c.theory_credits} theory credits has no session split "
                                    "(1, 2 and 3 are defined); using the nearest one")
        if c.theory_credits == 0 and not c.theory_sessions and any(sec.theory_teacher for sec in c.sections.values()):
            issues.info(c.where, f"{c.program} {c.alias}: 0 theory credits, so its theory teacher is not scheduled")
        for sec in c.sections.values():
            for etype, text in (("Theory", sec.theory_teacher), ("Lab", sec.lab_teacher)):
                names = teacher_names(text)
                n = len(by_key.get((c.program, c.semester, c.alias, sec.name, etype), []))
                if len(names) > 1 and n and len(names) > n:
                    issues.warning(c.where, f"{c.program} {c.alias} section {sec.name}: {len(names)} {etype.lower()} teachers "
                                            f"but only {n} {etype.lower()} session(s); {', '.join(names[n:])} not used")
        if c.lab_sessions and not any(sec.lab_teacher for sec in c.sections.values()):
            issues.info(c.where, f"{c.program} {c.alias}: has lab hours but no lab teacher, so no lab is scheduled")
        lists = [("", "Theory Rooms", c.theory_rooms), ("", "Lab Rooms", c.lab_rooms)]
        for sec in c.sections.values():
            lists += [(f" section {sec.name}", "Theory Rooms", sec.theory_rooms),
                      (f" section {sec.name}", "Lab Rooms", sec.lab_rooms)]
        for who, label, names in lists:
            unknown = [r for r in names if r not in problem.rooms]
            if unknown:
                issues.warning(c.where, f"{c.program} {c.alias}{who}: {label} lists unknown room(s) {', '.join(unknown)}")
        if c.lab_type and c.lab_sessions and not any(c.needs <= r.equipment for r in problem.rooms.values() if r.type == "Lab"):
            issues.warning(c.where, f"{c.program} {c.alias}: no lab has the equipment '{c.lab_type}'")

    lab_types_used = set().union(*[c.needs for c in problem.courses]) if problem.courses else set()
    for r in problem.rooms.values():
        unused = sorted(r.equipment - lab_types_used)
        if unused:
            issues.info(r.name, f"Room {r.name} has equipment {', '.join(unused)} that no course asks for")

    # Teachers
    listed = set(problem.teachers)
    for name in sorted(listed):
        if len(teacher_names(name)) > 1:
            issues.warning("Teachers", f"'{name}' looks like several teachers in one row; give each teacher "
                                       "their own row (';' belongs only in the Curriculum teacher columns)")
    idle = sorted(listed - teaching)
    if idle:
        issues.info("Teachers", f"{len(idle)} listed teacher(s) teach nothing this run: {', '.join(idle)}")
    if listed:
        unlisted = sorted(teaching - listed)
        if unlisted:
            issues.info("Teachers", f"{len(unlisted)} teacher(s) are not on the teacher list and count as regular "
                                    f"with no unavailability: {', '.join(unlisted)}")

    # Time locks
    for lock in problem.time_locks:
        key = (lock.program, lock.semester, lock.alias, lock.section, lock.type)
        evs = by_key.get(key, [])
        if not evs:
            issues.warning(lock.where, f"Time lock for {' / '.join(map(str, key))} matches no session; ignored "
                                       "(check program, semester, alias, section and type spelling)")
        elif lock.mode == "back-to-back" and len(evs) < 2:
            issues.warning(lock.where, f"Back-to-back lock for {lock.alias} sec {lock.section} {lock.type}, "
                                       f"but it has only {len(evs)} session; ignored")
        elif lock.mode == "back-to-back" and len(evs) > 2:
            issues.info(lock.where, f"Back-to-back lock for {lock.alias} sec {lock.section}: only sessions 1 and 2 are joined")
        elif lock.session is not None and lock.session > len(evs):
            issues.warning(lock.where, f"Time lock asks for session {lock.session} of {lock.alias} sec {lock.section} "
                                       f"{lock.type}, which has {len(evs)} session(s); ignored")

    # Cohort rules
    for w in problem.cohort_windows:
        if not any(ev["program"] == w.program and ev["section"] == w.section and
                   (w.semester is None or ev["semester"] == w.semester) for ev in events):
            sem = "all semesters" if w.semester is None else f"semester {w.semester}"
            issues.warning(w.where, f"Cohort rule {w.program} {sem} section {w.section} matches no session")

    # Shared courses
    for sc in problem.shared_courses:
        if not any(ev["program"] == sc.source_program and ev["semester"] == sc.source_semester
                   and ev["course_alias"] == sc.alias for ev in events):
            issues.warning(sc.where, f"Shared course {sc.source_program} S{sc.source_semester} {sc.alias} matches no session")
        tgt = {x.lower() for x in sc.target_sections}
        found = {str(ev["section"]).lower() for ev in events
                 if ev["program"] == sc.target_program and ev["semester"] == sc.target_semester}
        missing = sorted(tgt - found)
        if missing:
            issues.warning(sc.where, f"Shared course target {sc.target_program} S{sc.target_semester} has no section(s) {', '.join(missing)}")


def _domain_checks(problem, grid, events, domains):
    for ev in events:
        starts, trace = domains[ev["id"]]
        if starts:
            continue
        steps = " → ".join(f"{name}: {n}" for name, n in trace)
        culprit = next((name for name, n in trace if n == 0), "?")
        problem.issues.error(ev["id"], f"No possible start time for this {ev['duration'] * 30}-minute session "
                                       f"(emptied by '{culprit}'). Possible starts after each rule: {steps}")


def _room_checks(problem, grid, events, domains, lines):
    from core.events import allowed_rooms
    names = list(problem.rooms)
    types = [problem.rooms[n].type for n in names]
    no_room = defaultdict(list)
    for ev in events:
        real, _ = allowed_rooms(problem, ev, names, types, len(names))
        if not real:
            no_room[room_requirement_text(ev)].append(ev["id"])
    for need, ids in no_room.items():
        problem.issues.warning("Rooms", f"{len(ids)} session(s) need {need} but no such room exists; they will go to "
                                        f"a virtual 'REQUIRED_NEW' room: {', '.join(ids[:6])}{' …' if len(ids) > 6 else ''}")


def _covered(grid, ev, starts):
    return {t + k for t in starts for k in range(ev["duration"])}


def _load_checks(problem, grid, events, domains, lines):
    """Workload versus the time actually available to each teacher, section
    and room group. Covers what the old weekend-section check did, for every
    cohort."""
    add = lines.append
    issues = problem.issues

    def check(group_label, groups, describe):
        add("")
        add(f"--- {group_label} ---")
        for name, evs in sorted(groups.items(), key=lambda kv: str(kv[0])):
            need = sum(e["duration"] for e in evs)
            avail = set()
            for e in evs:
                avail |= _covered(grid, e, domains[e["id"]][0])
            ok = need <= len(avail)
            add(f"  {'✅' if ok else '❌'} {describe(name)}: {len(evs)} sessions, {need} slots needed / {len(avail)} slots possible")
            if not ok:
                issues.error(describe(name), f"needs {need} half-hour slots but only {len(avail)} are possible "
                                             "with its allowed times, unavailability and locks")

    teachers = defaultdict(list)
    cohorts = defaultdict(list)
    for ev in events:
        teachers[ev["teacher"]].append(ev)
        cohorts[cohort_key(ev)].append(ev)
    check("Teacher workload vs possible time", teachers, lambda n: f"Teacher {n}")
    restricted = {k: v for k, v in cohorts.items()
                  if any(len(domains[e['id']][0]) < grid.num // 3 for e in v)}
    check("Restricted sections (cohort rules / locks) workload vs possible time", restricted,
          lambda k: f"{k[0]} S{k[1]} Sec {k[2]}")

    # Room groups: sessions that may only use a specific set of real rooms
    from core.events import allowed_rooms
    names = list(problem.rooms)
    types = [problem.rooms[n].type for n in names]
    groups = defaultdict(list)
    for ev in events:
        real, _ = allowed_rooms(problem, ev, names, types, len(names))
        if real:
            groups[tuple(sorted(names[i] for i in real))].append(ev)
    add("")
    add("--- Room groups: demand vs open slots (Mon-Fri + the room's weekend days, minus breaks/unavailability) ---")
    for rooms_t, evs in sorted(groups.items(), key=lambda kv: (problem.rooms[kv[0][0]].type, kv[0])):
        supply = 0
        for rn in rooms_t:
            room = problem.rooms[rn]
            open_days = DAYS[:5] + [d for d in room.weekend_days if d not in DAYS[:5]]
            blocked = set()
            for r in room.unavailable + problem.settings.breaks:
                blocked |= grid.rule_slots(r, touching=True)
            supply += sum(1 for d in open_days for n in range(grid.per_day)
                          if DAYS.index(d) * grid.per_day + n not in blocked)
        need = sum(e["duration"] for e in evs)
        label = ", ".join(rooms_t) if len(rooms_t) <= 4 else f"{len(rooms_t)} {problem.rooms[rooms_t[0]].type.lower()} rooms"
        flag = "✅" if need <= supply else "⚠️"
        add(f"  {flag} [{label}]: {len(evs)} sessions, {need}/{supply} slots")
        if need > supply:
            issues.warning(label, f"Room group needs {need} slots but has {supply}; some sessions will need a virtual room")


def _planning_estimate(problem, grid, events, domains, lines):
    """Room planning estimate: the fewest rooms of each kind the curriculum could fit in,
    from hours alone (no clashes considered, so the real need can only be higher).

    A session may use the working days and, for cohort sections, their allowed times
    (e.g. the weekend), minus breaks, teacher unavailability and locks. For a group of
    sessions, rooms >= hours needed / hours the group could use. Groups tried: all
    sessions of the kind, those limited to the working days, and those of restricted
    cohorts; the largest result is the estimate. Labs are counted per equipment item
    (labs that have it), so the figures hold whichever labs are later combined.
    Saved in problem.planning_estimate for the app.
    """
    working = set()
    for d in problem.settings.working_days:
        working |= {DAYS.index(d) * grid.per_day + n for n in range(grid.per_day)}
    breaks = set()
    for b in problem.settings.breaks:
        breaks |= grid.rule_slots(b, touching=True)
    per_room = len(working - breaks)

    usable, restricted = {}, set()
    for ev in events:
        allowed = set(working)
        windows = matching_cohort_windows(problem, ev)
        if windows:
            restricted.add(ev["id"])
            allowed = set()
            for w in windows:
                for r in w.allowed:
                    allowed |= grid.rule_slots(r)
        covered = _covered(grid, ev, domains[ev["id"]][0])
        usable[ev["id"]] = (covered & allowed) or covered   # e.g. a lock outside the working days

    def estimate(evs):
        """(rooms, total slots needed, slots usable by the deciding group)"""
        best = (0, 0)
        groups = [evs, [e for e in evs if e["id"] not in restricted], [e for e in evs if e["id"] in restricted]]
        for g in groups:
            if not g:
                continue
            need = sum(e["duration"] for e in g)
            slots = set().union(*(usable[e["id"]] for e in g))
            if slots:
                n = -(-need // len(slots))      # ceiling
                best = max(best, (n, len(slots)))
        return best[0], sum(e["duration"] for e in evs), best[1]

    rows = []
    theory = [e for e in events if e["type"] == "Theory"]
    labs = [e for e in events if e["type"] == "Lab"]
    have_theory = sum(1 for r in problem.rooms.values() if r.type == "Theory")
    have_labs = [r for r in problem.rooms.values() if r.type == "Lab"]
    if theory:
        rows.append(("theory", "Theory rooms", len(theory)) + estimate(theory) + (have_theory,))
    if labs:
        rows.append(("labs", "Labs (all kinds)", len(labs)) + estimate(labs) + (len(have_labs),))
    for item in sorted(set().union(*(e["course"].needs for e in labs)) if labs else []):
        evs = [e for e in labs if item in e["course"].needs]
        rows.append((item, f"Labs with '{item}'", len(evs)) + estimate(evs)
                    + (sum(1 for r in have_labs if item in r.equipment),))

    problem.planning_estimate = [dict(item=i, kind=k, sessions=n, rooms=r, hours=h / 2, hours_possible=p / 2, have=hv)
                                 for i, k, n, r, h, p, hv in rows]
    rows = [r[1:] for r in rows]
    add = lines.append
    add("")
    add("--- Room planning estimate: fewest rooms that could hold the hours (before clashes) ---")
    add(f"  One room offers {per_room / 2:g} hours a week on the working days ({', '.join(d[:3] for d in problem.settings.working_days)}, minus breaks).")
    add(f"  {'Kind':<26}{'Sessions':>9}{'Hours':>8}{'At least':>10}{'Have now':>10}")
    for kind, n, rooms, need, possible, have in rows:
        add(f"  {kind:<26}{n:>9}{need / 2:>8g}{rooms:>10}{have:>10}")
    add("  'At least' is a minimum from hours alone; clashes between sections and teachers can only")
    add("  raise it. A lab with several items counts once for each item it has.")
