# Product Requirements Document: TimeTable Studio

**AI Timetable Generator & Assistant** · Category: EdTech · Hackathon: PakAngels GenAI & Agentic AI, Cohort 12

Live app: https://timetable-studio-ai.streamlit.app · Code: https://github.com/ueteng/timetable_hack

---

## 1. Problem

University departments build their weekly timetables by hand, in spreadsheets, every
semester. A mid-size engineering department has 8 semesters, 20+ sections, 200+ classes a
week, 40+ teachers and around 20 rooms and labs. Coordinators spend **2 to 4 weeks** on it,
clashes (a teacher or a room in two places at once) reach students on the first day, and every
later change (a teacher leaves, a section is added, a student repeats a course) means more
manual rework. Planning questions such as *"do we need another lab?"* get answered by gut feel.

## 2. Users

| User | Needs |
|---|---|
| **Timetable coordinator** (primary) | Build a clash-free timetable fast; change it safely; answer daily questions about free times, rooms and repeating students |
| **Head of department / dean** | Know how many rooms and labs are really needed; see quality and fairness to teachers |
| **Teachers and students** (readers) | Clear week views; a timetable that does not change without reason |

## 3. Solution

One Excel workbook in (rooms, curriculum, teachers, rules), and the app produces:

1. **A complete timetable with no clashes**, from a constraint optimiser (Google OR-Tools CP-SAT).
   The first one comes in seconds, then quality keeps improving, with a proven floor showing
   how close it is to the best possible.
2. **A room plan**: the fewest rooms of each kind that can hold the whole curriculum
   (example: 11 rooms needed of 19 listed, proven minimum).
3. **Views and files**: week grids per section, teacher and room; Excel files; an interactive
   HTML timetable that works offline; an independent audit.
4. **A coordinator toolbox**: clash finder, enrolment options for repeating students, free
   slots for make-up classes, free rooms.
5. **A generative-AI assistant** that answers plain-word questions by calling the toolbox
   on the user's own data (agentic tool use), and turns plain-word rules into workbook changes
   the user applies with one click.

## 4. Requirements

### 4.1 Functional

| # | Requirement | Status |
|---|---|---|
| F1 | Read one Excel workbook (rooms, courses, teachers, cohorts, locks); blank template download | ✅ |
| F2 | Pre-check: unknown names, impossible rules, overloaded teachers/rooms, room estimate | ✅ |
| F3 | Generate a timetable with no teacher, room or section clash, respecting availability, equipment, weekend sections, combined and shared classes, fixed times | ✅ |
| F4 | Show live progress: timetables found, quality, proven floor; stop and save at any time | ✅ |
| F5 | Room planning: fewest rooms per kind, proven minimum | ✅ |
| F6 | Re-run that keeps the published timetable stable; relabel teachers without re-solving | ✅ |
| F7 | Week grids per section, teacher, room; Excel and offline HTML exports; independent audit | ✅ |
| F8 | Toolbox: clashes, enrolment options, free slots, free rooms | ✅ |
| F9 | AI assistant: plain-word questions answered from the data, every lookup listed | ✅ |
| F10 | AI assistant: plain-word rules become proposed workbook changes, applied on click, old workbook backed up | ✅ |
| F11 | Run history with labels and downloads; re-run close to any earlier run | ✅ |
| F12 | Each visitor gets a private workspace without login, kept for 3 days | ✅ |

### 4.2 Non-functional

| Area | Requirement |
|---|---|
| Correctness | Hard rules never broken; the audit re-checks independently of the solver |
| Speed | First complete timetable in under 1 minute for ~220 classes on 4 CPU cores |
| Trust in AI | The model never invents timetable facts: all facts come from tool results; changes need a human click |
| Privacy | Workspaces are isolated; the AI service receives only the question and the tool results needed for it, not the whole workbook; the API key is kept in server secrets |
| Usability | No install; works in a browser; example data preloaded; plain-language labels |
| Portability | Exports open without internet (HTML) or in Excel |

## 5. Tools & Technologies

| Layer | Choice | Why |
|---|---|---|
| Language | Python 3.12 | One language for optimiser, data and web app |
| Optimiser | Google OR-Tools CP-SAT | Free, open source, state-of-the-art for scheduling; proves bounds |
| Data | Excel via openpyxl and pandas | Coordinators already work in Excel |
| Web app | Streamlit | Fast to build, Python-only, free hosting |
| Generative AI | LLM through the Groq API (OpenAI-compatible), tool calling; default `openai/gpt-oss-120b`, fallbacks `llama-3.3-70b-versatile`, `openai/gpt-oss-20b`, `llama-3.1-8b-instant` | Fast responses, low price, open-weight models |
| Hosting | Streamlit Community Cloud from GitHub | Free, redeploys on every push |
| Version control | Git, GitHub | Public code link; history shows hackathon work |

