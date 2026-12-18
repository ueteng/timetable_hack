"""The AI assistant: a language model that answers coordinators' questions by calling the
toolbox, so every fact comes from the timetable and the workbook, never from the model.

The model (Groq's OpenAI-compatible API by default) gets the question and a list of tools.
It asks for tool calls; this module runs them on the current timetable and returns the
results; the model then writes the answer. Plain-word rules ("Dr. X can't teach Friday
mornings") become proposed workbook changes, which the user applies with a button.
"""
import difflib
import json
import os
import re

import requests

from core.timeparse import DAYS
from core.toolbox import Timetable, hhmm

API_URL = os.environ.get("ASSISTANT_API_URL", "https://api.groq.com/openai/v1/chat/completions")
MODELS = ["openai/gpt-oss-120b", "llama-3.3-70b-versatile", "openai/gpt-oss-20b", "llama-3.1-8b-instant"]
MAX_ROUNDS = 6

SYSTEM = """You are the assistant inside TimeTable Studio, a university timetabling app. You help \
timetable coordinators, heads of department and teachers.

Rules:
- Stay on this app's subject: this timetable, its workbook, scheduling, rooms, teachers, \
enrolment and how to use the app. General timetabling advice is fine. For anything unrelated \
(news, coding, homework, other topics), say in one friendly sentence that you only help with \
the timetable, and suggest a question you can answer.
- Every fact about the timetable, rooms, teachers or the workbook must come from a tool call. \
Never guess times, rooms or names. If a tool returns an error, explain it simply or try again \
with corrected names.
- Sections are written as program, semester and section, e.g. "BSEE 3 A". If the user leaves out \
the program and there is only one, use it.
- Times are 24-hour HH:MM. Days are Monday to Sunday.
- To change a rule (teacher unavailable or only available at some times, fix a class at a time, \
limit a section to some times), call propose_workbook_change. It does NOT change anything yet: \
say "I've prepared this change" (never "done" or "is now marked"), that the user applies it with \
the button below, and that a new run is needed afterwards.
- Format with Markdown only (tables, bold, lists); never HTML tags such as <br>.
- Free times: summarise, e.g. the best 1-3 options per day, not every start time.
- Some sections only meet at restricted times (e.g. weekend sections); when an answer relies on \
such a section, say so (tool results list them under section_notes).
- Answer briefly and clearly: short sentences, bullet lists or a small table. Lead with the \
answer (yes / no / the times), then the details.
- If the question has nothing to do with timetabling, say what you can help with.
"""


def _fmt(rules):
    """'Fri 08:00-12:00; Mon' from TimeRule objects or parsed dicts."""
    from core.timeparse import format_time_spec
    return format_time_spec([r if isinstance(r, dict) else {"day": r.day, "start": r.start, "end": r.end} for r in rules])


def _norm(text):
    return re.sub(r"[^a-z0-9]+", " ", str(text).lower()).strip()


def _best(name, options, what):
    """The option matching `name` (exact, case-insensitive, then close spelling)."""
    if not options:
        raise ValueError(f"no {what}s are known")
    by_norm = {_norm(o): o for o in options}
    n = _norm(name)
    if n in by_norm:
        return by_norm[n]
    hits = [o for o in options if n and (n in _norm(o) or _norm(o) in n)]
    if len(hits) == 1:
        return hits[0]
    close = difflib.get_close_matches(n, list(by_norm), n=4, cutoff=0.6)
    if len(close) == 1:
        return by_norm[close[0]]
    suggestions = [by_norm[c] for c in close] or hits[:4]
    raise ValueError(f"unknown {what} '{name}'" + (f"; did you mean {', '.join(suggestions)}?" if suggestions else ""))


