# How the timetable is built

## Pipeline

```
config.json ──┐
              ├─► read inputs ─► pre-check ─► build CP-SAT model ─► solve ─► reports ─► export
Excel file(s) ┘   (readers/)     (precheck)    (model)                       (scheduler) (exporters)
```

| Step | Module | What happens |
|---|---|---|
| Settings | `core/settings.py` | Defaults ← `config.json` (from the app) ← workbook `Settings` sheet |
| Read | `core/readers/workbook.py` (+ `common.py`, `table.py`) | Excel → one `ProblemInput` (`core/input_model.py`). Values parsed by `core/timeparse.py`; every bad cell becomes an Issue with its address |
| Events | `core/events.py` | Each course section becomes sessions (events). Each event's possible start times and rooms are worked out here |
| Pre-check | `core/precheck.py` | Finds unknown names, impossible locks, workload problems. Errors stop the run; warnings are shown. Saved to `precheck_report.txt` |
| Model | `core/model.py` | CP-SAT variables, hard rules and weighted soft rules |
| Run | `core/scheduler.py` | Orchestrates everything, prints a "rooms needed" and (re-run) "changes" report, writes the outputs |
| Export | `core/exporters.py` | `semester_timetable.xlsx`, `Master_Timeline_Schedule.xlsx`, `interactive_timetable.html` |
| Audit | `core/verifier.py` | Re-reads the timetable and checks every hard rule independently of the solver (app Step 3) |
| Write | `core/workbook_writer.py` | Blank template; writes a ProblemInput back to a workbook |
| App | `app.py` | Streamlit wizard: upload & settings → run → download & audit → clash tools |

## Time grid

Days are cut into 30-minute **slots** from the start hour to the end hour (08:00–17:00 = 18
slots a day). All seven days are on the grid; days outside the working days are allowed but
penalised. Slot number = day × slots-per-day + slot-in-day.

## Events (sessions)

For every course section:

- **Theory**: if it has a theory teacher and credits > 0, the credits are split into
  sessions using the app's *Credit Mappings*: 3 credits → `3, 3` (two 90-minute sessions),
  2 → `4` (one 2-hour session), 1 → `2` (one hour).
- **Lab**: if it has a lab teacher, one session per entry in Lab Contact Hours (`3` → one
  3-hour lab).

Event IDs look like `BSEE_S1_Calculus_SecA_theory_sess1`. Keep this format: re-run mode and
relabelling match old timetables by ID.

## Where an event may start (computed before solving)

Starting from every slot where the session fits inside the day, these filters are applied in order:

1. **Breaks**: cannot start inside a break or run through it. A lab may run through it if
   *Labs May Span Break* is on and it ends by the break's end.
2. **Cohort allowed times**: the whole session must fit inside the section's allowed times.
3. **Teacher times**: outside the teacher's Unavailable times and, if they have Available times, inside them.
4. **Time locks**: Fixed = exactly that slot; Window = inside one of the windows.
5. **Back-to-back pairs**: the first session's start must leave room for the second
   directly after it.

If nothing is left, the pre-check reports which filter removed the last option.

## Hard rules (always satisfied)

- A room, a teacher, or a section never has two sessions at once.
- A section is only placed in an allowed room (type / lab type / explicit list, capacity) that
  is open: not unavailable, and on Saturday/Sunday only if the room's Weekend Days allow it.
- Sessions of the same course section and type are on different days (except back-to-back pairs).
- Regular teachers get at least *Teacher Rest Buffer* (default 1 hour) between classes on the
  same day. Visiting teachers are exempt.
- Back-to-back pairs: same day, the second starting when the first ends.
- Shared courses do not clash with their target sections.

## Soft rules (penalties, weights set in the app)

The solver minimises the sum of *count × weight*:

| Penalty | Counts | Default weight |
|---|---|---|
| Virtual room | each virtual room needed (most virtual sessions of one type at the same time) | 10000 |
| Room under-use | theory slots that could have used real theory rooms but didn't (sessions whose room list has no theory room are not counted) | 500 |
| Stability (re-run mode) | each session moved or re-roomed vs. the previous timetable | 5000 |
| Non-working day | each class on a day outside the working days | 100 |
| Teacher daily limit | each teacher-day over the cap (Settings sheet) | 100 |
| Isolated day | each section-day with just one class | 50 |
| Teacher preference | each class in the afternoon for a "prefer morning" teacher, or on an avoided day | 50 |
| Large gap | each pair of a section's classes on one day with a gap over the threshold (default 2 h) | 20 |
| Back-to-back classes | each pair of a section's classes with no break between them | 15 |
| Oversized room | each class in a room more than *Oversize Factor* × its size | 10 |