Architecture: browser → Streamlit app → (a) solver process with CP-SAT, (b) toolbox,
(c) assistant ⇄ LLM API with tool calls → toolbox; all reading and writing one workspace
folder per visitor. Diagram in the [README](../README.md#how-it-works).

## 6. Scope

**In scope (MVP, built):** everything in section 4.1, for one department's workbook at a
time, demonstrated on a made-up 8-semester Electrical Engineering program.

**Out of scope for now:**
- user accounts, roles and permanent storage (workspaces are temporary);
- several departments sharing rooms in one model;
- exam timetables;
- student-level enrolment data (the toolbox works per section and course);
- publishing to university portals or calendars (exports are files);
- Urdu interface.

**Next (after the hackathon):** accounts and saved projects; a solver job queue; calendar
(iCal) export; teacher self-service availability forms; multi-department room sharing;
Urdu interface.

## 7. Financial analysis

### 7.1 Assumptions

- A **user** is a coordinator (or a department) using the app actively during the semester.
- Each user per month: **20 solver runs** of about 5 minutes on 4 CPU cores, and **50 assistant
  questions**.
- One assistant question uses about **12,000 input tokens** (instructions, tool descriptions,
  tool results, up to a few rounds) and **800 output tokens**.
- LLM price (Groq, `gpt-oss-120b`), taken conservatively: **$0.33 per million input tokens and
  $0.71 per million output tokens** (published rates have been between $0.15 and $0.33 input;
  check Groq's pricing page before relying on them).
- Cost per question ≈ 12,000 × $0.33/M + 800 × $0.71/M ≈ **$0.0045**.
- Compute: 20 runs × 5 min × 4 cores = **400 core-minutes ≈ 6.7 core-hours per user per month**.
  Usage peaks at the start of a semester, so capacity is sized for peaks at about 3× average.
- Cloud VM prices are typical list prices for general-purpose virtual machines (about
  $10–$20 per vCPU per month); they vary by provider and region.

### 7.2 Monthly costs

| Item | 100 users | 1,000 users |
|---|---|---|
| Assistant questions per month | 5,000 | 50,000 |
| LLM API (≈ $0.0045 / question) | ≈ $23 | ≈ $225 |
| Solver compute (core-hours) | ≈ 670 core-h | ≈ 6,700 core-h |
| Servers for the app and solver (peak-sized) | 1 VM, 8 vCPU / 16 GB ≈ $80 | 4 VMs, 16 vCPU / 32 GB + load balancer ≈ $700 |
| Storage and backups (workbooks, results) | ≈ $5 | ≈ $30 |
| Domain, e-mail, monitoring | ≈ $15 | ≈ $60 |
| **Total running cost** | **≈ $125 / month** | **≈ $1,015 / month** |
| **Cost per user** | **≈ $1.25 / month** | **≈ $1.00 / month** |

At hackathon scale the cost is **$0**: Streamlit Community Cloud is free and the Groq free tier
covers demo traffic. The free host has limited CPU, so live runs are capped at 4 solver workers
and 3 minutes by default.

The **solver**, not the AI, is the main cost. Room planning and re-runs are the heaviest jobs;
a job queue keeps peak servers small.

### 7.3 Pricing and break-even

| Plan | Price | For |
|---|---|---|
| Free | $0 | 1 workbook, runs up to 3 minutes, 20 assistant questions a month |
| Department | $15 / month per department (or ≈ PKR 4,000) | unlimited runs up to 15 min, 300 questions, saved projects, history |
| University | $150 / month, up to 15 departments | all departments, shared rooms, priority runs, support |

Revenue if 30% of users pay for the Department plan:

| | 100 users | 1,000 users |
|---|---|---|
| Paying users (30%) | 30 | 300 |
| Monthly revenue | $450 | $4,500 |
| Running cost | ≈ $125 | ≈ $1,015 |
| **Gross margin** | **≈ $325 (72%)** | **≈ $3,485 (77%)** |

Break-even on running costs: about **9 paying departments** at 100 users, about **68** at 1,000
users. Cost per user falls with scale because servers are shared and peaks overlap less.

### 7.4 Value to the customer

A coordinator spending 3 weeks on the timetable each semester, plus 2 to 3 hours a week on
changes and questions, saves roughly **100+ hours a year**. Finding that 11 rooms suffice
instead of 19 can save a building a whole floor of rooms, or postpone new construction. Both
outweigh $180 a year.

## 8. Success metrics

| Metric | Target |
|---|---|
| Time to the first complete timetable | under 1 minute |
| Clashes in published timetables | 0 (checked by the audit) |
| Coordinator time per semester | from weeks to under 1 day |
| Assistant answers backed by tool calls | 100% for timetable facts |
| Rooms identified as not needed | reported for every department |

## 9. Risks

| Risk | Mitigation |
|---|---|
| Very large or over-constrained inputs solve slowly | Pre-check flags impossible rules first; first-solution model; stop and save at any time |
| LLM gives a wrong or invented answer | Facts only from tools; every lookup shown; changes need a click and keep a backup |
| LLM service outage or model retired | Fallback list of models; the toolbox works without AI |
| Data privacy | Isolated workspaces; only needed tool results go to the LLM; option to self-host an open model |
| Free host limits | Worker and time caps; paid hosting in the plans above |