class Tools:
    """The functions the model may call, over one workspace's timetable and workbook."""

    def __init__(self, tt, workbook="timetable_input.xlsx", log_file="log.txt"):
        self.tt = tt
        self.workbook = workbook
        self.log_file = log_file
        self.proposals = []

    # ------------------------------------------------------------ name resolution
    def group(self, text):
        groups = self.tt.groups()
        programs = sorted({g[0] for g in groups})
        t = str(text).upper()
        prog = next((p for p in programs if re.search(rf"\b{re.escape(p)}\b", t)), None)
        if prog is None:
            if len(programs) != 1:
                raise ValueError(f"say which program: {', '.join(programs)}")
            prog = programs[0]
        rest = re.sub(rf"\b{re.escape(prog)}\b", " ", t)
        sem = re.search(r"(?:SEMESTER|SEM|S)?\s*(\d{1,2})", rest)
        if not sem:
            raise ValueError(f"which semester for '{text}'? Write e.g. '{prog} 3 A'")
        after = rest[sem.end():]
        sec = re.search(r"(?:SECTION|SEC)?\s*\b([A-Z])\b", after) or re.search(r"([A-Z])\s*$", after.strip())
        if not sec:
            raise ValueError(f"which section for '{text}'? Write e.g. '{prog} {sem.group(1)} A'")
        g = (prog, int(sem.group(1)), sec.group(1))
        if g not in groups:
            have = sorted({x[2] for x in groups if x[:2] == g[:2]})
            raise ValueError(f"{prog} semester {g[1]} has no section {g[2]}" + (f" (sections: {', '.join(have)})" if have else ""))
        return g

    def course(self, name, semester=None):
        """(program, semester, alias) for a course alias or full name."""
        names = {}
        if self.tt.problem is not None:
            for c in self.tt.problem.courses:
                names.setdefault((c.program, int(c.semester), c.alias), c.name)
        for s in self.tt.sessions:
            names.setdefault((s.program, s.semester, s.alias), s.alias)
        cands = [k for k in names if semester is None or k[1] == int(semester)]
        n = _norm(name)
        exact = [k for k in cands if _norm(k[2]) == n or _norm(names[k]) == n]
        if not exact:
            exact = [k for k in cands if n and (n in _norm(k[2]) or n in _norm(names[k]))]
        if not exact:
            labels = {f"{k[2]}": k for k in cands} | {names[k]: k for k in cands}
            close = difflib.get_close_matches(name, list(labels), n=3, cutoff=0.6)
            exact = list({labels[c] for c in close})
        exact = sorted(set(exact))
        if len(exact) > 1:          # "IC" and its section variant "IC-D" are one course
            base = [k for k in exact if all(o == k or (o[:2] == k[:2] and o[2].startswith(k[2] + "-")) for o in exact)]
            if base:
                exact = base[:1]
        if len(exact) == 1:
            return exact[0]
        if not exact:
            raise ValueError(f"unknown course '{name}'")
        raise ValueError(f"'{name}' matches several courses: " + "; ".join(f"{k[2]} (semester {k[1]})" for k in exact)
                         + ". Give the semester.")

    def teacher(self, name):
        return _best(name, self.tt.teachers(), "teacher")

    def room(self, name):
        return _best(name, self.tt.rooms(), "room")

    @staticmethod
    def _sessions(rows):
        return [s.as_dict() for s in rows]

    # ------------------------------------------------------------ tools
    def overview(self):
        tt = self.tt
        sems = {}
        for g in tt.groups():
            sems.setdefault(f"{g[0]} semester {g[1]}", []).append(g[2])
        courses = {}
        for s in tt.sessions:
            courses.setdefault(f"{s.program} semester {s.semester}", set()).add(s.alias)
        out = {"sections": sems, "courses": {k: sorted(v) for k, v in sorted(courses.items())},
               "teachers": tt.teachers(), "rooms": tt.rooms(), "classes_a_week": len(tt.sessions)}
        if tt.settings:
            out["teaching_hours"] = f"{tt.settings.start_hour:02d}:00-{tt.settings.end_hour:02d}:00"
            out["working_days"] = tt.settings.working_days
        if tt.problem is not None:
            out["room_details"] = [{"room": r.name, "type": r.type, "capacity": r.capacity,
                                    "equipment": ", ".join(sorted(r.equipment))} for r in tt.problem.rooms.values()]
        return out

    def week(self, kind, name):
        if kind == "section":
            g = self.group(name)
            return {"section": f"{g[0]} {g[1]} {g[2]}", "classes": self._sessions(self.tt.week_of(group=g))}
        if kind == "teacher":
            t = self.teacher(name)
            out = {"teacher": t, "classes": self._sessions(self.tt.week_of(teacher=t))}
            info = self.tt.problem.teachers.get(t) if self.tt.problem is not None else None
            if info is not None:
                out["unavailable"] = _fmt(info.unavailable) if info.unavailable else ""
                out["available_only"] = _fmt(info.available) if info.available else ""
            return out
        if kind == "room":
            r = self.room(name)
            return {"room": r, "classes": self._sessions(self.tt.week_of(room=r))}
        raise ValueError("kind must be section, teacher or room")

    def clashes(self, section, against_semester, against_section=None, course=None):
        g = self.group(section)
        prog = g[0]
        if course:
            course = self.course(course, against_semester)[2]
        res = self.tt.clashes(g, (prog, int(against_semester), against_section or None), course)
        return [{"against": f"{r['group'][0]} {r['group'][1]} {r['group'][2]}", "clash_count": len(r["clashes"]),
                 "clashes": r["clashes"]} for r in res if r["group"] != g]

    def enrolment(self, section, courses, drop=None):
        g = self.group(section)
        wanted = []
        for c in courses:
            if isinstance(c, dict):
                wanted.append(self.course(c.get("course", ""), c.get("semester")))
            else:
                wanted.append(self.course(c))
        own = self.tt.courses_of(g)
        dropped = [_best(d, own, "course of this section") for d in (drop or [])]
        r = self.tt.enrolment_options(g, wanted, dropped)
        r["group"] = f"{g[0]} {g[1]} {g[2]}"
        r["wanted"] = [f"{w[2]} (semester {w[1]})" for w in wanted]
        r["fits"] = r["fits"][:10]
        notes = self.section_notes(g[0])
        if notes:
            r["section_notes"] = notes
        return r

    def section_notes(self, program):
        """Sections with restricted times (Cohorts sheet), e.g. {'D': 'only Fri 14:00-18:00; Sat; Sun'}."""
        out = {}
        if self.tt.problem is None:
            return out
        for w in self.tt.problem.cohort_windows:
            if w.program in (program, "*"):
                sem = f"semester {w.semester} " if w.semester else "every semester, "
                out[f"{w.section}"] = f"{sem}section {w.section} meets only {_fmt(w.allowed)}"
        return out

    def slots(self, minutes, sections=None, teachers=None, room_kind=None, equipment=None, days=None):
        groups = [self.group(s) for s in (sections or [])]
        names = [self.teacher(t) for t in (teachers or [])]
        res = self.tt.find_slots(int(minutes), groups, names, kind=room_kind, equipment=equipment, days=days, limit=400)
        per_day = {}
        for r in res:
            r["rooms"] = r["rooms"][:5]
            per_day.setdefault(r["day"], []).append(r)
        return {"for": [f"{g[0]} {g[1]} {g[2]}" for g in groups] + names, "minutes": int(minutes),
                "total_start_times": len(res),
                "examples_per_day": {d: v[:3] for d, v in per_day.items()},
                "days_with_no_time": [d for d in (self.tt.settings.working_days if self.tt.settings else []) if d not in per_day]}

    def rooms_free(self, day, start, end, kind=None):
        return {"day": day, "from": start, "to": end, "free_rooms": self.tt.free_rooms(day, start, end, kind),
                "busiest_times_this_week": self.tt.busiest_times(3)}

    def quality(self):
        from core.progress import summarise
        if not os.path.exists(self.log_file):
            return {"error": "no run log yet"}
        p = summarise(open(self.log_file, encoding="utf-8", errors="ignore").read())
        if not p["points"]:
            return {"error": "the last run has no timetable score (it may be a room plan or relabel run)"}
        last = p["points"][-1]
        return {"penalty": last["penalty"], "proven_floor": last["floor"], "timetables_found": len(p["points"]),
                "breakdown": p["breakdown"], "notes": p["notes"],
                "meaning": {"penalty": "sum of weighted soft-rule breaches; lower is better",
                            "proven_floor": "no timetable can score lower than this",
                            "unavoidable": "part of a penalty forced by the inputs (e.g. weekend-only sections)"}}

    def propose(self, change, teacher=None, times=None, section=None, course=None, semester=None,
                class_type=None, session=None, day=None, start=None, window_start=None, window_end=None,
                reason=None):
        from core.timeparse import parse_time_spec, format_time_spec
        p = {"change": change, "reason": reason or ""}
        if change in ("teacher_unavailable", "teacher_available_only"):
            t = self.teacher(teacher)
            rules = parse_time_spec(times)
            if not rules:
                raise ValueError("give the times, e.g. 'Fri 08:00-12:00' or 'Mon; Wed'")
            col = "Unavailable" if change == "teacher_unavailable" else "Available"
            p.update(sheet="Teachers", key=t, column=col, value=format_time_spec(rules),
                     summary=f"{t}: {'cannot teach' if col == 'Unavailable' else 'teaches only'} {format_time_spec(rules)}")
        elif change == "section_allowed_times":
            g = self.group(section)
            rules = parse_time_spec(times)
            p.update(sheet="Cohorts", row=[g[0], g[1], g[2], format_time_spec(rules)],
                     summary=f"{g[0]} {g[1]} {g[2]}: classes only {format_time_spec(rules)}")
        elif change in ("fix_class", "keep_class_in_window"):
            g = self.group(section)
            c = self.course(course, semester or g[1])
            kind = "Lab" if str(class_type or "").lower().startswith("lab") else "Theory"
            dname = DAYS[[d[:3].lower() for d in DAYS].index(str(day)[:3].lower())] if day else None
            if change == "fix_class":
                if not (dname and start):
                    raise ValueError("a fixed class needs a day and a start time")
                row = [c[0], c[1], c[2], g[2], kind, session or None, "Fixed", dname, start, None, None]
                text = f"{c[2]} {kind} for {g[0]} {g[1]} {g[2]} fixed on {dname} at {start}"
            else:
                if not (window_start and window_end):
                    raise ValueError("a window needs a start and an end time")
                row = [c[0], c[1], c[2], g[2], kind, session or None, "Window", dname, None, window_start, window_end]
                text = f"{c[2]} {kind} for {g[0]} {g[1]} {g[2]} between {window_start} and {window_end}" + (f" on {dname}" if dname else "")
            p.update(sheet="TimeLocks", row=row, summary=text)
        else:
            raise ValueError("change must be teacher_unavailable, teacher_available_only, section_allowed_times, "
                             "fix_class or keep_class_in_window")
        p["id"] = len(self.proposals) + 1
        self.proposals.append(p)
        return {"proposed": p["summary"], "status": "waiting for the user to apply it with the button below the answer"}

    # ------------------------------------------------------------ dispatch
    def call(self, name, args):
        fn = {"get_overview": lambda a: self.overview(),
              "get_week": lambda a: self.week(a.get("kind"), a.get("name")),
              "find_clashes": lambda a: self.clashes(a.get("section"), a.get("against_semester"), a.get("against_section"), a.get("course")),
              "check_enrolment": lambda a: self.enrolment(a.get("section"), a.get("courses") or [], a.get("drop")),
              "find_free_slots": lambda a: self.slots(a.get("minutes", 90), a.get("sections"), a.get("teachers"),
                                                       a.get("room_kind"), a.get("equipment"), a.get("days")),
              "find_free_rooms": lambda a: self.rooms_free(a.get("day"), a.get("start"), a.get("end"), a.get("kind")),
              "get_timetable_quality": lambda a: self.quality(),
              "propose_workbook_change": lambda a: self.propose(**{k: v for k, v in a.items() if k in (
                  "change", "teacher", "times", "section", "course", "semester", "class_type", "session", "day",
                  "start", "window_start", "window_end", "reason")})}.get(name)
        if fn is None:
            return {"error": f"no tool {name}"}
        try:
            return fn(args or {})
        except Exception as e:                      # the model sees the problem and can retry
            return {"error": f"{type(e).__name__}: {e}" if not isinstance(e, ValueError) else str(e)}


