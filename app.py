import streamlit as st
import pandas as pd
import os
import sys
import io
import json
import subprocess
import threading
import time
import signal
import re
import queue
import streamlit.components.v1 as components

from core.config_loader import load_config
from core.verifier import run_constraint_audit

WORKBOOK_FILE = "timetable_input.xlsx"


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

st.set_page_config(
    page_title="University Timetabling Wizard",
    page_icon="📅",
    layout="wide",
    initial_sidebar_state="expanded"
)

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
        "solver_max_minutes": 0.0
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
    st.session_state.scheduler_logs_raw = "[INFO] Scheduler idle. Click 'Start Scheduler Generation' to execute core/scheduler.py.\n"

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

steps_list = [
    "1. Upload Data Files & Settings", 
    "2. Run Scheduler", 
    "3. Export Results & Verify",
    "4. Clash & Slot Analysis Tools"
]

st.sidebar.title("Navigation")
selected_step_name = st.sidebar.radio(
    "Go to Step:", 
    steps_list, 
    index=st.session_state.step - 1
)
st.session_state.step = steps_list.index(selected_step_name) + 1

st.markdown('<div style="font-size: 2rem; font-weight: 700; color: #1e293b; margin-bottom: 1rem;">University Timetabling System</div>', unsafe_allow_html=True)

# --- STEP 1: UPLOAD DATA FILES & PROGRAM SETTINGS ---
if st.session_state.step == 1:
    st.subheader("Step 1: Upload the Input Workbook & Program Settings")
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

    st.markdown("### 🔍 Pre-check")
    st.write("Reads the inputs with the saved settings and lists every unknown teacher, room or course, bad time, impossible lock, and workload problem, before you run the solver. (It also runs automatically at the start of Step 2.)")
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
    
    cfg_tab1, cfg_tab2, cfg_tab3 = st.tabs([
        "📅 Operational Hours & Mode", 
        "⏱️ Credit Mappings & Rest Rules", 
        "⚙️ Soft Penalties & Hyperparameters"
    ])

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
                                                   "(e.g. 'Published v1.9') in Step 3 to find it here.")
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
            "planning_spare_check": bool(planning_spare),
            "rerun_baseline": rerun_baseline,
            "rerun_keep": bool(rerun_keep)
        }
        with open("config.json", "w", encoding="utf-8") as f:
            json.dump(st.session_state.config, f, indent=4)
        st.success("Configuration saved successfully to config.json!")

