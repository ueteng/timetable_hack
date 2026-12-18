import streamlit as st
import pandas as pd
import os
import shutil
import requests
import sys
import io
import json
import subprocess
import threading
import time
import signal
import re
from core.timeparse import DAYS
import queue
import streamlit.components.v1 as components

from core.config_loader import load_config
from core.verifier import run_constraint_audit

from core import workspace

WORKBOOK_FILE = "timetable_input.xlsx"
SCHEDULER = os.path.join(workspace.ROOT, "core", "scheduler.py")


def run_precheck_ui():
    """Reads the inputs with the current settings and returns (problem, report lines)."""
    from core.settings import settings_from_config
    from core.readers.workbook import load_problem
    from core.precheck import run_precheck
    cfg = st.session_state.config
    problem = load_problem(settings_from_config(cfg))
    _, _, _, lines = run_precheck(problem)
    return problem, lines

sys.path.append(os.path.dirname(os.path.abspath(__file__)))


if "step" not in st.session_state:
    st.session_state.step = 1

DEFAULT_CONFIG = {
        "schedule_mode": "Brand New Run",
        "start_hour": 8,
        "end_hour": 17,
        "working_days": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
        "theory_3_split": [3, 3],
        "theory_2_split": [4],
        "theory_1_split": [2],
        "teacher_rest_slots": 2,
        "MAX_VIRTUAL": 5,
        "penalty_virtual_room": 10000,
        "penalty_non_working_day": 100,
        "penalty_isolated_day": 50,
        "penalty_large_gap": 20,
        "penalty_teacher_daily_limit": 100,
        "penalty_room_capacity": 10,
        "penalty_consecutive_classes": 15,
        "penalty_teacher_preference": 50,
        "penalty_stability": 5000,
        "penalty_room_under_utilization": 500,
        "GAP_THRESHOLD_SLOTS": 4,
        "solver_max_time": 300.0,
        "solver_max_minutes": 3.0,
        "solver_workers": 4
}

if "config" not in st.session_state:
    # Start from the saved config.json (if any) so settings survive a browser refresh.
    st.session_state.config = dict(DEFAULT_CONFIG)
    st.session_state.config.update(load_config())
    with open("config.json", "w", encoding="utf-8") as f:
        json.dump(st.session_state.config, f, indent=4)

if "scheduler_running" not in st.session_state:
    st.session_state.scheduler_running = False

if "scheduler_logs_raw" not in st.session_state:
    st.session_state.scheduler_logs_raw = "Idle. Press Start to run.\n"

if "execution_success" not in st.session_state:
    st.session_state.execution_success = False

if "proc" not in st.session_state:
    st.session_state.proc = None

if "log_queue" not in st.session_state:
    st.session_state.log_queue = queue.Queue()

if "audit_results" not in st.session_state:
    st.session_state.audit_results = None

def enqueue_output(out, q):
    for line in iter(out.readline, ''):
        q.put(line)
    out.close()

PAGE_DASH, PAGE_INPUTS, PAGE_RUN, PAGE_TT = "🏠 Dashboard", "📥 Inputs & settings", "🚀 Run", "📅 Timetables"
PAGE_TOOLS, PAGE_AI, PAGE_RESULTS, PAGE_HISTORY = "🧰 Toolbox", "🤖 Assistant", "✅ Results & audit", "🗂️ History"
PAGES = [PAGE_DASH, PAGE_INPUTS, PAGE_RUN, PAGE_TT, PAGE_TOOLS, PAGE_AI, PAGE_RESULTS, PAGE_HISTORY]
if st.session_state.get("page") not in PAGES:
    st.session_state.page = PAGE_DASH


def goto(target):
    st.session_state.page = target


def cached(key, paths, fn):
    """fn() is re-run only when one of the files changes (per visitor)."""
    stamp = tuple(os.path.getmtime(p) if os.path.exists(p) else 0 for p in paths)
    store = st.session_state.setdefault("_cache", {})
    if key not in store or store[key][0] != stamp:
        store[key] = (stamp, fn())
    return store[key][1]


def load_tt(path="semester_timetable.xlsx"):
    from core.toolbox import Timetable
    def make():
        try:
            return Timetable.load(path)
        except FileNotFoundError:
            return None
    return cached(f"tt:{path}", [path, WORKBOOK_FILE, "config.json"], make)


st.markdown("""
<style>
.block-container{padding-top:2.2rem}
.hero{background:linear-gradient(120deg,#1e3a8a,#4f46e5 60%,#7c3aed);color:#fff;border-radius:14px;padding:22px 26px;margin-bottom:18px}
.hero h1{color:#fff;font-size:1.9rem;margin:0 0 4px 0;padding:0}
.hero p{color:#e0e7ff;margin:0;font-size:1rem}
.card{border:1px solid rgba(128,128,128,.25);border-radius:12px;padding:14px 16px;height:100%}
.card h4{margin:0 0 6px 0;font-size:1rem}
.card p{margin:0;opacity:.8;font-size:.9rem}
.big{font-size:2.1rem;font-weight:700;line-height:1.1}
.muted{opacity:.7;font-size:.85rem}
</style>""", unsafe_allow_html=True)

with st.sidebar:
    st.markdown("## 📅 TimeTable Studio")
    st.caption("AI timetable generator & assistant")
    page = st.radio("Go to", PAGES, key="page", label_visibility="collapsed")
    st.markdown("---")
    running = st.session_state.get("scheduler_running")
    st.caption(("🟢 Solver running" if running else "⚪ Solver idle") + f" · workspace `{st.session_state.get('ws_id', '')}`")
    st.caption("Your own copy: inputs, runs and results here are private to this browser tab "
               "(bookmark the address to come back).")


