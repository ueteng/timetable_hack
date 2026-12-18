"""Room Planning mode: the fewest rooms of each kind the curriculum fits in.

No real rooms are used. Every session goes into a pooled room *kind*: one kind
for theory rooms and one per kind of lab. All rules about people stay hard
(teachers, sections, cohorts, locks, shared courses, rest gaps, same-day rule),
and classes are kept to the working days (weekend cohorts keep their own times).
Room lists on Curriculum rows, room capacities and real-room closures are ignored.

Lab kinds, in this order of preference:
  B. the LabKinds sheet, if it has rows (kinds you define, with optional weights);
  C. otherwise one kind per distinct equipment set among the labs in the Rooms sheet;
  A. if there are no labs at all, one kind per equipment set the courses ask for.
A lab session may use any kind that has everything its Lab Type needs (no Lab Type =
any lab). A need that no kind covers gets a kind of its own, with a note.

Solving, in stages (the time limits are shared between them):
  1. fewest rooms: minimise the weighted number of rooms of every kind (hard rules only);
  2. best timetable with exactly those rooms: the usual quality penalties;
  3. (optional) the same with one spare room of each kind used, to show what it buys.
Stage 1 also gives a proven lower bound; the pre-check estimate adds per-kind minimums.

Outputs go to the room_planning/ folder, so the real timetable files are not touched:
room_plan.xlsx (summary, busiest times, per equipment item) and the usual timetable
files with planned rooms named "Theory room 1", "Lab [it+general] 1", ...
"""
import math
import os

from ortools.sat.python import cp_model

from core.events import matching_cohort_windows
from core.model import TimetableModel
from core.timeparse import DAYS, DAY_INDEX

PLAN_DIR = "room_planning"
SCALE = 10000
ROOM_TERMS = ("virtual_room", "room_capacity", "room_under_utilization", "non_working_day", "stability")


# ---------------------------------------------------------------- kinds
def _kind_name(equipment):
    return f"Lab [{'+'.join(sorted(equipment)) or 'any'}]"


def plan_kinds(problem, events):
    """([kind dict], source text, [notes]). Kind 0 is the theory room."""
    notes = []
    if problem.lab_kinds:
        labs = [dict(name=k.name, equipment=set(k.equipment), weight=k.weight) for k in problem.lab_kinds]
        source = "B: your LabKinds sheet"
        for k in labs:
            k["have"] = sum(1 for r in problem.rooms.values() if r.type == "Lab" and k["equipment"] <= r.equipment)
            k["have_note"] = "labs now with this equipment"
    else:
        sets = []
        for r in problem.rooms.values():
            if r.type == "Lab" and frozenset(r.equipment) not in sets:
                sets.append(frozenset(r.equipment))
        if sets:
            source = "C: one kind per equipment set of the labs in the Rooms sheet"
        else:
            source = "A: one kind per Lab Type the courses ask for (no labs in the Rooms sheet)"
            for e in events:
                if e["type"] == "Lab" and frozenset(e["course"].needs) not in sets:
                    sets.append(frozenset(e["course"].needs))
        labs = []
        for fs in sets:
            like = [r.name for r in problem.rooms.values() if r.type == "Lab" and frozenset(r.equipment) == fs]
            labs.append(dict(name=_kind_name(fs), equipment=set(fs), weight=1.0, have=len(like),
                             have_note=", ".join(like)))
    for e in events:
        needs = e["course"].needs
        if e["type"] == "Lab" and not any(needs <= k["equipment"] for k in labs):
            k = dict(name=_kind_name(needs), equipment=set(needs), weight=1.0, have=0, have_note="added")
            labs.append(k)
            notes.append(f"No lab kind has {', '.join(sorted(needs))} (needed by {e['course'].alias}); "
                         f"added the kind '{k['name']}'.")
    theory_have = sum(1 for r in problem.rooms.values() if r.type == "Theory")
    kinds = [dict(name="Theory room", type="Theory", equipment=set(), weight=1.0, have=theory_have,
                  have_note="theory rooms now")]
    kinds += [dict(k, type="Lab") for k in labs]
    return kinds, source, notes


