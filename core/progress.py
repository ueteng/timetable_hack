"""Reads the scheduler's console output and sums it up for the app's progress panel:
what it is doing now, every solution's penalty and the proven floor (for a chart), the
latest penalty breakdown, and how the run ended."""
import re

_SOL = re.compile(r"Solution #(\d+) at (\d+)s \| Total penalty: (\d+) \| proven floor: (\d+)")
_PLAN_ROOMS = re.compile(r"🏗️ Solution #(\d+) \| rooms: (\d+)")
_PLAN_QUALITY = re.compile(r"🎉 Solution #(\d+) \| quality penalty (\d+)")
_TERM = re.compile(r"[├└]── (.+?): (\d+) × (\d+) = (\d+)(?: \(at least (\d+) unavoidable\))?")
_STATUS = re.compile(r"Solver status: (\w+) after ([\d.]+)s, (\d+) solution")
_FIRST = re.compile(r"First timetable found after (\d+)s")


def summarise(log):
    out = {"phase": "Starting", "points": [], "rooms": [], "quality": [], "breakdown": [],
           "status": None, "error": None, "notes": [], "planning": False, "finished": False,
           "first_after": None, "saved": None}
    term_block = []
    for line in log.splitlines():
        s = line.strip()
        if "PRE-CHECK REPORT" in s:
            out["phase"] = "Checking the inputs"
        elif "Pre-check passed" in s:
            out["phase"] = "Inputs checked"
        elif s.startswith("❌"):
            out["error"] = s.lstrip("❌ ").strip()
        elif "Building model" in s or "Building planning model" in s:
            out["phase"] = "Building the model"
        elif "Room Planning:" in s and s.startswith("🏗️"):
            out["planning"] = True
        elif "Finding a first timetable" in s:
            out["phase"] = "Finding a first timetable"
        elif (m := _FIRST.search(s)):
            out["first_after"] = int(m.group(1))
            out["phase"] = "Improving the timetable"
        elif "Stage 1" in s and "fewest rooms" in s:
            out["phase"] = "Stage 1: finding the fewest rooms"
        elif "Stage 2" in s:
            out["phase"] = "Stage 2: best timetable with those rooms"
        elif "Stage 3" in s:
            out["phase"] = "Stage 3: trying one spare room of each kind"
        elif (m := _SOL.search(s)):
            out["points"].append({"solution": int(m.group(1)), "seconds": int(m.group(2)),
                                  "penalty": int(m.group(3)), "floor": int(m.group(4))})
            term_block = []
            if out["phase"] in ("Starting", "Inputs checked", "Building the model", "Finding a first timetable"):
                out["phase"] = "Improving the timetable"
        elif (m := _PLAN_ROOMS.search(s)):
            out["rooms"].append({"solution": int(m.group(1)), "rooms": int(m.group(2))})
        elif (m := _PLAN_QUALITY.search(s)):
            out["quality"].append({"solution": len(out["quality"]) + 1, "penalty": int(m.group(2))})
        elif (m := _TERM.search(s)):
            term_block.append({"Penalty": m.group(1), "Count": int(m.group(2)), "Weight": int(m.group(3)),
                               "Points": int(m.group(4)),
                               "Unavoidable": int(m.group(5)) if m.group(5) else None})
            out["breakdown"] = list(term_block)
        elif (m := _STATUS.search(s)):
            out["status"] = {"status": m.group(1), "seconds": float(m.group(2)), "solutions": int(m.group(3))}
        elif s.startswith("ℹ️"):
            out["notes"].append(s.lstrip("ℹ️ ").strip())
        elif "Run saved in run history" in s:
            out["saved"] = s.split(":", 1)[-1].strip()
            out["finished"] = True
        elif "Room plan saved" in s:
            out["finished"] = True
    if out["error"] and not out["points"]:
        out["phase"] = "Stopped: " + out["error"]
    elif out["finished"]:
        out["phase"] = "Finished"
    return out