Each new solution is printed with this breakdown in the log.

## Room planning estimate (in the pre-check)

The pre-check ends with a table of the fewest rooms of each kind the curriculum could fit in,
from hours alone: theory rooms, all labs, and labs with each equipment item (IT, circuits, …).

- One room offers the working days' hours minus breaks (49 h a week at 08:00-18:00, Mon-Fri,
  with the Friday break). Labs may also use the break if *Labs May Span Break* is on.
- Sessions may use the working days; sections with a Cohorts rule use their allowed times
  instead (e.g. the weekend). Teacher unavailability, breaks and locks are taken into account.
- For a group of sessions: rooms ≥ hours needed ÷ hours the group could use. The groups tried
  are all sessions of the kind, those limited to the working days, and those of restricted
  cohorts; the table shows the largest result.
- Labs are counted per equipment item, so the figures hold however the items are later combined
  in labs ("at least 4 labs with IT").

It is a **minimum**: clashes between sections and teachers can only raise it. Room Planning mode
(below) finds the real number with the solver. Real rooms are not used for the estimate; the
"Have now" column is only for comparison. Curriculum room lists (Theory Rooms / Lab Rooms) are
ignored here.

## Modes

- **Room Planning**: how many classrooms and labs of each kind the curriculum needs (see below).
  Writes to the `room_planning/` folder; the real timetable files are not touched.
