"""Builds Settings from config.json (written by the app) and, for the new
workbook, its Settings sheet (institutional rules)."""
import os
from core.config_loader import load_config
from core.input_model import Settings, TimeRule
from core import timeparse as tp


def settings_from_config(config=None):
    if config is None:
        config = load_config()
    s = Settings()
    s.schedule_mode = config.get("schedule_mode", s.schedule_mode)
    s.start_hour = int(config.get("start_hour", s.start_hour))
    s.end_hour = int(config.get("end_hour", s.end_hour))
    s.working_days = list(config.get("working_days", s.working_days))
    s.theory_splits = {
        1: list(config.get("theory_1_split", s.theory_splits[1])),
        2: list(config.get("theory_2_split", s.theory_splits[2])),
        3: list(config.get("theory_3_split", s.theory_splits[3])),
    }
    s.teacher_rest_slots = int(config.get("teacher_rest_slots", s.teacher_rest_slots))
    s.max_virtual = int(config.get("MAX_VIRTUAL", s.max_virtual))
    s.gap_threshold_slots = int(config.get("GAP_THRESHOLD_SLOTS", s.gap_threshold_slots))
    s.solver_max_time = float(config.get("solver_max_time", s.solver_max_time))
    s.solver_max_minutes = float(config.get("solver_max_minutes", s.solver_max_minutes))
    s.solver_workers = int(config.get("solver_workers", s.solver_workers))
    if os.environ.get("TIMETABLE_SOLVER_WORKERS"):     # the host may cap it for everyone
        cap = int(os.environ["TIMETABLE_SOLVER_WORKERS"])
        s.solver_workers = min(s.solver_workers, cap) if s.solver_workers else cap
    s.planning_spare_check = bool(config.get("planning_spare_check", s.planning_spare_check))
    s.rerun_baseline = str(config.get("rerun_baseline", s.rerun_baseline) or "")
    s.rerun_keep = bool(config.get("rerun_keep", s.rerun_keep))
    for key in list(s.penalties):
        s.penalties[key] = config.get(f"penalty_{key}", s.penalties[key])
    return s


# Settings sheet: "Setting" name -> (attribute, parser). Names are matched
# case-insensitively and ignoring spaces, so "Regular Daily Cap" works.
def _parse_breaks(value):
    rules = tp.parse_time_spec(value)
    for r in rules:
        if r["start"] is None:
            raise ValueError("a break needs a time range, e.g. 'Fri 13:00-14:00'")
    return [TimeRule(r["day"], r["start"], r["end"]) for r in rules]


SHEET_SETTINGS = {
    "departmentname": ("department_name", lambda v: str(v).strip(), "Title printed on the exported timetables"),
    "breaks": ("breaks", _parse_breaks, "No class may start inside these times, e.g. 'Fri 13:00-14:00'. Blank = no breaks"),
    "labsmayspanbreak": ("labs_may_span_break", tp.parse_bool, "Yes = a lab may run through a break if it ends by the break's end (e.g. Friday 11:00-14:00 lab)"),
    "regulardailycap": ("regular_daily_cap", int, "Max sessions a day for a regular teacher (soft)"),
    "visitingdailycap": ("visiting_daily_cap", int, "Max sessions a day for a visiting teacher (soft)"),
    "heavyloadsessions": ("heavy_load_sessions", int, "A regular teacher with at least this many sessions a week counts as heavy-load"),
    "heavyloaddailycap": ("heavy_load_daily_cap", int, "Max sessions a day for a heavy-load teacher (soft)"),
    "morningcutoff": ("morning_cutoff", tp.parse_time, "Classes starting at or after this time are 'afternoon' for Prefer Morning"),
    "oversizefactor": ("oversize_factor", float, "A room bigger than this many times the section size is penalised as oversized"),
}


def sheet_setting_defaults():
    """Rows (name, value, description) for writing a fresh Settings sheet."""
    d = Settings()
    return [
        ("Department Name", d.department_name, SHEET_SETTINGS["departmentname"][2]),
        ("Breaks", tp.format_time_spec([vars(b) for b in d.breaks]), SHEET_SETTINGS["breaks"][2]),
        ("Labs May Span Break", "Yes" if d.labs_may_span_break else "No", SHEET_SETTINGS["labsmayspanbreak"][2]),
        ("Regular Daily Cap", d.regular_daily_cap, SHEET_SETTINGS["regulardailycap"][2]),
        ("Visiting Daily Cap", d.visiting_daily_cap, SHEET_SETTINGS["visitingdailycap"][2]),
        ("Heavy Load Sessions", d.heavy_load_sessions, SHEET_SETTINGS["heavyloadsessions"][2]),
        ("Heavy Load Daily Cap", d.heavy_load_daily_cap, SHEET_SETTINGS["heavyloaddailycap"][2]),
        ("Morning Cutoff", d.morning_cutoff, SHEET_SETTINGS["morningcutoff"][2]),
        ("Oversize Factor", d.oversize_factor, SHEET_SETTINGS["oversizefactor"][2]),
    ]


def apply_sheet_settings(settings, rows, issues):
    """rows: [(where, name, value)]"""
    for where, name, value in rows:
        key = "".join(ch for ch in str(name).lower() if ch.isalnum())
        if key not in SHEET_SETTINGS:
            issues.warning(where, f"Unknown setting '{name}' ignored. Known: {', '.join(n for n, _, _ in sheet_setting_defaults())}")
            continue
        attr, parser, _ = SHEET_SETTINGS[key]
        if tp.is_blank(value):
            if attr == "breaks":
                settings.breaks = []
            continue
        try:
            setattr(settings, attr, parser(value))
        except (ValueError, TypeError) as e:
            issues.error(where, f"Setting '{name}': {e}")