def planning_domains(problem, grid, events, domains):
    """Keep classes on the working days, except sections with a Cohorts rule (their own times).
    A session that could only fall outside them (e.g. locked on a Saturday) keeps its times."""
    working = {DAY_INDEX[d] for d in problem.settings.working_days}
    out = {}
    for ev in events:
        starts, trace = domains[ev["id"]]
        if not matching_cohort_windows(problem, ev):
            kept = [t for t in starts if grid.day_of(t) in working]
            if kept and len(kept) < len(starts):
                starts, trace = kept, trace + [("working days only (planning)", len(kept))]
        out[ev["id"]] = (starts, trace)
    return out


# ---------------------------------------------------------------- model
class PlanningModel(TimetableModel):
    planning = True

    def __init__(self, problem, grid, events, domains, kinds):
        self.kinds = kinds
        super().__init__(problem, grid, events, domains)

    def _build_rooms(self):
        self.num_real = 0
        self.room_names = [k["name"] for k in self.kinds]
        self.room_types = [k["type"] for k in self.kinds]
        self.virtual_theory, self.virtual_lab = [], []
        self.kind_intervals = {i: [] for i in range(len(self.kinds))}

    def _room_choices(self, ev):
        self.real_rooms_of[ev["id"]] = []
        if ev["type"] == "Theory":
            return [0]
        needs = ev["course"].needs
        return [i for i, k in enumerate(self.kinds) if k["type"] == "Lab" and needs <= k["equipment"]]

    def _add_room_interval(self, ev, r, iv):
        self.kind_intervals[r].append(iv)

    def _soft_constraints(self):
        super()._soft_constraints()
        m = self.m
        for key in ROOM_TERMS:
            self.penalty_terms.pop(key, None)
        self.count = {}
        for k, ivs in self.kind_intervals.items():
            n = m.NewIntVar(0, len(ivs), f"rooms_{k}")
            if ivs:
                m.AddCumulative(ivs, [1] * len(ivs), n)
            self.count[k] = n
        self._estimate_bounds()
        # Fewest (weighted) rooms first; between plans with the same number, labs with less
        # equipment are preferred (otherwise a lab that has everything would absorb every course).
        # SCALE keeps the tie-break from ever trading one more room for simpler labs.
        self.room_objective = sum((int(round(self.kinds[k]["weight"] * 10)) * SCALE + len(self.kinds[k]["equipment"])) * n
                                  for k, n in self.count.items())
        self.quality_objective = sum(expr * self.s.penalties[key] for key, (_, expr) in self.penalty_terms.items())

    def _estimate_bounds(self):
        """The pre-check's planning estimate as extra (valid) lower bounds: they help the solver
        prove its answer is the minimum."""
        self.bounds = {}
        for row in getattr(self.problem, "planning_estimate", []) or []:
            item, low = row.get("item"), row.get("rooms", 0)
            if not low:
                continue
            if item == "theory":
                ks = [0]
            elif item == "labs":
                ks = [k for k in self.count if self.kinds[k]["type"] == "Lab"]
            else:
                ks = [k for k in self.count if self.kinds[k]["type"] == "Lab" and item in self.kinds[k]["equipment"]]
            if ks:
                self.m.Add(sum(self.count[k] for k in ks) >= low)
                self.bounds[item] = (low, ks)

    def set_count_limits(self, limits):
        """limits: {kind: max} (None = no limit). Changed in place between stages."""
        for k, n in self.count.items():
            hi = limits.get(k)
            proto = self.m.Proto().variables[n.Index()]
            proto.domain.clear()
            proto.domain.extend([0, len(self.kind_intervals[k]) if hi is None else hi])


class PlanTracker(cp_model.CpSolverSolutionCallback):
    def __init__(self, tm, stage):
        super().__init__()
        self.tm, self.stage = tm, stage
        self.values, self.counts, self.terms = {}, {}, {}
        self.count, self.best = 0, None

    def on_solution_callback(self):
        tm = self.tm
        self.count += 1
        self.values = {eid: {"start_val": self.Value(tm.start[eid]), "room_val": self.Value(tm.room[eid])}
                       for eid in tm.start}
        self.counts = {k: self.Value(n) for k, n in tm.count.items()}
        self.terms = {key: (self.Value(expr) if not isinstance(expr, int) else expr)
                      for key, (_, expr) in tm.penalty_terms.items()}
        self.best = int(self.ObjectiveValue())
        used = ", ".join(f"{tm.kinds[k]['name']}: {c}" for k, c in self.counts.items() if c)
        if self.stage == 1:
            print(f"   🏗️ Solution #{self.count} | rooms: {sum(self.counts.values())} ({used})")
        else:
            print(f"   🎉 Solution #{self.count} | quality penalty {self.best} | rooms: {used}")