def _tool(name, description, props, required=()):
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": {"type": "object", "properties": props, "required": list(required)}}}


SECTION = {"type": "string", "description": "program semester section, e.g. 'BSEE 3 A'"}
TOOLS = [
    _tool("get_overview", "Programs, semesters, sections, courses per semester, teachers, rooms with type, capacity "
          "and equipment, teaching hours and days. Call first when unsure of names.", {}),
    _tool("get_week", "All classes in the week of one section, teacher or room (day, time, course, room, teacher). "
          "For a teacher also their unavailable / only-available times.",
          {"kind": {"type": "string", "enum": ["section", "teacher", "room"]}, "name": {"type": "string"}},
          ["kind", "name"]),
    _tool("find_clashes", "Classes of a section that overlap classes of another semester's sections (or one section, or one "
          "course). Classes they attend together do not count.",
          {"section": SECTION, "against_semester": {"type": "integer"},
           "against_section": {"type": "string", "description": "one section letter; leave out for all"},
           "course": {"type": "string", "description": "only this course of the other semester"}},
          ["section", "against_semester"]),
    _tool("check_enrolment", "Can a student of a section also take other courses (e.g. repeat or elective courses from "
          "other semesters)? Returns every combination of sections that fits, what blocks each option, and which of the "
          "student's own courses to drop if nothing fits.",
          {"section": SECTION,
           "courses": {"type": "array", "items": {"type": "object", "properties": {
               "course": {"type": "string"}, "semester": {"type": "integer"}}, "required": ["course"]}},
           "drop": {"type": "array", "items": {"type": "string"}, "description": "own courses the student drops"}},
          ["section", "courses"]),
    _tool("find_free_slots", "Start times when all given sections and teachers are free and a suitable room is free, "
          "e.g. for a make-up class or a meeting.",
          {"minutes": {"type": "integer", "description": "length, e.g. 60, 90, 180"},
           "sections": {"type": "array", "items": SECTION}, "teachers": {"type": "array", "items": {"type": "string"}},
           "room_kind": {"type": "string", "enum": ["Theory", "Lab"]},
           "equipment": {"type": "array", "items": {"type": "string"}, "description": "lab equipment, e.g. it, circuits"},
           "days": {"type": "array", "items": {"type": "string"}}}, ["minutes"]),
    _tool("find_free_rooms", "Rooms not booked over a time on a day; also the busiest times of the week.",
          {"day": {"type": "string"}, "start": {"type": "string", "description": "HH:MM"},
           "end": {"type": "string", "description": "HH:MM"}, "kind": {"type": "string", "enum": ["Theory", "Lab"]}},
          ["day", "start", "end"]),
    _tool("get_timetable_quality", "Penalty of the current timetable, the proven floor (best possible) and the breakdown "
          "by soft rule, to explain how good it is and what could improve.", {}),
    _tool("propose_workbook_change", "Turn a plain-word rule into a workbook change for the user to review and apply. "
          "teacher_unavailable / teacher_available_only need teacher + times; section_allowed_times needs section + times; "
          "fix_class needs section, course, class_type, day, start; keep_class_in_window needs section, course, "
          "class_type, window_start, window_end (day optional). Times like 'Fri 08:00-12:00; Mon'.",
          {"change": {"type": "string", "enum": ["teacher_unavailable", "teacher_available_only", "section_allowed_times",
                                                 "fix_class", "keep_class_in_window"]},
           "teacher": {"type": "string"}, "times": {"type": "string"}, "section": SECTION, "course": {"type": "string"},
           "semester": {"type": "integer"}, "class_type": {"type": "string", "enum": ["Theory", "Lab"]},
           "session": {"type": "integer"}, "day": {"type": "string"}, "start": {"type": "string"},
           "window_start": {"type": "string"}, "window_end": {"type": "string"}, "reason": {"type": "string"}},
          ["change"]),
]


