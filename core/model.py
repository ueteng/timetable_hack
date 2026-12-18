"""Builds and solves the CP-SAT timetabling model.

Hard rules: no double-booking of rooms, teachers or sections; sessions of one
course section on different days; teacher rest gap (regular teachers); start
slots limited by day length, breaks, cohort allowed times, teacher
unavailability and time locks (see core.events.start_domain); room type,
capacity, lab type / explicit room lists, room unavailability and weekend
rooms; back-to-back pairs; shared-course clash avoidance.

Soft rules (weighted penalties, see Settings.penalties): virtual rooms,
non-working days, 1-class days, large gaps, back-to-back classes, teacher
daily caps, oversized rooms, teacher preferences, room under-use, and changes
from the previous timetable in re-run mode.
"""
import itertools

from ortools.sat.python import cp_model

from core.events import (VIRTUAL_MARK, allowed_rooms, cohort_key, lock_key, back_to_back_locks)
from core.timeparse import DAYS, DAY_INDEX, time_to_minutes


def back_to_back_pairs(problem, events):
    """[(lock, first_event, second_event)] for every back-to-back lock that
    matches at least two sessions."""
    by_key = {}
    for ev in events:
        by_key.setdefault(lock_key(ev), []).append(ev)
    pairs = []
    for lock in back_to_back_locks(problem):
        evs = sorted(by_key.get((lock.program, lock.semester, lock.alias, lock.section, lock.type), []),
                     key=lambda e: e["session"])
        if len(evs) >= 2:
            pairs.append((lock, evs[0], evs[1]))
    return pairs


def compute_domains(problem, grid, events):
    """Start-slot domain and filter trace per event id, with back-to-back
    pairs applied. Shared by the pre-check and the model."""
    from core.events import start_domain
    domains = {}
    for ev in events:
        domains[ev["id"]] = start_domain(problem, grid, ev)
    for lock, e1, e2 in back_to_back_pairs(problem, events):
        starts, trace = start_domain(problem, grid, e1, extra_len=e2["duration"])
        if lock.day:
            starts = [t for t in starts if grid.slot_info[t]["day"] == lock.day]
            trace = trace + [(f"back-to-back on {lock.day}", len(starts))]
        if lock.start:
            slot = grid.index(lock.day, lock.start)
            starts = [t for t in starts if t == slot]
            trace = trace + [(f"back-to-back starting {lock.start}", len(starts))]
        if lock.window_start:
            from core.input_model import TimeRule
            allowed = grid.rule_slots(TimeRule(lock.day, lock.window_start, lock.window_end))
            total = e1["duration"] + e2["duration"]
            starts = [t for t in starts if all((t + k) in allowed for k in range(total))]
            trace = trace + [("back-to-back window", len(starts))]
        second = set(domains[e2["id"]][0])
        starts = [t for t in starts if t + e1["duration"] in second]
        trace = trace + [(f"second session ({e2['id']}) can follow", len(starts))]
        domains[e1["id"]] = (starts, trace)
    return domains


def room_layout(problem):
    """Room names and types as the model indexes them: real rooms, then
    virtual theory rooms, then virtual labs."""
    mv = problem.settings.max_virtual
    real = list(problem.rooms)
    names = (real + [f"{VIRTUAL_MARK} REQUIRED_NEW_THEORY_{i}" for i in range(1, mv + 1)]
             + [f"{VIRTUAL_MARK} REQUIRED_NEW_LAB_{i}" for i in range(1, mv + 1)])
    types = [problem.rooms[r].type for r in real] + ["Theory"] * mv + ["Lab"] * mv
    return names, types