- **Brand New Run**: solve from scratch.
- **Re-run (Minimize Changes / Stable Update)**: stays as close as possible to an earlier
  timetable after input changes (`core/rerun.py`).
  - **Stay close to**: a run from the run history (label the published one, e.g. "Published
    v1.9", in Step 3), or the current `semester_timetable.xlsx`.
  - **Matching**: sessions are matched by Event ID; then by the same ID apart from case and
    spaces; then, if unique, by program, semester, section, type, session number, teacher and
    length (this catches a renamed course alias). The log lists sessions matched that way,
    sessions with no match (placed freely) and baseline sessions that no longer exist.
  - **Penalise changes** (default): the old timetable is the starting hint and every moved or
    re-roomed session costs the stability penalty, so things move only if that scores better.
  - **Keep what still fits** (checkbox): every session whose old time and room are still allowed
    (teacher times, cohorts, locks, breaks, room rules) and that does not clash with another kept
    session under the current inputs is fixed there. Only the rest may move; the log lists them
    with the reason. If they cannot be placed around the kept ones, the run says so: untick the
    box and run again.
- **Relabelling Mode**: no solving (`core/relabel.py`). Replaces teacher names using the
  *New Theory/Lab Teacher* columns and re-exports; times and rooms do not change. Then:
  - lists every session relabelled, and entries that matched no session (renamed course?);
  - audits the timetable and reports the problems the new names cause: clashes with their
    other classes, times they are unavailable, rest gaps, more classes a day than the cap;
    other audit problems are only counted, as relabelling did not cause them;
  - notes new names missing from the Teachers sheet (treated as available any time).
  When the change is final, Step 3's *Copy new names* button (or `python -m core.relabel --copy`)
  moves the names into *Theory/Lab Teacher*, clears the New columns and keeps a dated copy of the
  workbook (`timetable_input_before_relabel_<date>.xlsx`); download the workbook and replace
  your own copy. Room types for the export come from the Rooms sheet.

## Run history

Every finished run (any mode, including stopped runs that saved a timetable) is copied to
`runs/<date>_<time>_<mode>/`: the output files, `log.txt`, `config.json`, the input workbook,
the pre-check report and `run.json` (mode, time, Re-run baseline and number of kept sessions).
Step 3 lists the runs, lets you label one (`label.txt`) and download its files. A Re-run can
stay close to any of them. The folder is not tracked by git; delete old runs by hand.

## Room Planning mode

Answers "what is the fewest rooms of each kind that all classes fit in, with every rule about
people kept?" before (or instead of) assigning real rooms. Code: `core/planning.py`.

**What it uses and ignores.** The real rooms are not used. Every session goes into a room
*kind*: one kind of theory room, and kinds of lab. All rules about people stay hard: teachers'
times, sections, cohorts, locks, shared courses, rest gaps, sessions of a course on different
days. Classes stay on the working days (weekend cohorts keep their own times), so the plan cannot
"save" rooms by using Saturday. Ignored: room lists on Curriculum rows, capacities (combined
classes are taken as ~50 students or online), room closures, and the virtual-room, oversized,
under-use and non-working-day penalties.

**Lab kinds**, chosen automatically:

| Source | When | Kinds |
|---|---|---|
| B | the LabKinds sheet has rows | the kinds you list, each with its equipment and an optional weight |
| C | otherwise, labs exist in Rooms | one kind per distinct equipment set of today's labs |
| A | no labs in Rooms at all | one kind per Lab Type the courses ask for |

A lab session may use any kind that has everything its Lab Type needs (no Lab Type = any lab).
If no kind covers a need, a kind is added for it and the report says so. The solver never
invents combinations of equipment.

**Stages** (the effort and real-time limits are shared between them):
1. **Fewest rooms**: minimise the weighted count of rooms of every kind. Between plans with the
   same count, labs with less equipment are preferred, so a lab that has everything does not
   absorb every course. The pre-check estimate is added as a proven lower bound per kind.
2. **Best timetable with exactly those rooms**: the usual quality penalties (gaps, isolated
   days, back-to-back, daily limits, preferences).
3. *(optional, "spare room" checkbox)* the same with one more room of each kind used, to show
   what a spare room buys in quality.

**Report** (log and `room_plan.xlsx`): rooms needed per kind, the hours-only minimum ("= minimum"
when they match, i.e. proven), today's count, booked hours, use of the planned rooms (%), hours
a week when every room of the kind is busy, per equipment item totals, whether the total is a
proven minimum, and the quality penalty. The full list of busiest times is on its own sheet. The
planned timetable (rooms named "Theory room 1", "Lab [general+it] 2", …) is exported to the same
folder, with the usual three files.

**Reading it.** At the minimum every room is full at the busiest hours, with no slack for
make-up classes or changes; consider one spare room of each kind (stage 3 shows its effect). The
plan is about the rules as given: it does not promise that today's actual rooms, with their
weekend days and closures, work — the Brand New Run answers that.

## Stopping early

**Stop & Save Solution** in Step 2 sends Ctrl+C. The solver stops and the best timetable found
so far is exported. The optional **Real-time limit (minutes)** in Step 1 does the same
automatically after that many minutes.

## Changes made in December 2026 (refactor)

- Inputs are read by header name; a new single-workbook format. Since 17 Dec 2026 the workbook is
  the only input. Since 18 Dec 2026 the old three-file format is removed entirely (reader and
  converter); the last three-file inputs are kept only in `../TIMETABLING_BACKUP/`.
- Pre-check report (unknown names, bad cells, impossible sessions, workload vs. available time
  for every teacher and restricted section, room-group capacity) replaces the hard-coded checks.
- Bug fixes:
  - The back-to-back penalty was never applied. It is now.
  - "Prefer morning" compared absolute slot numbers, so it only worked on Mondays. It is now per day.
  - Room restrictions were applied twice, which removed the virtual-room fallback.
  - The app reset `config.json` to defaults on every new browser session.
  - Exports and the verifier assumed 08:00–17:00.
- Window locks with a Session number now apply only to that session.
- Removed dead code: the duplicate penalty recalculation and duplicated log lines.
- The hard-coded Friday prayer break, daily caps, morning cutoff, department name and the
  weekend section D check are now in the Settings / Cohorts sheets.
- The solver limit keeps its old meaning: CP-SAT "deterministic time" (effort units, not
  seconds). On this data one unit can take 10–30 s or more of real time. There is a new
  optional **Real-time limit (minutes)** that stops the run and saves the best timetable.
- Faster model: virtual rooms are one shared pool per type (a cumulative constraint counts
  how many are needed; names REQUIRED_NEW_n are given after solving), and the gap,
  back-to-back and daily-cap penalties are now exact both ways. A penalty set to 0 is not
  built at all. On the December data the first timetable appears in about 1 minute
  (before: about 2 minutes).
- Labs can list several equipment types (`IT, general`); a course's Lab Type is the equipment it
  needs, and its labs may use any lab that has it. The Curriculum accepts an optional `Theory Sessions`
  column (exact theory lengths, e.g. `1.5, 1`).
- Theory Teacher / Lab Teacher may name several teachers, one per session (`A; B`), for courses
  whose weekly sessions are split between teachers.
