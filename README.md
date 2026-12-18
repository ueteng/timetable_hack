# TimeTable Studio: AI Timetable Generator & Assistant

Builds clash-free weekly university timetables from one Excel workbook with Google OR-Tools
CP-SAT, through a Streamlit app.

## Starting point (pre-hackathon work)

This first commit is the **work done before the hackathon**, declared openly:

- the timetabling engine (`core/`): workbook reader, pre-check, CP-SAT model and solver
  modes (Room Planning, Brand New Run, Re-run, Relabelling), exporters, independent audit,
  run history;
- the current Streamlit wizard (`app.py`) and the docs in `docs/`;
- an example input, `examples/example_bsee.xlsx`: a **made-up** Electrical Engineering
  program (BSEE, 8 semesters, 218 sessions). All names in it are invented
  (`examples/make_example.py` builds it).

Everything in later commits is built during the hackathon: the new web app layout,
per-visitor workspaces, the coordinator toolbox, the generative-AI assistant, and the
deployment. The commit history shows each step.

## Try it with the example

```bash
cp examples/example_bsee.xlsx timetable_input.xlsx
```

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Run the app

```bash
.venv/bin/streamlit run app.py
```

1. **Upload & settings**: upload `timetable_input.xlsx` (or download a blank template), run the **pre-check**, set hours, working days and penalties, then **Save Configuration**.
2. **Run scheduler**: live log. *Stop & Save Solution* keeps the best timetable so far.
3. **Export & verify**: download the outputs and run the independent audit.
4. **Tools**: clash finder, enrollment feasibility, and lock-row generator.

## Workspaces (one per visitor)

Each visitor of the web app gets their own folder under `workspaces/` (or the folder in
`TIMETABLE_WORKSPACES`), started from the example workbook. Its id is kept in the address
(`?ws=...`), so a refresh or bookmark returns to it; no login is needed. Workspaces not opened
for 3 days are removed (`TIMETABLE_WORKSPACE_DAYS`). The solver runs as its own process inside
the visitor's folder, so visitors never see each other's files.

## Command line

```bash
.venv/bin/python core/scheduler.py          # run with config.json and timetable_input.xlsx
.venv/bin/python -m core.verifier           # audit semester_timetable.xlsx
.venv/bin/python -m core.workbook_writer --blank template.xlsx   # empty input workbook
```

## Outputs

| File | Contents |
|---|---|
| `semester_timetable.xlsx` | One row per session: time, room, teacher, notes (e.g. "ROOM NEEDED") |
| `Master_Timeline_Schedule.xlsx` | One sheet per day, rooms × time grid |
| `interactive_timetable.html` | Filterable, printable timetable |
| `log.txt` | Pre-check report, solver progress, penalty breakdown, room/changes reports |
| `precheck_report.txt` | The pre-check report on its own |

## Documentation

- [docs/INPUT_FORMAT.md](docs/INPUT_FORMAT.md): every sheet and column, how to write times, teacher availability, locks
- [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md): pipeline, hard and soft rules, modes, recent changes
- [docs/GUI_UX_REVIEW.md](docs/GUI_UX_REVIEW.md): review of the app and ideas for a dashboard