class TimetableModel:
    planning = False      # True in core.planning.PlanningModel (rooms are kinds, not real rooms)

    def __init__(self, problem, grid, events, domains, previous=None, light=False):
        """light=True leaves out the large-gap count: a smaller model used only to find a first
        timetable quickly (see find_first), which then starts the full model."""
        self.problem, self.grid, self.events, self.domains = problem, grid, events, domains
        self.s = problem.settings
        self.light = light
        self.m = cp_model.CpModel()
        self.previous = previous or {}
        self._same_day_cache = {}
        self._build_rooms()
        self._build_event_vars()
        self.exempt_pairs = set()
        self._hard_constraints()
        self.penalty_terms = {}
        self._soft_constraints()

    # ------------------------------------------------------------------ rooms
    def _build_rooms(self):
        self.room_names, self.room_types = room_layout(self.problem)
        self.num_real = len(self.problem.rooms)
        mv = self.s.max_virtual
        self.virtual_theory = list(range(self.num_real, self.num_real + mv))
        self.virtual_lab = list(range(self.num_real + mv, self.num_real + 2 * mv))

    # ------------------------------------------------------------- event vars
    def _build_event_vars(self):
        m, g = self.m, self.grid
        self.start, self.end, self.day, self.room = {}, {}, {}, {}
        self.interval, self.room_lit, self.day_lit = {}, {}, {}
        self.real_rooms_of, self.room_intervals = {}, {i: [] for i in range(self.num_real)}
        # Virtual rooms are pooled per type: an event either takes a real room or "a virtual
        # room"; a cumulative constraint counts how many are needed at once, and concrete
        # REQUIRED_NEW_n names are assigned after solving (assign_virtual_rooms).
        self.virtual_pool = {"Theory": self.virtual_theory[:1], "Lab": self.virtual_lab[:1]}
        self.virtual_intervals = {"Theory": [], "Lab": []}
        for ev in self.events:
            eid, dur = ev["id"], ev["duration"]
            starts = self.domains[eid][0]
            start = m.NewIntVarFromDomain(cp_model.Domain.FromValues(starts), f"start_{eid}")
            end = m.NewIntVar(0, g.num, f"end_{eid}")
            self.interval[eid] = m.NewIntervalVar(start, dur, end, f"iv_{eid}")
            days = sorted({g.day_of(t) for t in starts})
            day = m.NewIntVarFromDomain(cp_model.Domain.FromValues(days), f"day_{eid}")
            m.Add(day * g.per_day <= start)
            m.Add(start <= day * g.per_day + g.per_day - 1)
            self.day_lit[eid] = {}
            for d in days:
                b = m.NewBoolVar(f"on_{eid}_{d}")
                m.Add(day == d).OnlyEnforceIf(b)
                m.Add(day != d).OnlyEnforceIf(b.Not())
                self.day_lit[eid][d] = b
            m.AddExactlyOne(self.day_lit[eid].values())

            choices = self._room_choices(ev)
            room = m.NewIntVarFromDomain(cp_model.Domain.FromValues(choices), f"room_{eid}")
            lits = {}
            for r in choices:
                lit = m.NewBoolVar(f"in_{eid}_{r}")
                lits[r] = lit
                iv = m.NewOptionalIntervalVar(start, dur, end, lit, f"opt_{eid}_{r}")
                self._add_room_interval(ev, r, iv)
            m.AddExactlyOne(lits.values())
            m.Add(room == sum(r * lit for r, lit in lits.items()))
            self.start[eid], self.end[eid], self.day[eid], self.room[eid], self.room_lit[eid] = start, end, day, room, lits

    def _room_choices(self, ev):
        """Room indices the event may take: its real rooms, then the virtual pool of its type."""
        real, virtual = allowed_rooms(self.problem, ev, self.room_names, self.room_types, self.num_real)
        self.real_rooms_of[ev["id"]] = real
        return real + (self.virtual_pool[ev["type"]] if virtual else [])

    def _add_room_interval(self, ev, r, iv):
        if r < self.num_real:
            self.room_intervals[r].append(iv)
        else:
            self.virtual_intervals[ev["type"]].append(iv)

    def _non_working_floor(self):
        """Fewest classes that must fall on non-working days (a proven minimum, shown in the
        progress so the part of the penalty that can never go down is visible). Per section:
        its classes cannot overlap, so at most as many fit on working days as their lengths,
        shortest first, fit into the working-day time the section can use at all."""
        g, working = self.grid, {DAY_INDEX[d] for d in self.s.working_days}
        floor = 0
        for evs in self.by_cohort.values():
            usable = set()
            for e in evs:
                for t in self.domains[e["id"]][0]:
                    if g.day_of(t) in working:
                        usable |= set(range(t, t + e["duration"]))
            room, fit = len(usable), 0
            for e in sorted(evs, key=lambda e: e["duration"]):
                if not any(g.day_of(t) in working for t in self.domains[e["id"]][0]):
                    continue
                if e["duration"] <= room:
                    room -= e["duration"]
                    fit += 1
            floor += len(evs) - fit
        return floor

    def same_day(self, a, b):
        """Bool that is true iff events a and b are on the same day; None if they never can be."""
        key = (a, b) if a < b else (b, a)
        if key in self._same_day_cache:
            return self._same_day_cache[key]
        common = set(self.day_lit[a]) & set(self.day_lit[b])
        if not common:
            self._same_day_cache[key] = None
            return None
        lit = self.m.NewBoolVar(f"same_day_{a}_{b}")
        self.m.Add(self.day[a] == self.day[b]).OnlyEnforceIf(lit)
        self.m.Add(self.day[a] != self.day[b]).OnlyEnforceIf(lit.Not())
        self._same_day_cache[key] = lit
        return lit

    # ------------------------------------------------------------------- hard
    def _hard_constraints(self):
        m, g, p = self.m, self.grid, self.problem

        for r, ivs in self.room_intervals.items():
            if len(ivs) > 1:
                m.AddNoOverlap(ivs)

        self.by_teacher, self.by_cohort, by_course = {}, {}, {}
        for ev in self.events:
            if ev["teacher"]:
                self.by_teacher.setdefault(ev["teacher"], []).append(ev)
            self.by_cohort.setdefault(cohort_key(ev), []).append(ev)
            by_course.setdefault(lock_key(ev), []).append(ev)
        for evs in list(self.by_teacher.values()) + list(self.by_cohort.values()):
            if len(evs) > 1:
                m.AddNoOverlap([self.interval[e["id"]] for e in evs])

        # Back-to-back pairs
        for lock, e1, e2 in back_to_back_pairs(p, self.events):
            a, b = e1["id"], e2["id"]
            m.Add(self.day[a] == self.day[b])
            m.Add(self.start[b] == self.end[a])
            self.exempt_pairs |= {(a, b), (b, a)}

        # Sessions of one course section (same type) on different days
        for evs in by_course.values():
            for e1, e2 in itertools.combinations(evs, 2):
                if (e1["id"], e2["id"]) not in self.exempt_pairs:
                    m.Add(self.day[e1["id"]] != self.day[e2["id"]])

        # Room unavailability and weekend rooms
        for ev in self.events:
            eid, dur, starts = ev["id"], ev["duration"], self.domains[ev["id"]][0]
            forbidden_time, forbidden_day = [], []
            for r in self.real_rooms_of[eid]:
                room = p.rooms[self.room_names[r]]
                blocked = set()
                for rule in room.unavailable:
                    blocked |= g.rule_slots(rule, touching=True)
                forbidden_time += [(r, t) for t in starts if any((t + k) in blocked for k in range(dur))]
                for d in (DAY_INDEX["Saturday"], DAY_INDEX["Sunday"]):
                    if DAYS[d] not in room.weekend_days and d in self.day_lit[eid]:
                        forbidden_day.append((r, d))
            if forbidden_time:
                m.AddForbiddenAssignments([self.room[eid], self.start[eid]], forbidden_time)
            if forbidden_day:
                m.AddForbiddenAssignments([self.room[eid], self.day[eid]], forbidden_day)

        # Teacher rest gap (regular teachers only)
        rest = self.s.teacher_rest_slots
        for name, evs in self.by_teacher.items():
            if p.teacher(name).is_visiting or rest <= 0:
                continue
            for e1, e2 in itertools.combinations(evs, 2):
                a, b = e1["id"], e2["id"]
                if (a, b) in self.exempt_pairs:
                    continue
                sd = self.same_day(a, b)
                if sd is None:
                    continue
                order = m.NewBoolVar(f"t_order_{a}_{b}")
                m.Add(self.start[b] >= self.end[a] + rest).OnlyEnforceIf([sd, order])
                m.Add(self.start[a] >= self.end[b] + rest).OnlyEnforceIf([sd, order.Not()])

        # Shared courses: the shared course must not clash with the target sections
        for sc in p.shared_courses:
            src_secs = {x.lower() for x in sc.source_sections}
            tgt_secs = {x.lower() for x in sc.target_sections}
            src = [e for e in self.events if e["program"] == sc.source_program and e["semester"] == sc.source_semester
                   and e["course_alias"] == sc.alias and (not src_secs or str(e["section"]).lower() in src_secs)]
            tgt = [e for e in self.events if e["program"] == sc.target_program and e["semester"] == sc.target_semester
                   and str(e["section"]).lower() in tgt_secs]
            for e1 in src:
                for e2 in tgt:
                    a, b = e1["id"], e2["id"]
                    if a == b or cohort_key(e1) == cohort_key(e2):
                        continue  # already kept apart by the cohort rule
                    sd = self.same_day(a, b)
                    if sd is None:
                        continue
                    order = m.NewBoolVar(f"shared_{a}_{b}")
                    m.Add(self.end[a] <= self.start[b]).OnlyEnforceIf([sd, order])
                    m.Add(self.end[b] <= self.start[a]).OnlyEnforceIf([sd, order.Not()])

    # ------------------------------------------------------------------- soft
    def _soft_constraints(self):
        m, g, s, p = self.m, self.grid, self.s, self.problem
        terms = {}

        # Virtual rooms needed = most virtual sessions of a type running at the same time
        needed = []
        for vtype, ivs in self.virtual_intervals.items():
            if not ivs:
                continue
            n = m.NewIntVar(0, s.max_virtual, f"virtual_{vtype}_needed")
            m.AddCumulative(ivs, [1] * len(ivs), n)
            needed.append(n)
        if not self.planning:
            terms["virtual_room"] = ("Virtual rooms needed", sum(needed))

        non_working = [DAY_INDEX[d] for d in DAYS if d not in s.working_days]
        terms["non_working_day"] = ("Classes on non-working days",
                                    sum(self.day_lit[e["id"]][d] for e in self.events for d in non_working if d in self.day_lit[e["id"]]))
        self.floors = {"non_working_day": self._non_working_floor()}

        # Cohort: isolated days, large gaps, back-to-back classes
        isolated, gaps, consecutive = [], [], []
        G = s.gap_threshold_slots
        w = s.penalties   # a penalty with weight 0 is not built at all (smaller model)
        for ck, evs in self.by_cohort.items():
            for d in range(len(DAYS)):
                lits = [self.day_lit[e["id"]][d] for e in evs if d in self.day_lit[e["id"]]]
                if not lits or not w["isolated_day"]:
                    continue
                iso = m.NewBoolVar(f"iso_{ck}_{d}")
                m.Add(sum(lits) == 1).OnlyEnforceIf(iso)
                m.Add(sum(lits) != 1).OnlyEnforceIf(iso.Not())
                isolated.append(iso)
            close = {e["id"]: [] for e in evs}   # "a class of this section follows x within G slots"
            for e1, e2 in itertools.combinations(evs, 2):
                a, b = e1["id"], e2["id"]
                sd = self.same_day(a, b)
                if sd is None:
                    continue
                order = m.NewBoolVar(f"c_order_{a}_{b}")
                m.Add(self.end[a] <= self.start[b]).OnlyEnforceIf([sd, order])
                m.Add(self.end[b] <= self.start[a]).OnlyEnforceIf([sd, order.Not()])
                if not w["large_gap"] and not w["consecutive_classes"]:
                    continue
                if w["large_gap"] and not self.light:
                    # cl: y is on the same day, after x, starting within G slots of x's end (exact)
                    for x, y, o in ((a, b, order), (b, a, order.Not())):
                        cl = m.NewBoolVar(f"close_{x}_{y}")
                        m.AddImplication(cl, sd)
                        m.AddImplication(cl, o)
                        m.Add(self.start[y] - self.end[x] <= G).OnlyEnforceIf(cl)
                        m.Add(self.start[y] - self.end[x] > G).OnlyEnforceIf([sd, o, cl.Not()])
                        close[x].append(cl)
                if (a, b) not in self.exempt_pairs and w["consecutive_classes"]:
                    cons = m.NewBoolVar(f"consec_{a}_{b}")
                    m.Add(self.start[b] - self.end[a] >= 1).OnlyEnforceIf([sd, order, cons.Not()])
                    m.Add(self.start[a] - self.end[b] >= 1).OnlyEnforceIf([sd, order.Not(), cons.Not()])
                    m.Add(self.start[b] == self.end[a]).OnlyEnforceIf([sd, order, cons])
                    m.Add(self.start[a] == self.end[b]).OnlyEnforceIf([sd, order.Not(), cons])
                    m.AddImplication(sd.Not(), cons.Not())
                    consecutive.append(cons)
            # Large gaps between neighbouring classes, as the audit counts them. On a day with n classes
            # there are n-1 neighbouring pairs; each class followed by another within G slots closes one
            # of them, so: gaps = sum over days of (n - occupied) - (classes followed closely).
            if w["large_gap"] and not self.light and len(evs) > 1:
                for d in range(len(DAYS)):
                    lits = [self.day_lit[e["id"]][d] for e in evs if d in self.day_lit[e["id"]]]
                    if len(lits) < 2:
                        continue
                    occ = m.NewBoolVar(f"occ_{ck}_{d}")
                    m.AddMaxEquality(occ, lits)
                    gaps.append(sum(lits) - occ)
                for x, cls in close.items():
                    if cls:
                        has_close = m.NewBoolVar(f"has_close_{x}")
                        m.AddMaxEquality(has_close, cls)
                        gaps.append(-has_close)
        terms["isolated_day"] = ("Isolated days (1 class)", sum(isolated))
        terms["large_gap"] = (f"Large gaps (> {G} slots)", sum(gaps))
        terms["consecutive_classes"] = ("Back-to-back classes", sum(consecutive))

        # Teacher daily caps
        daily = []
        for name, evs in self.by_teacher.items():
            if len(evs) <= 1 or not w["teacher_daily_limit"]:
                continue
            t = p.teacher(name)
            if t.is_visiting:
                cap = s.visiting_daily_cap
            elif len(evs) >= s.heavy_load_sessions:
                cap = s.heavy_load_daily_cap
            else:
                cap = s.regular_daily_cap
            for d in range(len(DAYS)):
                lits = [self.day_lit[e["id"]][d] for e in evs if d in self.day_lit[e["id"]]]
                if len(lits) <= cap:
                    continue
                viol = m.NewBoolVar(f"cap_{name}_{d}")
                m.Add(sum(lits) <= cap).OnlyEnforceIf(viol.Not())
                m.Add(sum(lits) > cap).OnlyEnforceIf(viol)
                daily.append(viol)
        terms["teacher_daily_limit"] = ("Teacher daily limit exceeded", sum(daily))

        # Oversized rooms
        oversized = []
        for ev in self.events:
            for r in self.real_rooms_of[ev["id"]]:
                if p.rooms[self.room_names[r]].capacity > ev["capacity"] * s.oversize_factor:
                    oversized.append(self.room_lit[ev["id"]][r])
        if not self.planning:
            terms["room_capacity"] = ("Oversized rooms", sum(oversized))

        # Teacher preferences (morning cut-off is per day, not absolute)
        prefs = []
        cutoff = (time_to_minutes(s.morning_cutoff) - s.start_hour * 60) // 30
        for ev in self.events:
            t = p.teachers.get(ev["teacher"])
            if not t:
                continue
            eid = ev["id"]
            if t.prefer_morning:
                starts = self.domains[eid][0]
                morning = [x for x in starts if x % g.per_day < cutoff]
                if morning and len(morning) < len(starts):
                    late = m.NewBoolVar(f"afternoon_{eid}")
                    m.AddLinearExpressionInDomain(self.start[eid], cp_model.Domain.FromValues(morning)).OnlyEnforceIf(late.Not())
                    prefs.append(late)
                elif not morning:
                    prefs.append(1)
            for dname in t.avoid_days:
                d = DAY_INDEX[dname]
                if d in self.day_lit[eid]:
                    prefs.append(self.day_lit[eid][d])
        terms["teacher_preference"] = ("Teacher preferences not met", sum(prefs))

        # Room under-use: theory hours that could sit in real theory rooms but don't
        if self.planning:
            self.penalty_terms = terms
            m.Minimize(sum(expr * s.penalties[key] for key, (_, expr) in terms.items()))
            return
        real_theory = [i for i in range(self.num_real) if self.room_types[i] == "Theory"]
        working = [d for d in DAYS if d in s.working_days]
        available = len(real_theory) * len(working) * g.per_day
        # sessions whose room list allows no theory room (e.g. a class held in a lab) are left out
        theory = [e for e in self.events if e["type"] == "Theory"
                  and any(r in self.room_lit[e["id"]] for r in real_theory)]
        needed = sum(e["duration"] for e in theory)
        baseline = min(available, needed)
        occupied = sum(e["duration"] * self.room_lit[e["id"]][r]
                       for e in theory for r in real_theory if r in self.room_lit[e["id"]])
        empty = m.NewIntVar(0, max(available, 0), "effective_empty_slots")
        m.Add(empty >= baseline - occupied)
        terms["room_under_utilization"] = ("Room under-use (slots)", empty)

        # Stability (re-run mode)
        changed = []
        for eid, old in self.previous.items():
            if eid not in self.start:
                continue
            diffs = []
            if old.get("start") is not None:
                m.AddHint(self.start[eid], old["start"])
                b = m.NewBoolVar(f"moved_{eid}")
                m.Add(self.start[eid] == old["start"]).OnlyEnforceIf(b.Not())
                diffs.append(b)
            old_room = old.get("room")
            if old_room is not None and old_room >= self.num_real:   # was in a virtual room
                pool = self.virtual_pool[self.room_types[old_room]]
                old_room = pool[0] if pool else None
            if old_room is not None and old_room in self.room_lit[eid]:
                m.AddHint(self.room[eid], old_room)
                diffs.append(self.room_lit[eid][old_room].Not())
            if diffs:
                c = m.NewBoolVar(f"changed_{eid}")
                for dlit in diffs:
                    m.AddImplication(dlit, c)
                changed.append(c)
        if changed:
            terms["stability"] = ("Events changed from previous timetable", sum(changed))

        self.penalty_terms = terms
        m.Minimize(sum(expr * s.penalties[key] for key, (_, expr) in terms.items()))