def _run(tm, stage, objective, share, hints=None):
    m, s = tm.m, tm.s
    m.ClearObjective()
    m.Minimize(objective)
    m.ClearHints()
    for var, val in (hints or []):
        m.AddHint(var, val)
    solver = cp_model.CpSolver()
    solver.parameters.max_deterministic_time = max(1.0, s.solver_max_time * share)
    if s.solver_workers > 0:
        solver.parameters.num_workers = s.solver_workers
    if s.solver_max_minutes > 0:
        solver.parameters.max_time_in_seconds = s.solver_max_minutes * 60 * share
    solver.parameters.log_search_progress = False
    tracker = PlanTracker(tm, stage)
    interrupted = False
    try:
        status = solver.Solve(m, tracker)
    except KeyboardInterrupt:
        interrupted = True
        print("\n   ⚠️ Stopped by user; keeping the best plan found so far.")
        status = cp_model.FEASIBLE if tracker.values else cp_model.UNKNOWN
    bound = solver.BestObjectiveBound() if not interrupted else None
    print(f"   Stage {stage}: {solver.StatusName(status)} after {solver.WallTime():.1f}s, {tracker.count} solution(s)")
    return status, tracker, bound, interrupted


def _hints(tm, values, counts):
    out = []
    for eid, v in values.items():
        out += [(tm.start[eid], v["start_val"]), (tm.room[eid], v["room_val"])]
    out += [(tm.count[k], c) for k, c in counts.items()]
    return out