# --- DASHBOARD ---
if page == PAGE_DASH:
    st.markdown('<div class="hero"><h1>TimeTable Studio</h1><p>Clash-free university timetables in minutes, '
                'the fewest rooms you really need, and an AI coordinator that answers the everyday questions.</p></div>',
                unsafe_allow_html=True)

    def _inputs_summary():
        from core.settings import settings_from_config
        from core.readers.workbook import load_problem
        from core.events import build_events
        p = load_problem(settings_from_config(st.session_state.config))
        return {"programs": sorted({c.program for c in p.courses}), "semesters": len({(c.program, c.semester) for c in p.courses}),
                "sections": len({(c.program, c.semester, s) for c in p.courses for s in c.sections}),
                "courses": len({(c.program, c.semester, c.alias) for c in p.courses}), "sessions": len(build_events(p)),
                "teachers": len(p.teachers), "rooms": len(p.rooms),
                "labs": sum(1 for r in p.rooms.values() if r.type.lower() == "lab"), "errors": len(p.issues.errors)}

    def _penalty():
        import re as _re
        if not os.path.exists("log.txt"):
            return None
        last = None
        for line in open("log.txt", encoding="utf-8", errors="ignore"):
            m = _re.search(r"Total penalty: (\d+) \| proven floor: (\d+)", line)
            if m:
                last = (int(m.group(1)), int(m.group(2)))
        return last

    def _plan():
        f = os.path.join("room_planning", "room_plan.xlsx")
        if not os.path.exists(f):
            return None
        df = pd.read_excel(f, sheet_name="Room plan")
        total = df[df["Kind"] == "Total"]["Rooms needed"]
        have = pd.to_numeric(df["Have now"], errors="coerce").sum()
        proven = df[df["Kind"] == "Proven minimum"]["Equipment"]
        return {"needed": int(total.iloc[0]) if len(total) else None, "have": int(have),
                "proven": bool(len(proven)) and str(proven.iloc[0]).lower() == "yes"}

    if not os.path.exists(WORKBOOK_FILE):
        st.warning("No input workbook yet: upload one on the Inputs page.")
    else:
        info = cached("dash_inputs", [WORKBOOK_FILE, "config.json"], _inputs_summary)
        st.markdown(f"#### 📚 {', '.join(info['programs'])}: the curriculum to schedule")
        c = st.columns(6)
        for col, (label, val) in zip(c, [("Semesters", info["semesters"]), ("Sections", info["sections"]),
                                         ("Courses", info["courses"]), ("Classes a week", info["sessions"]),
                                         ("Teachers", info["teachers"]), (f"Rooms ({info['labs']} labs)", info["rooms"])]):
            col.metric(label, val)
        if info["errors"]:
            st.error(f"The workbook has {info['errors']} error(s): see the pre-check on the Inputs page.")

    st.markdown("#### 📅 Current timetable")
    tt = load_tt()
    if tt is None:
        st.info("No timetable yet. Go to **Run** to build one.")
    else:
        audit = cached("dash_audit", ["semester_timetable.xlsx", WORKBOOK_FILE, "config.json"], run_constraint_audit)
        pen = _penalty()
        m = audit.get("soft_metrics", {})
        when = time.strftime("%d %b %Y, %H:%M", time.localtime(os.path.getmtime("semester_timetable.xlsx")))
        try:                                   # the run's own time (copies change the file time)
            from core.rerun import list_runs
            built = [r for r in list_runs() if r.get("mode") != "Room Planning" and r.get("has_timetable")]
            if built:
                when = built[0]["time"] + (f" ({built[0]['label']})" if built[0].get("label") else "")
        except Exception:
            pass
        c = st.columns(5)
        c[0].metric("Clashes", "0 ✅" if audit.get("passed_hard") else f"{len(audit.get('hard_violations', []))} ❌",
                    help="Hard rules checked by an independent audit: no teacher, room or section double-booked, every rule kept")
        c[1].metric("Classes placed", f"{len(tt.sessions)}")
        rooms_used = len({s.room for s in tt.sessions if s.room and not s.room.startswith("⚠")})
        c[2].metric("Rooms used", f"{rooms_used}", help="Rooms with at least one class")
        if pen:
            gap = pen[0] - pen[1]
            c[3].metric("Penalty", f"{pen[0]:,}", delta=f"+{gap:,} vs best possible" if gap else "best possible",
                        delta_color="inverse" if gap else "off", help="Lower is better. The proven floor is the best any timetable could do.")
        c[4].metric("1-class days", m.get("isolated_day_instances", 0), help="Days a section comes in for one class only")
        st.caption(f"Last built {when}. Weekend classes: {m.get('non_working_day_sessions', 0)} (weekend sections) · "
                   f"large gaps: {m.get('large_gap_instances', 0)} · extra rooms needed: {m.get('virtual_rooms_count', 0)}")
        b = st.columns(3)
        b[0].button("📅 View timetables", on_click=goto, args=(PAGE_TT,), use_container_width=True)
        b[1].button("🧰 Coordinator toolbox", on_click=goto, args=(PAGE_TOOLS,), use_container_width=True)
        b[2].button("🤖 Ask the assistant", on_click=goto, args=(PAGE_AI,), use_container_width=True)

    plan = cached("dash_plan", [os.path.join("room_planning", "room_plan.xlsx")], _plan)
    if plan and plan["needed"]:
        st.markdown("#### 🏗️ Room planning")
        c = st.columns([1, 1, 2])
        c[0].metric("Rooms really needed", plan["needed"], delta=f"{plan['needed'] - plan['have']} vs today", delta_color="inverse")
        c[1].metric("Rooms listed today", plan["have"])
        c[2].markdown(f"<div class='card'><h4>{'Proven minimum ✅' if plan['proven'] else 'Best found so far'}</h4>"
                      f"<p>The whole curriculum fits in <b>{plan['needed']}</b> rooms and labs of the right kinds "
                      f"instead of {plan['have']}. Details on <b>Results &amp; audit</b>.</p></div>", unsafe_allow_html=True)

    st.markdown("#### 🧭 How it works")
    steps = [("1 · Inputs", "One Excel workbook: rooms, curriculum, teachers and rules. Download the example or a blank template."),
             ("2 · Run", "The optimiser (Google OR-Tools CP-SAT) places every class with no clashes, then keeps improving quality."),
             ("3 · Timetables", "Week grids for every section, teacher and room; Excel and HTML downloads."),
             ("4 · Toolbox & assistant", "Clashes, enrolment options, free slots and rooms — or just ask in plain words.")]
    c = st.columns(4)
    for col, (h, p) in zip(c, steps):
        col.markdown(f"<div class='card'><h4>{h}</h4><p>{p}</p></div>", unsafe_allow_html=True)