class AssistantError(Exception):
    pass


def _post(api_key, payload):
    r = requests.post(API_URL, headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                      json=payload, timeout=60)
    if r.status_code != 200:
        try:
            msg = r.json().get("error", {}).get("message", r.text)
        except ValueError:
            msg = r.text
        raise AssistantError(f"{r.status_code}: {msg[:300]}")
    return r.json()


def ask(history, tools, api_key, model=None, on_tool=None):
    """Runs one user turn. history: [{"role": "user"/"assistant", "content": str}].
    Returns (answer text, list of tool calls made, model used)."""
    messages = [{"role": "system", "content": SYSTEM}] + history[-12:]
    models = [model] if model else MODELS
    calls = []
    last_err = None
    for m in models:
        try:
            for _ in range(MAX_ROUNDS):
                data = _post(api_key, {"model": m, "messages": messages, "tools": TOOLS, "tool_choice": "auto",
                                       "temperature": 0.1, "max_tokens": 1500})
                msg = data["choices"][0]["message"]
                tool_calls = msg.get("tool_calls") or []
                if not tool_calls:
                    return (msg.get("content") or "").strip(), calls, m
                messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": tool_calls})
                for tc in tool_calls:
                    name = tc["function"]["name"]
                    try:
                        args = json.loads(tc["function"].get("arguments") or "{}")
                    except json.JSONDecodeError:
                        args = {}
                    result = tools.call(name, args)
                    calls.append({"tool": name, "args": args, "result": result})
                    if on_tool:
                        on_tool(name, args)
                    messages.append({"role": "tool", "tool_call_id": tc["id"],
                                     "content": json.dumps(result, default=str)[:12000]})
            return "I needed too many steps for that; please ask a narrower question.", calls, m
        except AssistantError as e:
            last_err = e
            text = str(e).lower()
            if any(k in text for k in ("model", "decommissioned", "not found", "does not exist", "404",
                                       "429", "rate limit", "rate_limit", "tokens per", "requests per", "503", "over capacity")):
                messages = [{"role": "system", "content": SYSTEM}] + history[-12:]
                calls = []
                continue
            raise
    raise AssistantError(f"no model worked: {last_err}")