# --- STEP 2: RUN SCHEDULER ---
elif st.session_state.step == 2:
    st.subheader("Step 2: Live Backend Scheduler Console")
    st.write("Execute `core/scheduler.py` directly. Latest logs naturally appear at the bottom with auto-scrolling.")
    
    missing_files = [] if os.path.exists(WORKBOOK_FILE) else ["Timetable input workbook"]
    
    if missing_files:
        st.error(f"Missing required file(s): {', '.join(missing_files)}. Please upload them in Step 1.")
    else:
        col_ctrl1, col_ctrl2 = st.columns([1, 1])
        
        with col_ctrl1:
            start_btn = st.button("🚀 Start Scheduler Generation", type="primary", disabled=st.session_state.scheduler_running, use_container_width=True)
        with col_ctrl2:
            stop_btn = st.button("⏹️ Stop & Save Solution", type="secondary", disabled=not st.session_state.scheduler_running, use_container_width=True)
            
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
            
            try:
                if os.name == 'nt':
                    st.session_state.proc = subprocess.Popen(
                        [sys.executable, os.path.join("core", "scheduler.py")],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        bufsize=1,
                        env=dict(os.environ, PYTHONUNBUFFERED="1"),
                        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP
                    )
                else:
                    st.session_state.proc = subprocess.Popen(
                        [sys.executable, os.path.join("core", "scheduler.py")],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        bufsize=1,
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

        status_label = "Running 🟢" if st.session_state.scheduler_running else ("Completed 🏁" if st.session_state.execution_success else "Idle ⏸️")
        st.metric("Scheduler Status", status_label)

        st.markdown("### Live Terminal Log Output (Newest at Bottom)")
        
        log_html = f"""
        <!DOCTYPE html>
        <html>
        <head>
        <style>
            body {{
                background-color: #0e1117;
                color: #e6edf3;
                font-family: 'Source Code Pro', Consolas, Monaco, monospace;
                font-size: 13px;
                margin: 0;
                padding: 12px;
                border-radius: 6px;
            }}
            pre {{
                margin: 0;
                white-space: pre-wrap;
                word-wrap: break-word;
            }}
        </style>
        </head>
        <body>
            <pre>{st.session_state.scheduler_logs_raw}</pre>
            <script>
                function scrollToBottom() {{
                    window.scrollTo(0, document.body.scrollHeight);
                }}
                scrollToBottom();
                window.onload = scrollToBottom;
                setTimeout(scrollToBottom, 50);
            </script>
        </body>
        </html>
        """
        components.html(log_html, height=600, scrolling=True)

        if st.session_state.scheduler_running:
            time.sleep(0.4)
            st.rerun()

# --- STEP 3: EXPORT RESULTS & VERIFY ---
elif st.session_state.step == 3:
    st.subheader("Step 3: Download Generated Timetables, Logs & Audit Results")

    plan_file = os.path.join("room_planning", "room_plan.xlsx")
    if st.session_state.config.get("schedule_mode") == "Room Planning":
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
            st.info("No room plan yet: run the scheduler in Step 2 with 'Room Planning' selected.")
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
                     "*Lab Teacher* so the next solve uses them. The Step 2 log says whether the new teachers clash.")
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
    st.markdown("### 🗂️ Run history")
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