# --- INPUTS & SETTINGS ---
elif page == PAGE_INPUTS:
    st.subheader("📥 Inputs & settings")
    st.write("Upload the input workbook and configure operational hours, working days, credit mappings, teacher rest rules, and solver settings.")

    wcol1, wcol2 = st.columns([2, 1])
    with wcol1:
        wb_upload = st.file_uploader("Timetable input workbook (.xlsx)", type=["xlsx"], key="wb_up")
        if wb_upload:
            with open(WORKBOOK_FILE, "wb") as f:
                f.write(wb_upload.getvalue())
            st.success(f"Loaded & saved as {WORKBOOK_FILE}: {wb_upload.name}")
        if os.path.exists(WORKBOOK_FILE):
            try:
                sheets = pd.read_excel(WORKBOOK_FILE, sheet_name=None)
                sel = st.selectbox("Preview sheet", list(sheets), key="wb_sheet")
                st.dataframe(sheets[sel].head(15), use_container_width=True)
            except Exception as e:
                st.error(f"Error reading {WORKBOOK_FILE}: {e}")
    with wcol2:
        st.markdown("##### Get a workbook")
        if st.button("📄 Blank template", use_container_width=True):
            from core.workbook_writer import write_blank
            import tempfile
            tmp = os.path.join(tempfile.mkdtemp(), "timetable_input_blank.xlsx")
            write_blank(tmp)
            st.session_state.blank_bytes = open(tmp, "rb").read()
        if st.session_state.get("blank_bytes"):
            st.download_button("📥 Download blank template", st.session_state.blank_bytes,
                               file_name="timetable_input_blank.xlsx", use_container_width=True)
        if os.path.exists(WORKBOOK_FILE):
            with open(WORKBOOK_FILE, "rb") as f:
                st.download_button("📥 Workbook in use", f.read(), file_name=WORKBOOK_FILE,
                                   use_container_width=True, key="dl_wb_in_use",
                                   help="The workbook this workspace uses now (the made-up BSEE example unless you uploaded your own).")
        if st.button("↩️ Start over with the example", use_container_width=True,
                     disabled=bool(st.session_state.get("scheduler_running")),
                     help="Replaces this workspace's workbook, settings and results with the example and its ready results."):
            for name in os.listdir("."):
                if os.path.isdir(name):
                    shutil.rmtree(name, ignore_errors=True)
                else:
                    os.remove(name)
            workspace.reset(os.getcwd())
            for k in ["config", "_cache", "audit_results", "precheck"]:
                st.session_state.pop(k, None)
            st.rerun()

    st.markdown("### 🔍 Pre-check")
    st.write("Reads the inputs with the saved settings and lists every unknown teacher, room or course, bad time, impossible lock, and workload problem, before you run the solver. (It also runs automatically at the start of every run.)")
    if st.button("🔍 Run pre-check", use_container_width=True):
        with st.spinner("Checking inputs..."):
            try:
                problem, report = run_precheck_ui()
                st.session_state.precheck = (len(problem.issues.errors), len(problem.issues.warnings), report)
            except Exception as e:
                st.session_state.precheck = (1, 0, [f"Pre-check crashed: {e}"])
    if st.session_state.get("precheck"):
        n_err, n_warn, report = st.session_state.precheck
        if n_err:
            st.error(f"{n_err} error(s) must be fixed before solving; {n_warn} warning(s).")
        elif n_warn:
            st.warning(f"No errors; {n_warn} warning(s) worth checking.")
        else:
            st.success("No errors or warnings.")
        st.code("\n".join(report), language=None)
        st.download_button("📥 Download pre-check report", "\n".join(report), file_name="precheck_report.txt")

    st.markdown("---")
    st.markdown("### 🎓 Program Structure & Operational Configuration")
    st.write("Organize your operational hours, schedule mode, credit mappings, and advanced penalty weights below.")
    
    cfg_tab1 = st.container()
    with st.expander("⚙️ Advanced settings: session lengths, rest rules, penalty weights, solver limits"):
        cfg_tab2, cfg_tab3 = st.tabs(["⏱️ Session lengths & rest", "⚖️ Penalties & solver"])

    with cfg_tab1:
        prg_c1, prg_c2 = st.columns(2)
        with prg_c1:
            sched_mode_options = ["Room Planning", "Brand New Run", "Re-run (Minimize Changes / Stable Update)", "Relabelling Mode"]
            current_sched_mode = st.session_state.config.get("schedule_mode", "Brand New Run")
            if current_sched_mode not in sched_mode_options:
                current_sched_mode = "Brand New Run"
            sched_mode = st.selectbox(
                "Schedule Generation Mode",
                sched_mode_options,
                index=sched_mode_options.index(current_sched_mode),
                key="cfg_sched_mode",
                help="'Room Planning' finds the fewest classrooms and labs of each kind the curriculum needs, without using the real rooms (results in the room_planning folder; the real timetable files are not touched). "
                     "'Brand New Run' builds a timetable in the real rooms. 'Re-run' loads the existing semester_timetable.xlsx and keeps the previous schedule as intact as possible. "
                     "'Relabelling Mode' updates teacher names without running the solver."
            )
            planning_spare = bool(st.session_state.config.get("planning_spare_check", False))
            if sched_mode == "Room Planning":
                planning_spare = st.checkbox(
                    "Also show what one spare room of each kind would improve",
                    value=planning_spare, key="cfg_planning_spare",
                    help="Adds a third stage: the same timetable with one extra room of each kind used, to compare quality. "
                         "The solver time is then shared between three stages instead of two.")
                st.caption("Room Planning ignores the real rooms, room lists on Curriculum rows, room capacities, "
                           "virtual-room and room penalties. Lab kinds come from the LabKinds sheet if it has rows, "
                           "otherwise from the labs in the Rooms sheet.")
            rerun_baseline = st.session_state.config.get("rerun_baseline", "")
            rerun_keep = bool(st.session_state.config.get("rerun_keep", False))
            if sched_mode.startswith("Re-run"):
                from core.rerun import list_runs, describe_run
                runs = [r for r in list_runs() if r["has_timetable"] and r["mode"] != "Room Planning"]
                choices = [""] + [r["folder"] for r in runs]
                names = {"": "Current semester_timetable.xlsx (the last run)"}
                names.update({r["folder"]: describe_run(r) for r in runs})
                if rerun_baseline not in choices:
                    rerun_baseline = ""
                rerun_baseline = st.selectbox("Stay close to", choices, index=choices.index(rerun_baseline),
                                              format_func=lambda f: names[f], key="cfg_rerun_baseline",
                                              help="The timetable this Re-run keeps as intact as possible. Label a run "
                                                   "(e.g. 'Published v1.9') on the History page to find it here.")
                rerun_keep = st.checkbox("Keep what still fits (sessions whose time and room are still allowed do not move)",
                                         value=rerun_keep, key="cfg_rerun_keep",
                                         help="Unticked: every change is only penalised, so the solver may move things if "
                                              "that scores better. Ticked: only sessions that no longer fit (or clash "
                                              "with a kept one) may move; the log lists them and why.")
            start_h = st.number_input("Start Hour (24h format)", min_value=6, max_value=20, value=int(st.session_state.config.get("start_hour", 8)), step=1, key="cfg_start_h")
            end_h = st.number_input("End Hour (24h format)", min_value=8, max_value=23, value=int(st.session_state.config.get("end_hour", 17)), step=1, key="cfg_end_h")
            
        with prg_c2:
            all_days_list = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
            default_working = st.session_state.config.get("working_days", ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"])
            working_days_sel = st.multiselect("Working Days for this Program", all_days_list, default=default_working, key="cfg_working_days")

    with cfg_tab2:
        st.write("Define how weekly credit hours are split into individual class sessions (e.g. entering `3, 3` for a 3-credit course means two 90-minute lectures per week).")
        t3_split_str = st.text_input("3-Credit Course Session Breakdown (duration in 30-min slots per session, comma-separated)", value=", ".join(map(str, st.session_state.config.get("theory_3_split", [3, 3]))), key="cfg_t3")
        t2_split_str = st.text_input("2-Credit Course Session Breakdown (duration in 30-min slots per session, comma-separated)", value=", ".join(map(str, st.session_state.config.get("theory_2_split", [4]))), key="cfg_t2")
        t1_split_str = st.text_input("1-Credit Course Session Breakdown (duration in 30-min slots per session, comma-separated)", value=", ".join(map(str, st.session_state.config.get("theory_1_split", [2]))), key="cfg_t1")
        teacher_rest = st.number_input("Teacher Rest Buffer Between Consecutive Classes (in 30-min slots)", min_value=0, max_value=6, value=int(st.session_state.config.get("teacher_rest_slots", 2)), step=1, key="cfg_teacher_rest")

    with cfg_tab3:
        st.write("Tune optimization penalties for soft constraints and resource allocation limits.")
        cp_c1, cp_c2, cp_c3 = st.columns(3)
        with cp_c1:
            max_virt = st.number_input("Max Virtual Rooms Allowed", min_value=0, max_value=20, value=st.session_state.config["MAX_VIRTUAL"], step=1, key="cfg_max_virt")
            pen_virt = st.number_input("Virtual Room Penalty", min_value=0, value=st.session_state.config["penalty_virtual_room"], step=100, key="cfg_pen_virt")
            pen_nwd = st.number_input("Non-Working Day Penalty", min_value=0, value=st.session_state.config.get("penalty_non_working_day", 100), step=10, key="cfg_pen_nwd")
            pen_tdl = st.number_input("Teacher Daily Limit Penalty", min_value=0, value=st.session_state.config.get("penalty_teacher_daily_limit", 100), step=10, key="cfg_pen_tdl")
        with cp_c2:
            pen_iso = st.number_input("Isolated Day Penalty", min_value=0, value=st.session_state.config["penalty_isolated_day"], step=10, key="cfg_pen_iso")
            pen_gap = st.number_input("Large Gap Penalty", min_value=0, value=st.session_state.config["penalty_large_gap"], step=5, key="cfg_pen_gap")
            gap_slots = st.number_input("Maximum Acceptable Free Gap Between Classes (in 30-min slots)", min_value=1, max_value=12, value=st.session_state.config["GAP_THRESHOLD_SLOTS"], step=1, key="cfg_gap_slots")
            pen_rc = st.number_input("Room Capacity Utilization Penalty", min_value=0, value=st.session_state.config.get("penalty_room_capacity", 10), step=5, key="cfg_pen_rc")
        with cp_c3:
            solver_max_min = st.number_input("Real-time limit (minutes, 0 = none)", min_value=0.0, max_value=1440.0, value=float(st.session_state.config.get("solver_max_minutes", 0.0)), step=5.0, key="cfg_solver_min", help="The run stops after this many minutes and saves the best timetable found. 0 = run until the effort limit or until you press Stop & Save.")
            solver_workers = st.number_input("Solver workers (CPU cores to use, 0 = all)", min_value=0, max_value=64, value=int(st.session_state.config.get("solver_workers", 4)), step=1, key="cfg_solver_workers", help="Fewer workers are gentler on shared hosting; more find better timetables faster on a strong machine.")
            solver_time = st.number_input("Solver effort limit (CP-SAT units, not seconds)", min_value=10.0, max_value=3600.0, value=float(st.session_state.config["solver_max_time"]), step=30.0, key="cfg_solver_time")
            pen_cc = st.number_input("Consecutive Classes Fatigue Penalty", min_value=0, value=st.session_state.config.get("penalty_consecutive_classes", 15), step=5, key="cfg_pen_cc")
            pen_tp = st.number_input("Teacher Preference Penalty", min_value=0, value=st.session_state.config.get("penalty_teacher_preference", 50), step=10, key="cfg_pen_tp")
            pen_stab = st.number_input("Stability Penalty (Re-run deviation weight)", min_value=0, value=st.session_state.config.get("penalty_stability", 5000), step=100, key="cfg_pen_stab")
            pen_uu = st.number_input("Room Under-Utilization Penalty (per empty slot)", min_value=0, value=int(st.session_state.config.get("penalty_room_under_utilization", 500)), step=50, key="cfg_pen_uu")
            
    st.markdown("<br>", unsafe_allow_html=True)
    if st.button("💾 Save Configuration", use_container_width=True, type="primary"):
        try:
            parsed_t3 = [int(x.strip()) for x in t3_split_str.split(",") if x.strip().isdigit()]
            if not parsed_t3:
                parsed_t3 = [3, 3]
        except Exception:
            parsed_t3 = [3, 3]

        try:
            parsed_t2 = [int(x.strip()) for x in t2_split_str.split(",") if x.strip().isdigit()]
            if not parsed_t2:
                parsed_t2 = [4]
        except Exception:
            parsed_t2 = [4]

        parsed_t1 = [int(x.strip()) for x in t1_split_str.split(",") if x.strip().isdigit()] or [2]
        st.session_state.config = {
            "schedule_mode": sched_mode,
            "start_hour": int(start_h),
            "end_hour": int(end_h),
            "working_days": working_days_sel if working_days_sel else ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
            "theory_3_split": parsed_t3,
            "theory_2_split": parsed_t2,
            "theory_1_split": parsed_t1,
            "teacher_rest_slots": int(teacher_rest),
            "MAX_VIRTUAL": int(max_virt),
            "penalty_virtual_room": int(pen_virt),
            "penalty_non_working_day": int(pen_nwd),
            "penalty_isolated_day": int(pen_iso),
            "penalty_large_gap": int(pen_gap),
            "penalty_teacher_daily_limit": int(pen_tdl),
            "penalty_room_capacity": int(pen_rc),
            "penalty_consecutive_classes": int(pen_cc),
            "penalty_teacher_preference": int(pen_tp),
            "penalty_stability": int(pen_stab),
            "penalty_room_under_utilization": int(pen_uu),
            "GAP_THRESHOLD_SLOTS": int(gap_slots),
            "solver_max_time": float(solver_time),
            "solver_max_minutes": float(solver_max_min),
            "solver_workers": int(solver_workers),
            "planning_spare_check": bool(planning_spare),
            "rerun_baseline": rerun_baseline,
            "rerun_keep": bool(rerun_keep)
        }
        with open("config.json", "w", encoding="utf-8") as f:
            json.dump(st.session_state.config, f, indent=4)
        st.success("Configuration saved successfully to config.json!")

# --- STEP 2: RUN SCHEDULER ---
elif page == PAGE_RUN:
    st.subheader("🚀 Run the optimiser")
    st.write("Builds a complete, clash-free timetable first, then keeps improving it. Every timetable shown is usable; "
             "stop whenever it is good enough.")
    RUN_MODES = {"Brand New Run": "📅 New timetable in the real rooms",
                 "Room Planning": "🏗️ Room planning: fewest rooms of each kind",
                 "Re-run (Minimize Changes / Stable Update)": "🔁 Re-run: change as little as possible",
                 "Relabelling Mode": "🏷️ Relabel teachers only (no solving)"}
    cur_mode = st.session_state.config.get("schedule_mode", "Brand New Run")
    if cur_mode not in RUN_MODES:
        cur_mode = "Brand New Run"
    q1, q2, q3 = st.columns([2, 1, 1])
    new_mode = q1.selectbox("What to do", list(RUN_MODES), index=list(RUN_MODES).index(cur_mode), format_func=RUN_MODES.get,
                            key="run_mode", disabled=st.session_state.scheduler_running)
    new_min = q2.number_input("Time limit (minutes)", min_value=0.5, max_value=60.0, step=0.5,
                              value=float(st.session_state.config.get("solver_max_minutes", 3.0) or 3.0),
                              key="run_minutes", disabled=st.session_state.scheduler_running)
    q3.caption(f"Solver workers: {st.session_state.config.get('solver_workers', 4) or 'all'}  \n"
               "More options under Inputs → Advanced settings.")
    if new_mode != cur_mode or float(new_min) != float(st.session_state.config.get("solver_max_minutes", 0) or 0):
        st.session_state.config["schedule_mode"] = new_mode
        st.session_state.config["solver_max_minutes"] = float(new_min)
        with open("config.json", "w", encoding="utf-8") as f:
            json.dump(st.session_state.config, f, indent=4)
    
    missing_files = [] if os.path.exists(WORKBOOK_FILE) else ["Timetable input workbook"]
    
    if missing_files:
        st.error(f"Missing required file(s): {', '.join(missing_files)}. Please upload them on the Inputs page.")
    else:
        col_ctrl1, col_ctrl2 = st.columns([1, 1])
        
        with col_ctrl1:
            start_btn = st.button("🚀 Start", type="primary", disabled=st.session_state.scheduler_running, use_container_width=True)
        with col_ctrl2:
            stop_btn = st.button("⏹️ Stop & Save", type="secondary", disabled=not st.session_state.scheduler_running, use_container_width=True)
            
        if start_btn:
            while not st.session_state.log_queue.empty():
                try:
                    st.session_state.log_queue.get_nowait()
                except queue.Empty:
                    break
            
            init_msg = f"[INFO] Spawning core/scheduler.py process for [{st.session_state.config.get('program_type', 'Regular Program')}] in [{st.session_state.config.get('schedule_mode', 'Brand New Run')}] mode...\n"
            st.session_state.scheduler_logs_raw = init_msg
            st.session_state.scheduler_running = True
            st.session_state.execution_success = False
            st.session_state.run_started = time.time()
            
            try:
                if os.name == 'nt':
                    st.session_state.proc = subprocess.Popen(
                        [sys.executable, SCHEDULER],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        bufsize=1,
                        cwd=os.getcwd(),
                        env=dict(os.environ, PYTHONUNBUFFERED="1"),
                        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP
                    )
                else:
                    st.session_state.proc = subprocess.Popen(
                        [sys.executable, SCHEDULER],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        bufsize=1,
                        cwd=os.getcwd(),
                        env=dict(os.environ, PYTHONUNBUFFERED="1"),
                        preexec_fn=os.setsid
                    )
                
                t = threading.Thread(target=enqueue_output, args=(st.session_state.proc.stdout, st.session_state.log_queue))
                t.daemon = True
                t.start()
            except Exception as e:
                err_msg = f"\n[ERROR] Failed to start scheduler process: {e}\n"
                st.session_state.scheduler_logs_raw += err_msg
                st.session_state.scheduler_running = False
            
            st.rerun()
            
        if stop_btn and st.session_state.proc:
            try:
                if os.name == 'nt':
                    import ctypes
                    try:
                        ctypes.windll.kernel32.GenerateConsoleCtrlEvent(0, st.session_state.proc.pid)
                    except Exception:
                        st.session_state.proc.send_signal(signal.CTRL_C_EVENT)
                else:
                    os.killpg(os.getpgid(st.session_state.proc.pid), signal.SIGINT)
                
                st.session_state.proc.wait(timeout=5)
            except Exception:
                try:
                    st.session_state.proc.terminate()
                except Exception:
                    pass
            
            st.session_state.scheduler_running = False
            st.session_state.execution_success = True
            timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
            stop_msg = f"[INFO] Simulated Ctrl+C sent to scheduler at {timestamp}. Best solution captured and output files saved locally.\n"
            st.session_state.scheduler_logs_raw += stop_msg
            st.rerun()

        while not st.session_state.log_queue.empty():
            try:
                line = st.session_state.log_queue.get_nowait()
                if line:
                    st.session_state.scheduler_logs_raw += line
            except queue.Empty:
                break

        if st.session_state.scheduler_running and st.session_state.proc:
            retcode = st.session_state.proc.poll()
            if retcode is not None:
                st.session_state.scheduler_running = False
                st.session_state.execution_success = True
                exit_msg = f"[INFO] Scheduler process exited with code {retcode}.\n"
                st.session_state.scheduler_logs_raw += exit_msg
                st.session_state.pop("_cache", None)      # new results: refresh the dashboard and views
                st.rerun()

        from core.progress import summarise
        import html as _html
        prog = summarise(st.session_state.scheduler_logs_raw)
        running = st.session_state.scheduler_running
        elapsed = time.time() - st.session_state.get("run_started", time.time()) if running else None

        if running:
            st.info(f"⏳ **{prog['phase']}** · {elapsed:.0f} s so far. Press **Stop & Save** whenever the result is good enough.")
        elif prog["error"] and not prog["points"] and not prog["rooms"]:
            st.error(f"❌ {prog['error']}")
        elif prog["finished"] or st.session_state.execution_success:
            st.success("🏁 Finished. See **Timetables**, **Results & audit** and the **Dashboard**."
                       + (f" Saved as `{prog['saved']}`." if prog["saved"] else ""))
        else:
            st.caption("Idle. The demo results are already loaded; press Start to build a new timetable live.")

        if prog["points"]:
            last = prog["points"][-1]
            gap = last["penalty"] - last["floor"]
            c = st.columns(4)
            c[0].metric("Timetables found", len(prog["points"]),
                        help="Each one is complete and clash-free; each is better than the one before.")
            c[1].metric("First timetable after", f"{prog['first_after'] or prog['points'][0]['seconds']} s")
            c[2].metric("Penalty now", f"{last['penalty']:,}", help="Lower is better.")
            c[3].metric("Room to improve", f"{gap:,}" if gap else "none 🎯",
                        help="Penalty now minus the proven floor: no timetable can score below the floor.")
            chart = pd.DataFrame(prog["points"]).set_index("seconds")[["penalty", "floor"]]
            chart.columns = ["Penalty of the best timetable", "Proven floor (best possible)"]
            st.line_chart(chart, height=260, x_label="seconds", y_label="penalty")
            if prog["breakdown"]:
                bd = pd.DataFrame(prog["breakdown"])
                bd = bd[bd["Count"] > 0].copy()
                if not bd.empty:
                    bd["Note"] = bd["Unavoidable"].apply(lambda u: f"{int(u)} unavoidable" if pd.notna(u) and u else "")
                    st.markdown("**Where the penalty comes from now**")
                    st.dataframe(bd[["Penalty", "Count", "Weight", "Points", "Note"]], hide_index=True, use_container_width=True)
            for note in prog["notes"]:
                st.caption("ℹ️ " + note)
        elif prog["rooms"] or prog["quality"]:
            c = st.columns(3)
            if prog["rooms"]:
                c[0].metric("Fewest rooms found", prog["rooms"][-1]["rooms"], help="Stage 1: theory rooms and labs of every kind together.")
                c[1].metric("Room solutions", len(prog["rooms"]))
            if prog["quality"]:
                c[2].metric("Timetable penalty with those rooms", f"{prog['quality'][-1]['penalty']:,}")
            if len(prog["rooms"]) > 1:
                st.line_chart(pd.DataFrame(prog["rooms"]).set_index("solution")[["rooms"]], height=200, x_label="solution", y_label="rooms")
            if len(prog["quality"]) > 1:
                st.line_chart(pd.DataFrame(prog["quality"]).set_index("solution")[["penalty"]], height=200, x_label="solution", y_label="penalty")

        with st.expander("🖥️ Full solver log", expanded=False):
            log_html = f"""<!DOCTYPE html><html><head><style>
            body{{background:#0e1117;color:#e6edf3;font-family:'Source Code Pro',Consolas,Monaco,monospace;font-size:12px;margin:0;padding:12px}}
            pre{{margin:0;white-space:pre-wrap;word-wrap:break-word}}</style></head>
            <body><pre>{_html.escape(st.session_state.scheduler_logs_raw)}</pre>
            <script>window.scrollTo(0,document.body.scrollHeight);setTimeout(()=>window.scrollTo(0,document.body.scrollHeight),50);</script>
            </body></html>"""
            components.html(log_html, height=420, scrolling=True)

        if st.session_state.scheduler_running:
            workspace.pause(1.0)
            st.rerun()

# --- STEP 3: EXPORT RESULTS & VERIFY ---
elif page == PAGE_RESULTS:
    st.subheader("✅ Results & audit")

    plan_file = os.path.join("room_planning", "room_plan.xlsx")
    if os.path.exists(plan_file) or st.session_state.config.get("schedule_mode") == "Room Planning":
        st.markdown("### 🏗️ Room Plan")
        if os.path.exists(plan_file):
            st.caption(f"From the last Room Planning run ({time.strftime('%d %b %Y %H:%M', time.localtime(os.path.getmtime(plan_file)))}). "
                       "'At least' is the minimum from hours alone; 'Have now' is today's rooms of that kind, for comparison.")
            raw = pd.read_excel(plan_file, sheet_name="Room plan")
            blank = raw.index[raw["Kind"].isna()]
            cut = blank[0] if len(blank) else len(raw)
            plan_df = raw.iloc[:cut].copy()
            for col in ["Rooms needed", "At least (hours alone)", "Have now", "Sessions"]:
                if col in plan_df:
                    plan_df[col] = pd.to_numeric(plan_df[col], errors="coerce").round().astype("Int64")
            st.dataframe(plan_df, use_container_width=True, hide_index=True)
            for _, info in raw.iloc[cut + 1:].iterrows():
                if pd.notna(info.iloc[0]):
                    st.markdown(f"**{info.iloc[0]}:** {info.iloc[1]}")
            items_df = pd.read_excel(plan_file, sheet_name="Per equipment item")
            if not items_df.empty:
                st.markdown("**Per equipment item** (planned labs that have it)")
                st.dataframe(items_df, use_container_width=True, hide_index=True)
            plan_cols = st.columns(4)
            for col, (fname, label) in zip(plan_cols, [("room_plan.xlsx", "📥 Room Plan (.xlsx)"),
                                                        ("semester_timetable.xlsx", "📥 Planned Timetable (.xlsx)"),
                                                        ("Master_Timeline_Schedule.xlsx", "📥 Planned Master (.xlsx)"),
                                                        ("interactive_timetable.html", "📥 Planned Interactive (.html)")]):
                path = os.path.join("room_planning", fname)
                if os.path.exists(path):
                    with col, open(path, "rb") as f:
                        st.download_button(label, f.read(), file_name=f"planned_{fname}" if fname != "room_plan.xlsx" else fname,
                                           use_container_width=True, key=f"plan_dl_{fname}")
        else:
            st.info("No room plan yet: choose 'Room Planning' on the Inputs page, then Run.")
        st.markdown("---")
        st.markdown("### Files from the last timetable run (real rooms)")

    if st.session_state.config.get("schedule_mode") == "Relabelling Mode":
        st.markdown("### 🔄 New teacher names")
        from core.relabel import copy_new_teachers, pending_updates
        from core.settings import settings_from_config
        from core.readers.workbook import load_problem as _load_problem
        pending = pending_updates(_load_problem(settings_from_config(st.session_state.config))) if os.path.exists(WORKBOOK_FILE) else {}
        if pending:
            st.write("The relabelled timetable uses these names, but the workbook still has them in the "
                     "*New Theory/Lab Teacher* columns. When the change is final, copy them into *Theory Teacher* / "
                     "*Lab Teacher* so the next solve uses them. The Run log says whether the new teachers clash.")
            st.dataframe(pd.DataFrame([{"Program": k[0], "Semester": k[1], "Course": k[2], "Section": k[3],
                                        "Type": k[4], "New teacher(s)": v} for k, v in pending.items()]),
                         use_container_width=True, hide_index=True)
            if st.button("✍️ Copy new names into the Theory/Lab Teacher columns", type="primary", use_container_width=True):
                done = copy_new_teachers(WORKBOOK_FILE)
                st.success(f"{len(done)} cell(s) updated in {WORKBOOK_FILE} (a dated copy of the old workbook was kept). "
                           "Download it below and replace your own copy of the workbook.")
        else:
            st.info("No names waiting in the New Theory/Lab Teacher columns.")
        if os.path.exists(WORKBOOK_FILE):
            with open(WORKBOOK_FILE, "rb") as f:
                st.download_button("📥 Input workbook (as it is now)", f.read(), file_name=WORKBOOK_FILE,
                                   use_container_width=True, key="dl_workbook_relabel")
        st.markdown("---")
    st.write("Export your master timetable schedule, semester timetables, interactive HTML dashboard, execution logs, and run a post-generation constraint audit via `verifier.py`.")
    
    col_dl1, col_dl2, col_dl3, col_dl4 = st.columns(4)
    
    with col_dl1:
        if os.path.exists("Master_Timeline_Schedule.xlsx"):
            with open("Master_Timeline_Schedule.xlsx", "rb") as f:
                st.download_button(
                    label="📥 Master Timetable (.xlsx)",
                    data=f.read(),
                    file_name="Master_Timeline_Schedule.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    use_container_width=True
                )
        else:
            st.info("Master Timetable not found yet.")

    with col_dl2:
        semester_file = None
        for candidate in ["semester_timetable.xlsx", "Semester_Timetable.xlsx", "Semester_Timeline_Schedule.xlsx"]:
            if os.path.exists(candidate):
                semester_file = candidate
                break
        
        if semester_file:
            with open(semester_file, "rb") as f:
                st.download_button(
                    label="📥 Semester Timetable (.xlsx)",
                    data=f.read(),
                    file_name=semester_file,
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    use_container_width=True
                )
        else:
            other_excels = [f for f in os.listdir('.') if f.endswith('.xlsx') and f not in ["Master_Timeline_Schedule.xlsx", WORKBOOK_FILE]]
            if other_excels:
                sem_target = other_excels[0]
                with open(sem_target, "rb") as f:
                    st.download_button(
                        label="📥 Semester Timetable (.xlsx)",
                        data=f.read(),
                        file_name=sem_target,
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        use_container_width=True
                    )
            else:
                st.info("Semester Timetable not found yet.")

    with col_dl3:
        if os.path.exists("interactive_timetable.html"):
            with open("interactive_timetable.html", "rb") as f:
                st.download_button(
                    label="📥 Interactive HTML (.html)",
                    data=f.read(),
                    file_name="interactive_timetable.html",
                    mime="text/html",
                    use_container_width=True
                )
        else:
            st.info("Interactive HTML not found yet.")

    with col_dl4:
        if os.path.exists("log.txt"):
            with open("log.txt", "rb") as f:
                st.download_button(
                    label="📥 Log File (.txt)",
                    data=f.read(),
                    file_name="log.txt",
                    mime="text/plain",
                    use_container_width=True
                )
        else:
            st.info("Log file not found yet.")

    st.markdown("---")
    st.markdown("### 🔍 Post-Generation Constraint Verifier Audit")
    st.write("Run a comprehensive verification check on `semester_timetable.xlsx` to audit hard and soft constraints.")

    if st.button("🔍 Run Constraint Audit", type="primary", use_container_width=True):
        with st.spinner("Running constraint audit..."):
            st.session_state.audit_results = run_constraint_audit()

    if st.session_state.audit_results:
        res = st.session_state.audit_results
        passed = res.get("passed_hard", False)
        
        if passed:
            st.success("✅ Hard Constraints Audit PASSED! No hard conflicts detected.")
        else:
            st.error("❌ Hard Constraints Audit FAILED! Violations detected:")
            for viol in res.get("hard_violations", []):
                st.markdown(f"- {viol}")

        st.markdown("#### Soft Constraint Metrics")
        metrics = res.get("soft_metrics", {})
        col_m1, col_m2, col_m3, col_m4 = st.columns(4)
        with col_m1:
            st.metric("Non-Working Day Sessions", metrics.get("non_working_day_sessions", 0))
        with col_m2:
            st.metric("Virtual Rooms Used", metrics.get("virtual_rooms_count", 0))
        with col_m3:
            st.metric("Isolated Day Instances", metrics.get("isolated_day_instances", 0))
        with col_m4:
            st.metric("Large Gap Instances", metrics.get("large_gap_instances", 0))

        if metrics.get("virtual_room_sessions"):
            st.warning(f"🏢 {len(metrics['virtual_room_sessions'])} session(s) are in virtual 'REQUIRED_NEW' rooms, "
                       "meaning an extra room is needed. The Notes column of semester_timetable.xlsx and the log say what kind:")
            st.markdown("\n".join(f"- `{eid}`" for eid in metrics["virtual_room_sessions"]))

        friday_issues = metrics.get("friday_lab_preceding_issues", [])
        st.markdown("#### 🔬 Friday 11:00-14:00 Lab & 10:30 Preceding Slot Check")
        if not friday_issues:
            st.success("✅ Friday Lab Preceding Slot Check PASSED: No cohorts have a lab between 11:00-14:00 preceded by a session at 10:30-11:00.")
        else:
            st.warning(f"⚠️ {len(friday_issues)} instance(s) found where cohorts have a Friday 11:00-14:00 lab with a preceding session at 10:30-11:00:")
            for issue in friday_issues:
                st.markdown(f"- **Cohort:** {issue['cohort']} | **Lab (11:00-14:00):** {issue['lab_session']} | **Preceding Session (10:30-11:00):** {issue['previous_session']}")

        with st.expander("📋 Audit Logs", expanded=False):
            for log_entry in res.get("audit_logs", []):
                st.text(log_entry)

# --- STEP 4: COORDINATOR TOOLBOX ---
elif page == PAGE_TOOLS:
    st.subheader("🧰 Coordinator toolbox")
    st.write("Answers from the current timetable: clashes, enrolment options for repeating students, free times and free rooms.")
    from core.toolbox import Timetable, hhmm

    try:
        tt = Timetable.load()
    except FileNotFoundError:
        tt = None
        st.error("❌ No timetable yet. Go to Run to build one.")

    if tt is not None:
        groups = tt.groups()
        glabel = lambda g: f"{g[0]} S{g[1]} {g[2]}"
        sem_keys = sorted({(g[0], g[1]) for g in groups})

        def show_sessions(rows, empty="Nothing."):
            if rows:
                st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
            else:
                st.caption(empty)

        tab_clash, tab_enrol, tab_slot, tab_rooms, tab_week, tab_lock = st.tabs([
            "⚡ Clash finder", "🎓 Enrolment options", "🕒 Find a slot", "🚪 Free rooms", "📅 Weeks", "🔒 Lock rows"])

        with tab_clash:
            st.markdown("Which classes of one section overlap the classes of other sections. Classes they attend together (combined or shared) don't count.")
            c1, c2, c3 = st.columns(3)
            g = c1.selectbox("Section", groups, format_func=glabel, key="tb_cl_g")
            other_sem = c2.selectbox("Against semester", sem_keys, format_func=lambda k: f"{k[0]} S{k[1]}", key="tb_cl_s")
            secs = sorted({x[2] for x in groups if (x[0], x[1]) == other_sem})
            other_sec = c3.selectbox("Section", ["All sections"] + secs, key="tb_cl_sec")
            courses = sorted({s.alias for s in tt.sessions if (s.program, s.semester) == other_sem})
            course = st.selectbox("Only this course (optional)", ["Any course"] + courses, key="tb_cl_c")
            if st.button("🔍 Find clashes", type="primary", key="tb_cl_go"):
                res = tt.clashes(g, (other_sem[0], other_sem[1], None if other_sec == "All sections" else other_sec),
                                 None if course == "Any course" else course)
                for r in res:
                    if r["group"] == tuple(g):
                        continue
                    if not r["clashes"]:
                        st.success(f"✅ No clash with {glabel(r['group'])}")
                    else:
                        st.error(f"❌ {len(r['clashes'])} clash(es) with {glabel(r['group'])}")
                        show_sessions([{"Day": c["day"],
                                        f"{glabel(g)}": f"{c['mine']['course']} {c['mine']['start']}-{c['mine']['end']}",
                                        f"{glabel(r['group'])}": f"{c['theirs']['course']} {c['theirs']['start']}-{c['theirs']['end']}",
                                        "Overlap": c["how"]} for c in r["clashes"]])

        with tab_enrol:
            st.markdown("Can a student of one section also take courses taught elsewhere (e.g. a repeat course)? Lists every combination of sections that fits, and what to drop if none does.")
            c1, c2 = st.columns(2)
            g = c1.selectbox("Student's section", groups, format_func=glabel, key="tb_en_g")
            all_courses = sorted({(s.program, s.semester, s.alias) for s in tt.sessions})
            wanted = c2.multiselect("Courses to add", all_courses, format_func=lambda c: f"{c[2]} ({c[0]} S{c[1]})", key="tb_en_w")
            drop = st.multiselect("Courses the student drops (optional)", tt.courses_of(g), key="tb_en_d")
            if st.button("🔍 Check enrolment", type="primary", key="tb_en_go", disabled=not wanted):
                r = tt.enrolment_options(g, wanted, drop)
                if r["fits"]:
                    st.success(f"✅ Yes: {len(r['fits'])} way(s) fit.")
                    show_sessions([{c: f"Section {sec}" for c, sec in combo.items()} for combo in r["fits"]])
                else:
                    st.error("❌ No combination of sections fits as things stand.")
                    for course_name, per in r["blocked_by"].items():
                        st.markdown(f"**{course_name}**")
                        for sec, hits in per.items():
                            st.markdown(f"- Section {sec}: " + ("fits on its own" if not hits else "clashes with " + "; ".join(hits)))
                    if r["drop_to_fit"]:
                        st.info("💡 Dropping one of these makes it fit:")
                        for d in r["drop_to_fit"]:
                            st.markdown(f"- Drop **{', '.join(d['drop'])}** → " + " | ".join(
                                ", ".join(f"{c} sec {s}" for c, s in combo.items()) for combo in d["fits"]))
                    else:
                        st.warning("Dropping up to two of the student's own courses doesn't help either.")

        with tab_slot:
            st.markdown("Times when the chosen sections and teachers are all free, no break is hit, and a suitable room is open.")
            c1, c2 = st.columns(2)
            sg = c1.multiselect("Sections", groups, format_func=glabel, key="tb_fs_g")
            stt = c2.multiselect("Teachers", tt.teachers(), key="tb_fs_t")
            c3, c4, c5 = st.columns(3)
            length = c3.selectbox("Length", [60, 90, 120, 150, 180], index=1, format_func=lambda m: f"{m // 60}h{m % 60:02d}" if m % 60 else f"{m // 60} h", key="tb_fs_len")
            kind = c4.selectbox("Room", ["Theory", "Lab"], key="tb_fs_kind")
            equip = sorted({e for r in tt.problem.rooms.values() for e in r.equipment}) if tt.problem else []
            need = c5.multiselect("Lab equipment", equip, key="tb_fs_eq", disabled=kind != "Lab")
            if st.button("🔍 Find free times", type="primary", key="tb_fs_go", disabled=not (sg or stt)):
                slots = tt.find_slots(length, sg, stt, kind=kind, equipment=need if kind == "Lab" else None)
                if slots:
                    st.success(f"✅ {len(slots)} start time(s) work" + (" (first 40)" if len(slots) >= 40 else ""))
                    show_sessions([{"Day": s["day"], "Time": f"{s['start']}-{s['end']}", "Free rooms": ", ".join(s["rooms"])} for s in slots])
                else:
                    st.error("❌ No common free time with a suitable room.")

        with tab_rooms:
            st.markdown("Rooms that are open and not booked over a given time.")
            busy = tt.busiest_times(3)
            st.caption("Busiest times this week: " + "; ".join(f"{b['day']} {b['start']} ({b['rooms_in_use']} rooms in use)" for b in busy))
            c1, c2, c3, c4 = st.columns(4)
            days = tt.settings.working_days if tt.settings else ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
            day = c1.selectbox("Day", days, key="tb_fr_day")
            lo, hi = tt._day_window()
            times = [hhmm(m) for m in range(lo, hi + 1, 30)]
            start = c2.selectbox("From", times[:-1], key="tb_fr_s")
            end = c3.selectbox("To", [t for t in times if t > start], key="tb_fr_e")
            kind = c4.selectbox("Kind", ["Any", "Theory", "Lab"], key="tb_fr_k")
            rooms = tt.free_rooms(day, start, end, None if kind == "Any" else kind)
            st.markdown(f"**{len(rooms)} free room(s)** on {day} {start}-{end}")
            show_sessions(rooms, "No room is free then.")

        with tab_week:
            c1, c2 = st.columns([1, 2])
            what = c1.radio("Week of", ["Section", "Teacher", "Room"], key="tb_wk_k")
            if what == "Section":
                pick = c2.selectbox("Section", groups, format_func=glabel, key="tb_wk_g")
                rows = tt.week_of(group=pick)
            elif what == "Teacher":
                pick = c2.selectbox("Teacher", tt.teachers(), key="tb_wk_t")
                rows = tt.week_of(teacher=pick)
            else:
                pick = c2.selectbox("Room", tt.rooms(), key="tb_wk_r")
                rows = tt.week_of(room=pick)
            show_sessions([s.as_dict() for s in rows])

        with tab_lock:
            st.markdown("Rows to paste into the workbook, to fix chosen sessions where they are now.")
            c1, c2, c3 = st.columns(3)
            f_sem = c1.multiselect("Semesters", sem_keys, format_func=lambda k: f"{k[0]} S{k[1]}", key="tb_lk_s")
            f_course = c2.multiselect("Courses", sorted({s.alias for s in tt.sessions}), key="tb_lk_c")
            fmt = c3.selectbox("Format", ["TimeLocks rows", "Room rows (Theory/Lab Rooms columns)"], key="tb_lk_f")
            chosen = [s for s in tt.sessions if (not f_sem or (s.program, s.semester) in f_sem) and (not f_course or s.alias in f_course)]
            rows = []
            for s in sorted(chosen, key=lambda s: (s.program, s.semester, s.alias, s.section, s.type)):
                m = re.search(r"_sess(\d+)$", s.id)
                if fmt.startswith("TimeLocks"):
                    rows.append({"Program": s.program, "Semester": s.semester, "Course Alias": s.alias, "Section": s.section,
                                 "Type": s.type, "Session": m.group(1) if m else "", "Mode": "Fixed", "Day": s.day,
                                 "Start": hhmm(s.start), "Window Start": "", "Window End": ""})
                else:
                    rows.append({"Program": s.program, "Semester": s.semester, "Course Alias": s.alias, "Section": s.section,
                                 "Type": s.type, "Room": s.room})
            df_rows = pd.DataFrame(rows).drop_duplicates()
            st.caption(f"{len(df_rows)} row(s)")
            show_sessions(df_rows.to_dict("records"))
            if len(df_rows):
                st.text_area("Tab-separated, to paste into Excel", df_rows.to_csv(sep="\t", index=False), height=160, key="tb_lk_txt")

# --- TIMETABLES ---
elif page == PAGE_TT:
    st.subheader("📅 Timetables")
    from core.weekgrid import week_html, day_html, page_html
    sources = [("semester_timetable.xlsx", "Current timetable (real rooms)")]
    if os.path.exists(os.path.join("room_planning", "semester_timetable.xlsx")):
        sources.append((os.path.join("room_planning", "semester_timetable.xlsx"), "Room plan timetable (planned rooms)"))
    c0, c1, c2 = st.columns([2, 1, 2])
    src = c0.selectbox("Timetable", [s[0] for s in sources], format_func=dict(sources).get, key="tt_src")
    tt = load_tt(src)
    if tt is None:
        st.info("No timetable yet. Go to **Run** to build one.")
    else:
        kind = c1.radio("Show", ["All classes (interactive)", "Rooms on a day", "Section week", "Teacher week",
                                 "Room week"], key="tt_kind", horizontal=False)
        days = tt.settings.working_days if tt.settings else None
        if kind == "All classes (interactive)":
            ipath = os.path.join(os.path.dirname(src), "interactive_timetable.html")
            if os.path.exists(ipath):
                c2.caption("Every class, rooms down the side. Tick programs, semesters, sections or teachers "
                           "to filter; pick a day; print one day or all.")
                with open(ipath, encoding="utf-8") as f:
                    ihtml = f.read()
                import streamlit.components.v1 as components
                components.html(ihtml, height=860, scrolling=True)
                c2.download_button("📥 Download it (works offline)", ihtml, file_name="interactive_timetable.html",
                                   mime="text/html", use_container_width=True)
            else:
                st.info("This run has no interactive timetable file; run again to make one.")
            sessions = None
        elif kind == "Rooms on a day":
            used = {s.day for s in tt.sessions}
            day_opts = [d for d in DAYS if d in (days or DAYS[:5]) or d in used]
            day = c2.selectbox("Day", day_opts, key="tt_day")
            if tt.problem is not None:
                rinfo = tt.problem.rooms
                items = rinfo.values() if isinstance(rinfo, dict) else rinfo
                rooms = sorted(((r.name, r.type + (f" · {r.lab_type}" if r.lab_type else "")) for r in items),
                               key=lambda r: (r[1].startswith("Lab"), r[0]))
            else:
                rooms = [(r, "") for r in tt.rooms()]
            todays = [s for s in tt.sessions if s.day == day]
            used_rooms = len({s.room for s in todays})
            st.caption(f"{len(todays)} classes on {day} · {used_rooms} of {len(rooms)} rooms used · hover a class for details")
            grid = day_html(tt.sessions, day, rooms)
            st.markdown(grid, unsafe_allow_html=True)
            title, sessions = f"All rooms, {day}", todays
        elif kind == "Section week":
            groups = tt.groups()
            pick = c2.selectbox("Section", groups, format_func=lambda g: f"{g[0]} semester {g[1]} section {g[2]}", key="tt_g")
            sessions, show, title = tt.week_of(group=pick), "teacher", f"{pick[0]} semester {pick[1]} section {pick[2]}"
        elif kind == "Teacher week":
            pick = c2.selectbox("Teacher", tt.teachers(), key="tt_t")
            sessions, show, title = tt.week_of(teacher=pick), "section", pick
        else:
            rooms = sorted({s.room for s in tt.sessions if s.room})
            pick = c2.selectbox("Room", rooms, key="tt_r")
            sessions, show, title = tt.week_of(room=pick), "section", pick
        if kind == "All classes (interactive)":
            pass
        elif kind != "Rooms on a day":
            hours = sum(s.end - s.start for s in sessions) / 60
            st.caption(f"{len(sessions)} classes · {hours:g} hours a week · hover a class for details")
            grid = week_html(sessions, show=show, days=days)
            st.markdown(grid, unsafe_allow_html=True)
        d1, d2, d3 = st.columns(3)
        if sessions is not None:
            d1.download_button("📥 This view (HTML, prints well)", page_html(title, f"{len(sessions)} classes", grid),
                               file_name=f"timetable_{re.sub(r'[^A-Za-z0-9]+', '_', title)}.html", mime="text/html",
                               use_container_width=True)
        folder = os.path.dirname(src)
        for col, (fname, label) in zip([d2, d3], [("semester_timetable.xlsx", "📥 All classes (Excel)"),
                                                 ("Master_Timeline_Schedule.xlsx", "📥 Rooms by day (Excel)")]):
            path = os.path.join(folder, fname)
            if os.path.exists(path):
                with open(path, "rb") as f:
                    col.download_button(label, f.read(), file_name=fname, use_container_width=True, key=f"tt_dl_{fname}")

# --- ASSISTANT ---
elif page == PAGE_AI:
    st.subheader("🤖 Assistant")
    st.caption("Ask in plain words. The assistant answers by running the toolbox on *your* timetable and workbook, "
               "so its facts come from the data, not from guesses. Every lookup it makes is listed under its answer.")
    from core.assistant import Tools, ask, apply_proposal, AssistantError

    def _secret(name):
        try:
            if name in st.secrets:
                return st.secrets[name]
        except Exception:
            pass
        return os.environ.get(name)

    api_key = _secret("GROQ_API_KEY")
    model = _secret("GROQ_MODEL")
    tt = load_tt()
    hist = st.session_state.setdefault("ai_history", [])
    proposals = st.session_state.setdefault("ai_proposals", [])

    if not api_key:
        st.warning("No AI key is set. Add GROQ_API_KEY to the app's secrets (Streamlit: Manage app → Settings → Secrets).")
    elif tt is None:
        st.info("Build a timetable first (Run page); the assistant answers questions about it.")
    else:
        examples = ["Can a BSEE 5 A student also take Microcontrollers and IC from semester 4?",
                    "When are BSEE 3 A and Dr. Rabia Anwar both free for 90 minutes?",
                    "Which labs are free on Tuesday 10:00-11:30?",
                    "Dr. Farah Naz can't teach on Thursday mornings until 12. Add that rule.",
                    "How good is the current timetable, and what could still improve?",
                    "Show Engr. Komal Shah's week."]
        if not hist:
            st.markdown("**Try one of these:**")
            cols = st.columns(2)
            for i, q in enumerate(examples):
                if cols[i % 2].button(q, key=f"ai_ex_{i}", use_container_width=True):
                    st.session_state.ai_pending = q
                    st.rerun()

        for m in hist:
            with st.chat_message(m["role"]):
                st.markdown(m["content"])
                if m.get("calls"):
                    with st.expander(f"🔧 {len(m['calls'])} lookup(s) behind this answer"):
                        for c in m["calls"]:
                            args = ", ".join(f"{k}={v}" for k, v in c["args"].items())
                            err = c["result"].get("error") if isinstance(c["result"], dict) else None
                            st.markdown(f"- `{c['tool']}`({args})" + (f" → ⚠️ {err}" if err else ""))

        for i, p in enumerate(proposals):
            if p.get("applied"):
                continue
            with st.container(border=True):
                st.markdown(f"**📝 Proposed workbook change:** {p['summary']}  \n"
                            f"<span class='muted'>Sheet {p['sheet']}" + (f" · {p['reason']}" if p.get("reason") else "") + "</span>",
                            unsafe_allow_html=True)
                a1, a2 = st.columns(2)
                if a1.button("✅ Apply to the workbook", key=f"ai_apply_{i}", type="primary", use_container_width=True):
                    backup = apply_proposal(p, WORKBOOK_FILE)
                    p["applied"] = True
                    st.session_state.pop("_cache", None)
                    st.success(f"Applied (old workbook kept as {backup}). Run again to get a timetable that follows it.")
                if a2.button("✖️ Discard", key=f"ai_drop_{i}", use_container_width=True):
                    p["applied"] = True
                    st.rerun()

        prompt = st.chat_input("Ask about clashes, enrolment, free times, rooms, or tell it a new rule…")
        prompt = prompt or st.session_state.pop("ai_pending", None)
        if prompt:
            hist.append({"role": "user", "content": prompt})
            with st.chat_message("user"):
                st.markdown(prompt)
            with st.chat_message("assistant"):
                status = st.status("Thinking…", expanded=False)
                tools = Tools(tt, WORKBOOK_FILE)
                try:
                    answer, calls, used = ask([{"role": m["role"], "content": m["content"]} for m in hist], tools, api_key,
                                              model, on_tool=lambda n, a: status.write(f"🔧 {n}"))
                    status.update(label=f"Done · {len(calls)} lookup(s) · {used}", state="complete")
                except AssistantError as e:
                    answer, calls = f"Sorry, the AI service returned an error: {e}", []
                    status.update(label="Error", state="error")
                except requests.RequestException as e:
                    answer, calls = f"Sorry, I could not reach the AI service ({type(e).__name__}). Try again.", []
                    status.update(label="Error", state="error")
                answer = re.sub(r"<br\s*/?>", "; ", answer or "") or "(no answer)"   # Markdown tables can't hold <br>
                hist.append({"role": "assistant", "content": answer, "calls": calls})
                proposals.extend(tools.proposals)
            st.rerun()

        if hist and st.button("🧹 New conversation"):
            st.session_state.ai_history = []
            st.session_state.ai_proposals = []
            st.rerun()

# --- HISTORY ---
elif page == PAGE_HISTORY:
    st.subheader("🗂️ Run history")
    st.caption("Every finished run is kept here with its outputs, log, settings and input workbook. "
               "Label a run to find it again, e.g. as the baseline for a Re-run.")
    from core.rerun import list_runs, describe_run, set_label
    runs = list_runs()
    if not runs:
        st.info("No runs saved yet. Every finished run is copied to the runs folder (outputs, log, settings and input workbook).")
    else:
        st.dataframe(pd.DataFrame([{"Label": r["label"], "When": r["time"], "Mode": r["mode"],
                                    "Baseline": (os.path.basename(os.path.dirname(r["baseline"])) or "current file") if r.get("baseline") else "",
                                    "Folder": r["folder"]} for r in runs]),
                     use_container_width=True, hide_index=True, height=min(35 * len(runs) + 38, 300))
        h1, h2 = st.columns([2, 1])
        with h1:
            pick = st.selectbox("Run", [r["folder"] for r in runs], format_func=lambda f: describe_run(next(r for r in runs if r["folder"] == f)), key="hist_pick")
            label = st.text_input("Label (e.g. 'Published v1.9')", value=next(r["label"] for r in runs if r["folder"] == pick), key=f"hist_label_{pick}")
            if st.button("💾 Save label", key="hist_save"):
                set_label(pick, label)
                st.success("Label saved. Pick this run under 'Stay close to' for a Re-run.")
        with h2:
            for fname in ["semester_timetable.xlsx", "room_plan.xlsx", "timetable_input.xlsx", "log.txt"]:
                path = os.path.join(pick, fname)
                if os.path.exists(path):
                    with open(path, "rb") as f:
                        st.download_button(f"📥 {fname}", f.read(), file_name=f"{os.path.basename(pick)}_{fname}",
                                           use_container_width=True, key=f"hist_dl_{fname}")