def _assign_virtual_rooms(tm, values):
    """Give each pooled virtual session a concrete REQUIRED_NEW_n room (interval
    colouring: the cumulative bound guarantees n rooms are enough)."""
    by_id = {e["id"]: e for e in tm.events}
    for vtype, rooms in (("Theory", tm.virtual_theory), ("Lab", tm.virtual_lab)):
        pool = tm.virtual_pool[vtype]
        if not pool:
            continue
        evs = sorted((eid for eid, v in values.items() if v["room_val"] == pool[0]),
                     key=lambda eid: values[eid]["start_val"])
        free_at = [0] * len(rooms)
        for eid in evs:
            st, dur = values[eid]["start_val"], by_id[eid]["duration"]
            k = next((i for i, t in enumerate(free_at) if t <= st), None)
            if k is None:          # cannot happen while the cumulative bound holds
                k = min(range(len(rooms)), key=lambda i: free_at[i])
            free_at[k] = st + dur
            values[eid]["room_val"] = rooms[k]
    return values


TimetableModel.assign_virtual_rooms = _assign_virtual_rooms


class SolutionTracker(cp_model.CpSolverSolutionCallback):
    def __init__(self, tm):
        super().__init__()
        self.tm = tm
        self.values = {}
        self.count = 0
        self.best = None
        self.offset = 0.0

    def on_solution_callback(self):
        tm = self.tm
        self.count += 1
        self.values = tm.assign_virtual_rooms(
            {eid: {"start_val": self.Value(tm.start[eid]), "room_val": self.Value(tm.room[eid])} for eid in tm.start})
        self.best = int(self.ObjectiveValue())
        bound = int(self.BestObjectiveBound())
        floors = getattr(tm, "floors", {})
        fixed = sum(floors.get(k, 0) * tm.s.penalties[k] for k in tm.penalty_terms)
        floor = max(bound, fixed)
        room = self.best - floor
        print(f"\n   🎉 Solution #{self.count} at {self.WallTime() + self.offset:.0f}s | Total penalty: {self.best} | "
              f"proven floor: {floor} | still improvable: at most {room}"
              + (f" ({100 * room / self.best:.0f}%)" if self.best else ""))
        items = list(tm.penalty_terms.items())
        for n, (key, (label, expr)) in enumerate(items):
            count = self.Value(expr) if not isinstance(expr, int) else expr
            branch = "└──" if n == len(items) - 1 else "├──"
            note = f" (at least {floors[key]} unavoidable)" if floors.get(key) else ""
            print(f"      {branch} {label}: {count} × {tm.s.penalties[key]} = {count * tm.s.penalties[key]}{note}")