def solve_planning(tm):
    """Returns a result dict, or None when no plan was found."""
    stages = 3 if tm.s.planning_spare_check else 2
    share = 1 / stages
    print("\n🏗️ Stage 1: fewest rooms of each kind (all rules about people are hard)...")
    status, t1, bound, stopped = _run(tm, 1, tm.room_objective, share)
    if not t1.values:
        return None
    counts = dict(t1.counts)
    result = dict(counts=counts, values=t1.values, terms=t1.terms, proven=status == cp_model.OPTIMAL,
                  bound=math.ceil(bound / (10 * SCALE) - 1e-9) if bound is not None else None,
                  weighted=t1.best // SCALE / 10, stopped=stopped, spare=None)
    if stopped:
        return result

    print("\n🎨 Stage 2: best timetable with exactly these rooms...")
    tm.set_count_limits(counts)
    _, t2, _, stopped = _run(tm, 2, tm.quality_objective, share, _hints(tm, t1.values, counts))
    if t2.values:
        result.update(values=t2.values, terms=t2.terms, quality=t2.best)
    else:
        result["quality"] = sum(t1.terms[k] * tm.s.penalties[k] for k in t1.terms)
    result["stopped"] = stopped
    if stopped or stages < 3:
        return result

    spare = {k: (c + 1 if c or k == 0 else 0) for k, c in counts.items()}
    print("\n➕ Stage 3: the same with one spare room of each kind used...")
    tm.set_count_limits(spare)
    _, t3, _, stopped = _run(tm, 3, tm.quality_objective, share, _hints(tm, result["values"], counts))
    if t3.values:
        result["spare"] = dict(quality=t3.best, terms=t3.terms, counts=t3.counts)
    result["stopped"] = stopped
    return result


# ---------------------------------------------------------------- report
def _assign(tm, values, counts):
    """Concrete rooms per kind (interval colouring). Returns (values, names, types)."""
    by_id = {e["id"]: e for e in tm.events}
    names, types, first = [], [], {}
    for k, kind in enumerate(tm.kinds):
        first[k] = len(names)
        for i in range(1, counts.get(k, 0) + 1):
            names.append(f"{kind['name']} {i}")
            types.append(kind["type"])
    out = {}
    for k in range(len(tm.kinds)):
        evs = sorted((eid for eid, v in values.items() if v["room_val"] == k), key=lambda e: values[e]["start_val"])
        free_at = [0] * max(counts.get(k, 0), 1)
        for eid in evs:
            st, dur = values[eid]["start_val"], by_id[eid]["duration"]
            j = next((i for i, t in enumerate(free_at) if t <= st), None)
            if j is None:                        # cannot happen while the cumulative bound holds
                j = min(range(len(free_at)), key=lambda i: free_at[i])
            free_at[j] = st + dur
            out[eid] = {"start_val": st, "room_val": first[k] + j}
    return out, names, types


def _hours_per_room(tm):
    """Teaching hours one room offers a week: working days minus breaks."""
    g, s = tm.grid, tm.s
    breaks = set()
    for b in s.breaks:
        breaks |= g.rule_slots(b, touching=True)
    slots = [DAY_INDEX[d] * g.per_day + n for d in s.working_days for n in range(g.per_day)]
    return sum(1 for t in slots if t not in breaks) / 2


def _busiest(tm, values, k, n):
    """Times when all n rooms of kind k are in use: [('Monday 10:00-12:00', hours)]."""
    if not n:
        return []
    g = tm.grid
    use = [0] * g.num
    by_id = {e["id"]: e for e in tm.events}
    for eid, v in values.items():
        if v["room_val"] == k:
            for t in range(v["start_val"], v["start_val"] + by_id[eid]["duration"]):
                use[t] += 1
    ranges, t = [], 0
    while t < g.num:
        if use[t] >= n:
            u = t
            while u + 1 < g.num and use[u + 1] >= n and g.day_of(u + 1) == g.day_of(t):
                u += 1
            ranges.append((g.describe(t, u - t + 1), (u - t + 1) / 2))
            t = u + 1
        else:
            t += 1
    return ranges


def report_and_export(problem, tm, result, source, notes, export):
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment

    counts, values = result["counts"], result["values"]
    s = problem.settings
    per_room = _hours_per_room(tm)
    estimate = {r["item"]: r for r in (getattr(problem, "planning_estimate", None) or [])}

    rows = []
    for k, kind in enumerate(tm.kinds):
        sessions = len(tm.kind_intervals[k])
        used = sum(1 for v in values.values() if v["room_val"] == k)
        if not sessions:
            continue
        hours = sum(e["duration"] for e in tm.events if values[e["id"]]["room_val"] == k) / 2
        est = estimate.get("theory", {}).get("rooms") if k == 0 else None
        busy = _busiest(tm, values, k, counts.get(k, 0))
        n = counts.get(k, 0)
        working = {DAY_INDEX[d] for d in s.working_days}
        weekday_hours = sum(e["duration"] for e in tm.events if values[e["id"]]["room_val"] == k
                            and tm.grid.day_of(values[e["id"]]["start_val"]) in working) / 2
        rows.append(dict(kind=kind["name"], equipment=", ".join(sorted(kind["equipment"])) or ("—" if k else ""),
                         sessions_possible=sessions, sessions=used, hours=hours, rooms=n,
                         at_least=est, have=kind.get("have"), have_note=kind.get("have_note", ""),
                         weight=kind["weight"], busiest="; ".join(t for t, _ in busy),
                         full_hours=sum(h for _, h in busy),
                         use=round(100 * weekday_hours / (n * per_room), 0) if n else None))
    items = []
    for item, (low, ks) in sorted(getattr(tm, "bounds", {}).items()):
        if item in ("theory",):
            continue
        label = "All labs" if item == "labs" else f"Labs with '{item}'"
        items.append(dict(label=label, planned=sum(counts.get(k, 0) for k in ks), at_least=low,
                          have=estimate.get(item, {}).get("have")))

    print("\n" + "=" * 72)
    print("🏗️ ROOM PLAN")
    print("=" * 72)
    print(f"Lab kinds: {source}")
    for n in notes:
        print(f"   ⚠️ {n}")
    print(f"Classes kept to {', '.join(d[:3] for d in s.working_days)} (weekend cohorts keep their own times); "
          "room lists, capacities and room closures ignored.")
    print(f"One room offers {per_room:g} teaching hours a week on the working days. 'Use' = hours booked on the "
          "working days / hours the planned rooms offer then; 'Full' = hours a week when every room of the kind is busy.")
    print(f"\n{'Kind':<34}{'Sessions':>9}{'Hours':>8}{'Rooms':>7}{'Have now':>10}{'Use':>7}{'Full':>7}")
    for r in rows:
        use = f"{r['use']:g}%" if r["use"] is not None else ""
        have = r["have"] if r["have"] is not None else ""
        mark = " (= minimum)" if r["at_least"] is not None and r["rooms"] == r["at_least"] else ""
        print(f"{r['kind']:<34}{r['sessions']:>9}{r['hours']:>8g}{r['rooms']:>7}{have:>10}{use:>7}{r['full_hours']:>6g}h{mark}")
    total = sum(r["rooms"] for r in rows)
    print(f"{'Total':<34}{'':>9}{'':>8}{total:>7}")
    if items:
        print("\nPer equipment item (planned labs that have it / minimum from hours alone):")
        for it in items:
            print(f"   {it['label']:<30} {it['planned']:>3} planned, at least {it['at_least']}"
                  + (f", {it['have']} now" if it['have'] is not None else "")
                  + ("  (= minimum)" if it["planned"] == it["at_least"] else ""))
    if result["proven"]:
        print("\n✅ Proven minimum: no plan with fewer (weighted) rooms satisfies all the rules.")
    elif result.get("bound") is not None:
        print(f"\nℹ️ Not proven minimal in the time given: found {result['weighted']:g} weighted rooms, "
              f"the solver proved at least {result['bound']}. More solver time may lower it.")
    if result.get("stopped"):
        print("⚠️ The run was stopped early; the plan may not be minimal.")
    quality = result.get("quality")
    if quality is not None:
        print(f"\nTimetable quality with these rooms: penalty {quality}")
        for key, (label, _) in tm.penalty_terms.items():
            v = result["terms"].get(key, 0)
            if v:
                print(f"   ├── {label}: {v} × {s.penalties[key]}")
    sp = result.get("spare")
    if sp:
        print(f"\nWith one spare room of each kind used: penalty {sp['quality']} (vs {quality})")
        for key, (label, _) in tm.penalty_terms.items():
            a, b = result["terms"].get(key, 0), sp["terms"].get(key, 0)
            if a != b:
                print(f"   ├── {label}: {a} → {b}")
    print("=" * 72)

    os.makedirs(PLAN_DIR, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Room plan"
    head = ["Kind", "Equipment", "Rooms needed", "At least (hours alone)", "Have now", "Like / note",
            "Sessions", "Hours a week", "Use of planned rooms (%)", "Hours a week all in use", "Weight"]
    ws.append(head)
    for r in rows:
        ws.append([r["kind"], r["equipment"], r["rooms"], r["at_least"], r["have"], r["have_note"],
                   r["sessions"], r["hours"], r["use"], r["full_hours"], r["weight"]])
    ws.append(["Total", None, total])
    ws.append([])
    ws.append(["Lab kinds", source])
    ws.append(["Proven minimum", "yes" if result["proven"] else
               (f"no: at least {result['bound']} (weighted)" if result.get("bound") is not None else "no")])
    if quality is not None:
        ws.append(["Quality penalty", quality])
    if sp:
        ws.append(["With one spare room per kind", sp["quality"]])
    for n in notes:
        ws.append(["Note", n])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E78")
        c.alignment = Alignment(wrap_text=True, vertical="top")
    for col, w in zip("ABCDEFGHIJK", (30, 28, 13, 14, 10, 40, 10, 12, 14, 14, 8)):
        ws.column_dimensions[col].width = w

    ws = wb.create_sheet("Busiest times")
    ws.append(["Kind", "Rooms", "Times when every room of the kind is in use"])
    for r in rows:
        if r["busiest"]:
            ws.append([r["kind"], r["rooms"], r["busiest"].replace("; ", "\n")])
            ws.cell(row=ws.max_row, column=3).alignment = Alignment(wrap_text=True, vertical="top")
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["C"].width = 60

    ws = wb.create_sheet("Per equipment item")
    ws.append(["Equipment", "Planned labs that have it", "At least (hours alone)", "Labs now that have it"])
    for it in items:
        ws.append([it["label"], it["planned"], it["at_least"], it["have"]])
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.column_dimensions["A"].width = 30
    wb.save(os.path.join(PLAN_DIR, "room_plan.xlsx"))

    assigned, names, types = _assign(tm, values, counts)
    cwd = os.getcwd()
    os.chdir(PLAN_DIR)
    try:
        export(assigned, names, types)
    finally:
        os.chdir(cwd)
    print(f"✅ Room plan saved in {PLAN_DIR}/: room_plan.xlsx, semester_timetable.xlsx, "
          "Master_Timeline_Schedule.xlsx, interactive_timetable.html")