# --- STEP 4: CLASH & SLOT ANALYSIS TOOLS ---
elif st.session_state.step == 4:
    st.subheader("Step 4: Clash Finder, Slot Feasibility & Constraint Lock Generator")
    st.write("Analyze timetable clashes, check enrollment feasibility, or export current assignments into lockable local constraint formats.")

    if not os.path.exists("semester_timetable.xlsx"):
        st.error("❌ 'semester_timetable.xlsx' not found. Please run the scheduler in Step 2 first.")
    else:
        df_master = pd.read_excel("semester_timetable.xlsx", sheet_name=0)

        tool_tab1, tool_tab2, tool_tab3 = st.tabs([
            "⚡ Clash Finder Tool", 
            "🎯 Slot & Enrollment Feasibility Tool",
            "🔒 Lock & Constraint Generator Tool"
        ])

        with tool_tab1:
            st.markdown("#### Timetable Clash Analysis")
            st.write("Compare a source student profile/section against target sections or specific courses to detect scheduling conflicts.")

            col_cf1, col_cf2 = st.columns(2)
            with col_cf1:
                st.markdown("##### 📌 Source Setup")
                s_prog_cf = st.selectbox("Source Program", sorted(df_master['Program'].unique()), key="cf_sprog")
                s_sem_list_cf = sorted(df_master[df_master['Program'] == s_prog_cf]['Semester'].str.replace('Semester ','').unique(), key=int)
                s_sem_cf = st.selectbox("Source Semester", s_sem_list_cf, key="cf_ssem")
                s_sec_list_cf = sorted(df_master[(df_master['Program'] == s_prog_cf) & (df_master['Semester'] == f"Semester {s_sem_cf}")]['Section'].unique())
                s_sec_cf = st.selectbox("Source Section", s_sec_list_cf, key="cf_ssec")

            with col_cf2:
                st.markdown("##### 🎯 Target Setup")
                t_prog_cf = st.selectbox("Target Program", sorted(df_master['Program'].unique()), key="cf_tprog")
                t_sem_list_cf = sorted(df_master[df_master['Program'] == t_prog_cf]['Semester'].str.replace('Semester ','').unique(), key=int)
                t_sem_cf = st.selectbox("Target Semester", t_sem_list_cf, key="cf_tsem")

                analysis_mode = st.selectbox("Analysis Mode", [
                    "1. Clash with all sections in semester",
                    "2. Clash with a specific section",
                    "3. Clash with a specific course in a section"
                ], key="cf_mode")

                t_sec_cf = None
                t_course_cf = None
                sec_scope_cf = None

                if "2" in analysis_mode:
                    t_sec_list_cf = sorted(df_master[(df_master['Program'] == t_prog_cf) & (df_master['Semester'] == f"Semester {t_sem_cf}")]['Section'].unique())
                    t_sec_cf = st.selectbox("Target Section", t_sec_list_cf, key="cf_tsec")

                elif "3" in analysis_mode:
                    t_courses_list_cf = sorted(df_master[(df_master['Program'] == t_prog_cf) & (df_master['Semester'] == f"Semester {t_sem_cf}")]['Course Alias'].unique())
                    t_course_cf = st.selectbox("Target Course", t_courses_list_cf, key="cf_tcourse")
                    sec_scope_cf = st.selectbox("Section Scope", ["All Sections in Semester", "Specific Section"], key="cf_sec_scope")

                    if "Specific" in sec_scope_cf:
                        t_sec_list_cf = sorted(df_master[(df_master['Program'] == t_prog_cf) & (df_master['Semester'] == f"Semester {t_sem_cf}") & (df_master['Course Alias'] == t_course_cf)]['Section'].unique())
                        t_sec_cf = st.selectbox("Target Section", t_sec_list_cf, key="cf_tsec_course")

            if st.button("🔍 Run Clash Analysis", type="primary", use_container_width=True):
                def parse_interval(time_str):
                    if pd.isna(time_str): return None
                    m = re.match(r"([A-Za-z]+)\s*\(\s*(\d{2}):(\d{2})\s*-\s*(\d{2}):(\d{2})\s*\)", time_str)
                    if not m: return None
                    day, h1, m1, h2, m2 = m.groups()
                    return {"day": day, "start": int(h1)*60+int(m1), "end": int(h2)*60+int(m2)}

                def perform_check(s_p, s_s, s_sc, t_p, t_s, t_sc, t_c=None):
                    s_sem_str, t_sem_str = f"Semester {s_s}", f"Semester {t_s}"
                    s_evs = df_master[(df_master["Program"]==s_p) & (df_master["Semester"]==s_sem_str) & (df_master["Section"]==s_sc)]
                    t_evs = df_master[(df_master["Program"]==t_p) & (df_master["Semester"]==t_sem_str) & (df_master["Section"]==t_sc)]
                    if t_c: t_evs = t_evs[t_evs["Course Alias"] == t_c]

                    clashes = []
                    for _, s_ev in s_evs.iterrows():
                        s_t = parse_interval(s_ev["Assigned Interval"])
                        if not s_t: continue
                        for _, t_ev in t_evs.iterrows():
                            t_t = parse_interval(t_ev["Assigned Interval"])
                            if not t_t: continue
                            if s_t["day"] == t_t["day"]:
                                if s_t["start"] < t_t["end"] and t_t["start"] < s_t["end"]:
                                    if s_t["start"] <= t_t["start"] and s_t["end"] >= t_t["end"]:
                                        nuance = f"Source [{s_ev['Course Alias']}] fully contains Target [{t_ev['Course Alias']}]"
                                    elif t_t["start"] <= s_t["start"] and t_t["end"] >= s_t["end"]:
                                        nuance = f"Target [{t_ev['Course Alias']}] fully contains Source [{s_ev['Course Alias']}]"
                                    else:
                                        nuance = f"Source [{s_ev['Course Alias']}] and Target [{t_ev['Course Alias']}] partially overlap"
                                    clashes.append((s_t["day"], nuance, s_ev['Assigned Interval'], t_ev['Assigned Interval']))
                    return clashes

                target_sections_to_check = []
                if "1" in analysis_mode:
                    target_sections_to_check = sorted(df_master[(df_master['Program']==t_prog_cf) & (df_master['Semester']==f"Semester {t_sem_cf}")]['Section'].unique())
                elif "2" in analysis_mode:
                    target_sections_to_check = [t_sec_cf]
                elif "3" in analysis_mode:
                    if "All" in sec_scope_cf:
                        target_sections_to_check = sorted(df_master[(df_master['Program']==t_prog_cf) & (df_master['Semester']==f"Semester {t_sem_cf}") & (df_master['Course Alias'] == t_course_cf)]['Section'].unique())
                    else:
                        target_sections_to_check = [t_sec_cf]

                for t_sec_item in target_sections_to_check:
                    c_results = perform_check(s_prog_cf, s_sem_cf, s_sec_cf, t_prog_cf, t_sem_cf, t_sec_item, t_course_cf)
                    label = f"{t_prog_cf} Semester {t_sem_cf} Sec {t_sec_item} {'('+t_course_cf+')' if t_course_cf else ''}"
                    if not c_results:
                        st.success(f"✅ No clash with {label}")
                    else:
                        st.error(f"❌ Clash found with {label}:")
                        for day, nuance, s_int, t_int in c_results:
                            st.markdown(f"&nbsp;&nbsp;&nbsp;&nbsp;• **[{day}]** {nuance}<br>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;(Source: `{s_int}` | Target: `{t_int}`)", unsafe_allow_html=True)

        with tool_tab2:
            st.markdown("#### Slot & Enrollment Feasibility Tool")
            st.write("Check if you can enroll in a target course from another semester, optionally dropping active courses to free up slots.")

            col_sf1, col_sf2 = st.columns(2)
            with col_sf1:
                st.markdown("##### 📌 Student Current Profile (Source)")
                s_prog_sf = st.selectbox("Program", sorted(df_master['Program'].unique()), key="sf_sprog")
                s_sem_list_sf = sorted(df_master[df_master['Program'] == s_prog_sf]['Semester'].str.replace('Semester ','').unique(), key=int)
                s_sem_sf = st.selectbox("Semester", s_sem_list_sf, key="sf_ssem")
                s_sec_list_sf = sorted(df_master[(df_master['Program'] == s_prog_sf) & (df_master['Semester'] == f"Semester {s_sem_sf}")]['Section'].unique())
                s_sec_sf = st.selectbox("Section", s_sec_list_sf, key="sf_ssec")

                s_sem_str_sf = f"Semester {s_sem_sf}"
                source_events_init = df_master[(df_master["Program"] == s_prog_sf) & (df_master["Semester"] == s_sem_str_sf) & (df_master["Section"] == s_sec_sf)]
                source_courses_sf = sorted(source_events_init['Course Alias'].dropna().unique().tolist())
                st.info(f"Current Courses: {', '.join(source_courses_sf) if source_courses_sf else 'None'}")
                dropped_courses_sf = st.multiselect("Select course(s) to drop (freed slots)", source_courses_sf, key="sf_drop")

            with col_sf2:
                st.markdown("##### 🎯 Desired Target Course Setup")
                t_prog_sf = st.selectbox("Target Program", sorted(df_master['Program'].unique()), key="sf_tprog")
                t_sem_list_sf = sorted(df_master[df_master['Program'] == t_prog_sf]['Semester'].str.replace('Semester ','').unique(), key=int)
                t_sem_sf = st.selectbox("Target Semester", t_sem_list_sf, key="sf_tsem")

                t_courses_list_sf = sorted(df_master[(df_master['Program'] == t_prog_sf) & (df_master['Semester'] == f"Semester {t_sem_sf}")]['Course Alias'].unique())
                t_course_sf = st.selectbox("Target Course", t_courses_list_sf, key="sf_tcourse")
                sec_scope_sf = st.selectbox("Target Section Scope", ["Check all sections in target semester", "Check a specific section"], key="sf_sec_scope")

                t_sec_sf_target = None
                if "specific" in sec_scope_sf.lower():
                    avail_secs = sorted(df_master[(df_master['Program'] == t_prog_sf) & (df_master['Semester'] == f"Semester {t_sem_sf}") & (df_master['Course Alias'] == t_course_sf)]['Section'].unique().tolist())
                    t_sec_sf_target = st.selectbox("Select Specific Target Section", avail_secs, key="sf_spec_sec")

            if st.button("🔍 Evaluate Enrollment Feasibility", type="primary", use_container_width=True):
                def parse_interval_sf(time_str):
                    if pd.isna(time_str): return None
                    m = re.match(r"([A-Za-z]+)\s*\(\s*(\d{2}):(\d{2})\s*-\s*(\d{2}):(\d{2})\s*\)", time_str)
                    if not m: return None
                    day, h1, m1, h2, m2 = m.groups()
                    return {"day": day, "start": int(h1)*60+int(m1), "end": int(h2)*60+int(m2), "str": time_str}

                def times_overlap_sf(t1, t2):
                    if t1["day"] != t2["day"]: return False
                    return t1["start"] < t2["end"] and t2["start"] < t1["end"]

                def get_nuance_sf(s_t, t_t, s_course, t_course):
                    if s_t["start"] <= t_t["start"] and s_t["end"] >= t_t["end"]:
                        return f"Your course [{s_course}] ({s_t['str']}) fully overlaps/covers target session ({t_t['str']})"
                    elif t_t["start"] <= s_t["start"] and t_t["end"] >= s_t["end"]:
                        return f"Target session ({t_t['str']}) fully covers your course [{s_course}] ({s_t['str']})"
                    else:
                        return f"Your course [{s_course}] ({s_t['str']}) partially overlaps with target session ({t_t['str']})"

                target_sections_sf = []
                if "all" in sec_scope_sf.lower():
                    target_sections_sf = sorted(df_master[(df_master['Program'] == t_prog_sf) & (df_master['Semester'] == f"Semester {t_sem_sf}")]['Section'].unique().tolist())
                else:
                    target_sections_sf = [t_sec_sf_target]

                for t_sec_item in target_sections_sf:
                    st.markdown(f"##### Evaluating Section {t_sec_item}...")
                    s_evs_active = df_master[(df_master["Program"] == s_prog_sf) & (df_master["Semester"] == s_sem_str_sf) & (df_master["Section"] == s_sec_sf)].copy()
                    if dropped_courses_sf:
                        s_evs_active = s_evs_active[~s_evs_active['Course Alias'].isin(dropped_courses_sf)]

                    t_evs_target = df_master[(df_master["Program"] == t_prog_sf) & (df_master["Semester"] == f"Semester {t_sem_sf}") & (df_master["Section"] == t_sec_item) & (df_master["Course Alias"] == t_course_sf)]

                    conflicts_sf = []
                    for _, t_ev in t_evs_target.iterrows():
                        t_t = parse_interval_sf(t_ev["Assigned Interval"])
                        if not t_t: continue
                        for _, s_ev in s_evs_active.iterrows():
                            s_t = parse_interval_sf(s_ev["Assigned Interval"])
                            if not s_t: continue
                            if times_overlap_sf(s_t, t_t):
                                reason = get_nuance_sf(s_t, t_t, s_ev['Course Alias'], t_course_sf)
                                conflicts_sf.append({"day": t_t["day"], "reason": reason})

                    st.markdown(f"**Target Enrollment:** {t_prog_sf} Semester {t_sem_sf} Section {t_sec_item} - Course: `[{t_course_sf}]`")
                    if dropped_courses_sf:
                        st.markdown(f"**Dropped Courses:** {', '.join(dropped_courses_sf)} (Slots freed)")

                    if not conflicts_sf:
                        st.success(f"✅ RESULT: YES, you can enroll in [{t_course_sf}]! No time conflicts found.")
                    else:
                        st.error(f"❌ RESULT: NO, you cannot enroll in [{t_course_sf}] as scheduled.")
                        for conf in conflicts_sf:
                            st.markdown(f"&nbsp;&nbsp;&nbsp;&nbsp;• **[{conf['day']}]** {conf['reason']}")
                    st.markdown("---")

        with tool_tab3:
            st.markdown("#### Lock & Local Constraint Generator Tool")
            st.write("Generate rows from your current `semester_timetable.xlsx` that you can paste into your input file to lock sessions where they are now.")

            export_type = st.selectbox("Constraint Format to Generate", ["TimeLocks (fix these sessions at their times)", "Allowed rooms (for the Curriculum's Theory Rooms / Lab Rooms columns)"], key="cg_type")
            
            if st.button("📝 Generate Constraint Rows", type="primary", use_container_width=True):
                rows_output = []
                for _, row in df_master.iterrows():
                    prog = row.get("Program", "")
                    sem_raw = str(row.get("Semester", ""))
                    sem = sem_raw.replace("Semester", "").strip()
                    alias = row.get("Course Alias", "")
                    sec = row.get("Section", "")
                    etype = row.get("Type", "Theory")
                    room = row.get("Room Assignment", "")
                    interval = row.get("Assigned Interval", "")
                    eid = str(row.get("Event ID", ""))
                    
                    if export_type.startswith("Allowed rooms"):
                        rows_output.append({
                            "Course Alias": alias,
                            "Type": etype,
                            "Allowed Room(s)": room
                        })
                    else:
                        day_val = ""
                        start_val = ""
                        if pd.notna(interval):
                            m = re.match(r"([A-Za-z]+)\s*\(\s*(\d{2}:\d{2})\s*-\s*(\d{2}:\d{2})\s*\)", str(interval))
                            if m:
                                day_val, start_val, _ = m.groups()

                        session_val = ""
                        if "_sess" in eid:
                            parts = eid.split("_sess")
                            if len(parts) > 1 and parts[-1].isdigit():
                                session_val = parts[-1]

                        if export_type.startswith("TimeLocks"):
                            rows_output.append({
                                "Program": prog, "Semester": sem, "Course Alias": alias, "Section": sec, "Type": etype,
                                "Session": session_val, "Mode": "Fixed", "Day": day_val, "Start": start_val,
                                "Window Start": "", "Window End": ""
                            })
                        else:
                            rows_output.append({
                                "Program": prog, "Semester": sem, "Course Alias": alias, "Section": sec, "Type": etype,
                                "Day": day_val, "Start": start_val, "Session": session_val,
                                "Window Start": "", "Window End": "", "Sequential": ""
                            })
                
                df_res_gen = pd.DataFrame(rows_output).drop_duplicates()
                st.dataframe(df_res_gen, use_container_width=True)
                
                st.markdown("##### 📋 Copyable Format (Tab-Separated for Excel)")
                tsv_data = df_res_gen.to_csv(sep="\t", index=False)
                st.text_area("Select all and copy (Ctrl+C)", value=tsv_data, height=200)
                st.info("💡 Paste TimeLocks rows into the TimeLocks sheet of timetable_input.xlsx; copy allowed rooms into the Theory Rooms / Lab Rooms columns of its Curriculum sheet.")

st.markdown("---")
col_prev, col_next = st.columns([1, 1])

with col_prev:
    if st.session_state.step > 1:
        if st.button("⬅️ Previous Step", use_container_width=True):
            st.session_state.step -= 1
            st.rerun()

with col_next:
    if st.session_state.step < 4:
        if st.button("Next Step ➡️", type="primary", use_container_width=True):
            st.session_state.step += 1
            st.rerun()