def apply_proposal(p, workbook="timetable_input.xlsx"):
    """Writes one proposed change into the workbook (a dated backup is kept)."""
    import shutil
    import time
    import openpyxl
    backup = workbook.replace(".xlsx", f"_before_assistant_{time.strftime('%Y%m%d_%H%M%S')}.xlsx")
    shutil.copy(workbook, backup)
    wb = openpyxl.load_workbook(workbook)
    ws = wb[p["sheet"]]
    head = [str(c.value).strip() if c.value is not None else "" for c in ws[1]]
    if p["sheet"] == "Teachers":
        col = head.index(p["column"]) + 1
        name_col = head.index("Teacher") + 1
        for r in range(2, ws.max_row + 1):
            if str(ws.cell(r, name_col).value or "").strip() == p["key"]:
                old = str(ws.cell(r, col).value or "").strip()
                ws.cell(r, col).value = p["value"] if not old or p["column"] == "Available" else f"{old}; {p['value']}"
                break
        else:
            row = [None] * len(head)
            row[name_col - 1] = p["key"]
            row[col - 1] = p["value"]
            ws.append(row)
    else:
        last = ws.max_row
        while last > 1 and all(c.value in (None, "") for c in ws[last]):
            last -= 1
        for i, v in enumerate(p["row"]):
            ws.cell(last + 1, i + 1).value = v
    wb.save(workbook)
    return backup