def find_first(tm, seconds):
    """Solve the (light) model until its first timetable; returns {event: (start, room)} or {}."""
    solver = cp_model.CpSolver()
    solver.parameters.stop_after_first_solution = True
    if tm.s.solver_workers > 0:
        solver.parameters.num_workers = tm.s.solver_workers
    solver.parameters.max_time_in_seconds = max(1.0, seconds)
    solver.parameters.max_deterministic_time = tm.s.solver_max_time
    try:
        status = solver.Solve(tm.m)
    except KeyboardInterrupt:
        return {}
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return {}
    return {eid: (solver.Value(tm.start[eid]), solver.Value(tm.room[eid])) for eid in tm.start}


def hint_from(tm, first):
    tm.m.ClearHints()
    for eid, (st, room) in first.items():
        tm.m.AddHint(tm.start[eid], st)
        tm.m.AddHint(tm.room[eid], room)
        for r, lit in tm.room_lit[eid].items():
            tm.m.AddHint(lit, r == room)


def solve(tm, seconds_used=0.0):
    solver = cp_model.CpSolver()
    # Same meaning as the original code: CP-SAT "deterministic time" (effort units).
    # On this problem one unit can take far longer than a second of real time, so an
    # optional real-time cap (minutes) stops the run as well; whichever comes first wins.
    solver.parameters.max_deterministic_time = tm.s.solver_max_time
    if tm.s.solver_workers > 0:
        solver.parameters.num_workers = tm.s.solver_workers
    if tm.s.solver_max_minutes > 0:
        solver.parameters.max_time_in_seconds = max(1.0, tm.s.solver_max_minutes * 60 - seconds_used)
    solver.parameters.log_search_progress = True
    solver.parameters.log_to_stdout = True
    tracker = SolutionTracker(tm)
    tracker.offset = seconds_used     # time spent finding the first timetable, so times count from the start
    try:
        status = solver.Solve(tm.m, tracker)
    except KeyboardInterrupt:
        print("\n   ⚠️ Solver interrupted by user; keeping the best solution found so far.")
        status = cp_model.FEASIBLE if tracker.values else cp_model.UNKNOWN
    print(f"\n   Solver status: {solver.StatusName(status)} after {solver.WallTime():.1f}s, {tracker.count} solution(s)")
    return status, tracker
