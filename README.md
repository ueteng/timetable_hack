# 📅 TimeTable Studio: AI Timetable Generator & Assistant

**Clash-free university timetables in minutes, the fewest rooms you really need, and an AI
coordinator that answers the everyday questions in plain words.**

| | |
|---|---|
| 🌐 **Live app** | https://timetable-studio-ai.streamlit.app |
| 💻 **Code** | https://github.com/ueteng/timetable_hack |
| 📄 **Docs** | [PRD](docs/PRD.md) · [How it works](docs/HOW_IT_WORKS.md) · [Input format](docs/INPUT_FORMAT.md) |

Open the live app: you get your own private workspace, already filled with a realistic
(made-up) example: an Electrical Engineering program, 8 semesters, 23 sections, 218 classes a
week, 42 teachers and 19 rooms, with a finished timetable and room plan to explore.

## The problem

Every semester, a department coordinator builds the timetable by hand in a spreadsheet:
hundreds of classes, teachers with limits, shared labs with special equipment, weekend
sections, combined classes. It takes weeks, clashes slip through, and every change (a teacher
leaves, a student repeats a course) breaks it again. Meanwhile the university cannot answer a
simple planning question: *how many rooms and labs do we actually need?*

## What TimeTable Studio does

| | |
|---|---|
| 🚀 **Generates the timetable** | From one Excel workbook (rooms, curriculum, teachers, rules), an optimiser places every class with **no teacher, room or section clash**, respecting availability, lab equipment, weekend sections, combined and shared classes and fixed times. A first complete timetable comes in seconds; it then keeps improving quality (fewer gaps, single-class days) and shows how close it is to the **proven best possible**. |
| 🏗️ **Plans rooms** | Finds the fewest theory rooms and labs of each kind the curriculum needs. In the example: **11 rooms instead of the 19 listed, a proven minimum.** |
| 📅 **Shows it clearly** | Colour-coded week grids for every section, teacher and room; Excel exports; an interactive HTML timetable that works offline. An independent audit re-checks every rule. |
| 🧰 **Coordinator toolbox** | Clash finder, enrolment options for repeating students (every combination of sections that fits, and what to drop if none does), free time slots for make-up classes, free rooms. |
| 🤖 **AI assistant (GenAI)** | Ask in plain words: *"Can a BSEE 5 A student also take Microcontrollers and IC?"*, *"When are BSEE 3 A and Dr. Rabia free for 90 minutes?"*, *"Dr. Farah can't teach Thursday mornings: add that rule."* The model answers by **calling the toolbox on your data**, so facts come from the timetable, not from guesses, and every lookup is listed. Plain-word rules become workbook changes you apply with one click. |
| 🔁 **Handles change** | Re-run keeps the published timetable as stable as possible; run history with labels; relabel teachers without re-solving. |

## How it works

```mermaid
flowchart LR
    U([Coordinator<br/>browser]) -->|pages, chat| APP[Streamlit app<br/>app.py + wizard.py]
    APP -->|one folder per visitor| WS[(Workspace<br/>workbook, settings,<br/>results, run history)]
    APP -->|start / stop| SOLVER[Solver process<br/>core/scheduler.py]
    SOLVER --> CPSAT[Google OR-Tools<br/>CP-SAT optimiser]
    SOLVER <-->|reads inputs, writes timetable,<br/>room plan, live progress| WS
    APP --> TOOLS[Toolbox<br/>core/toolbox.py]
    TOOLS -->|reads| WS
    APP -->|question + tool list| LLM[LLM via Groq API<br/>tool calling]
    LLM -->|tool calls| AST[Assistant<br/>core/assistant.py]
    AST -->|runs| TOOLS
    AST -->|results| LLM
    LLM -->|answer| APP
    AST -->|proposed rule,<br/>applied on click| WS
```

1. **Inputs**: one Excel workbook. A pre-check finds unknown names, impossible rules and
   overloaded teachers or rooms before solving, and estimates the rooms needed from hours alone.
2. **Optimiser**: the rules become a constraint model (interval variables, no-overlap per
   teacher, room and section, room choices by equipment, weighted soft rules) solved by
   **Google OR-Tools CP-SAT**. A smaller model finds a first timetable quickly; the full model
   then improves it, and its lower bound proves how good the result is.
3. **Results**: timetables and room plans are written to the visitor's workspace, audited
   independently, and kept in the run history.
4. **Assistant**: the language model gets the question and eight tools (overview, week of a
   section/teacher/room, clashes, enrolment options, free slots, free rooms, timetable quality,
   propose a workbook change). It decides which to call; the app runs them on the workspace's
   data and returns the results; the model writes the answer.

## Technology

| Layer | Tools |
|---|---|
| Optimisation | Python, Google OR-Tools CP-SAT (constraint programming) |
| Data | Excel workbook (openpyxl, pandas) |
| Web app | Streamlit, per-visitor workspaces (no login) |
| Generative AI | LLM through Groq's OpenAI-compatible API with tool calling (default `openai/gpt-oss-120b`, falls back to other Groq models) |
| Hosting | Streamlit Community Cloud, deployed from this GitHub repository |

## Run it yourself

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
GROQ_API_KEY=your_key .venv/bin/streamlit run app.py    # the key is only needed for the assistant
```

On Streamlit Community Cloud, put `GROQ_API_KEY = "..."` in the app's **Secrets** (optionally
`GROQ_MODEL`). `TIMETABLE_SOLVER_WORKERS` caps the solver's CPU workers for a whole host.

Command line, without the app (in a folder with `timetable_input.xlsx` and `config.json`):

```bash
.venv/bin/python core/scheduler.py          # build a timetable (or room plan, per config.json)
.venv/bin/python -m core.verifier           # audit semester_timetable.xlsx
.venv/bin/python -m core.workbook_writer --blank template.xlsx   # empty input workbook
```

## Project structure

| Path | What |
|---|---|
| `app.py` | Entry point: gives each visitor a workspace, then builds the page |
| `wizard.py` | The pages: Dashboard, Inputs, Run, Timetables, Toolbox, Assistant, Results, History |
| `core/assistant.py` | AI assistant: tools, tool-calling loop, workbook changes |
| `core/toolbox.py` | Clashes, enrolment options, free slots and rooms, weeks |
| `core/progress.py` | Reads the solver's output for the live progress panel |
| `core/weekgrid.py`, `core/minicss.py` | Week grids; built-in styles for the offline HTML |
| `core/workspace.py` | Per-visitor folders |
| `core/model.py`, `core/planning.py`, `core/scheduler.py` | CP-SAT model, room planning, orchestration |
| `core/readers/`, `core/precheck.py`, `core/verifier.py`, `core/exporters.py` | Input, checks, audit, exports |
| `examples/` | The made-up BSEE workbook, its builder, and the ready demo results |

## Pre-hackathon work, declared

The first commit ("Starting point… (pre-hackathon)") is work done before the hackathon: the
timetabling engine in `core/` (reader, pre-check, CP-SAT model and modes, exporters, audit,
run history), the earlier Streamlit wizard, the docs, and the made-up example workbook.

Built during the hackathon (see the commit history): per-visitor workspaces, the coordinator
toolbox and its fixes, the new layout with Dashboard and week grids, the live progress panel,
the **AI assistant**, the offline HTML export, the demo results, hosting limits, deployment and
these documents.

All names in the example are invented.
