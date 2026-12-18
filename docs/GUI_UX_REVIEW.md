# App review: GUI and UX (17 Dec 2026)

An analysis only; nothing here has been changed yet. It covers `app.py` (the Streamlit wizard)
and the `interactive_timetable.html` it produces, as read in the code and in a running copy.

## Summary

The app does its job: it follows the real workflow (inputs → run → check → tools), and its
best parts are the pre-check, the live run with Stop & Save, the independent audit, and the
Step 4 tools. Its weaknesses are less about looks than about **visibility and safety**:

- **The results are not shown in the app.** You download files to see the timetable.
- **A run's progress is a raw log.** There is no score, chart or time bar.
- **Files are shared and overwritten.** Uploads and outputs go straight into the project folder,
  with no history.

A more dashboard-like app is worth it. The most useful part is not decoration: it is an
overview page, an in-app timetable view, and a run history.

## What works well

| Area | Why it is good |
|---|---|
| Four-step wizard | Matches how the department works; easy to learn |
| Pre-check in Step 1 | Finds input mistakes, with sheet and cell, before a long run |
| Live log and Stop & Save | Long runs can be watched and stopped without losing the best timetable |
| Independent audit (Step 3) | Checks the result separately from the solver; a real safeguard |
| Step 4 tools | Clash finder, enrolment feasibility and lock generator answer real questions from students and staff |
| Interactive HTML | Already a good timetable viewer: day tabs, filters by program, semester, section and teacher, printing |
| Blank template | A new department can start from an empty workbook with the ReadMe |

## Problems found

### Correctness and safety (worth fixing first)

1. **Uploading overwrites the project's `timetable_input.xlsx` straight away**, and again on
   every page refresh while the file stays in the upload box. There is no backup and no
   confirmation, and that file is tracked in git.
2. **The page shows the file on disk, not the uploaded one.** If nothing is uploaded, Step 1
   previews whatever `timetable_input.xlsx` is there, without saying which file it is or when
   it was last changed.
3. **The run is tied to the browser session.** Refreshing the page loses track of a running
   solver: it keeps running in the background, the app says "Idle", and a second run can be
   started that writes the same output files.
4. **"Completed" is shown whatever happened.** A crash (non-zero exit code) and a failed stop
   are both reported as completed.
5. **Unsaved settings are easy to miss.** The run uses `config.json`, so settings changed in
   Step 1 but not saved are silently ignored. Nothing shows that there are unsaved changes.
6. **Outputs have no run identity.** Steps 3 and 4 read whatever output files are on disk.
   Nothing says which run, inputs or settings they came from, or whether the inputs changed since.

### Efficiency

7. **The live log is redrawn in full every 0.4 seconds** inside an HTML frame. A 12-minute run
   writes about 1,500 lines, so the page gets heavier as the run goes on. The log is also not
   HTML-escaped (a `<` in a name or message would break the display).
8. **Step 4 re-reads `semester_timetable.xlsx` on every interaction.** That's fine at this
   size, but a cached read would make the tools snappier.

### Clarity

9. **Settings mix units.**
   - Session lengths and the rest buffer are in 30-minute slots ("3, 3"), while the workbook
     uses hours ("1.5, 1.5").
   - There are two time limits: "effort units" and real minutes.
   - All 14 penalty weights sit in one flat list, with internal names ("Hyperparameters",
     "Fatigue Penalty").
10. **Step 3 shows only part of the score.** It shows 4 metrics out of the 10 penalty terms the
    solver optimises. The Friday 11:00-14:00 lab check is specific to this institution and is
    always shown.
11. **Step 1 is a long page.** It holds upload, the blank template, pre-check and three tabs of settings.
12. **Navigation is doubled:** the sidebar radio and the Previous/Next buttons. Neither shows
    progress (inputs OK? run done? audit passed?).

### Appearance and maintenance

13. **The title's colour is hard-coded dark navy**, so it almost disappears in Streamlit's dark
    theme.
14. **Labels get cut off at narrower widths.** Examples: the download buttons, and metric names
    like "Non-Working Day S…".
15. **The workbook preview shows "Unnamed: 1"** as a column header on the ReadMe sheet.
16. **`use_container_width` is deprecated** (21 uses). Streamlit warns about it now and will
    remove it later.
17. **The interactive HTML loads Tailwind and its fonts from the internet.** On a computer
    without internet, it opens unstyled.

## Making it more dashboard-like

Ideas in order of usefulness. They keep the current features and the Excel workbook as the
source of truth.

### A. Overview page (new home)

One screen that answers "where do we stand?":
- **Inputs:** the workbook's name and date; counts of sessions, courses, rooms and teachers;
  pre-check status (errors and warnings).
- **Last run:** when it ran, status, best score, virtual rooms used, run time.
- **Audit:** passed or failed, with a link to the details.
- **Warnings** when something is out of date (for example, the inputs changed after the last run).

### B. Live run panel

- **A score chart:** best penalty over time, read from the "Solution #n | Total penalty" lines
  the solver already prints.
- **A bar for each penalty term** of the current best solution, so you can see what is costing
  the most.
- **Time used out of the time limit,** as a progress bar.
- The raw log in a collapsed panel, showing only the last 200 lines.

### C. Timetable viewer inside the app

- Embed the existing interactive HTML, or draw a native week grid.
- Views by **section, teacher and room**, with a quick search.
- Click a session to see its details: course, teacher, room, why it's there (lock, cohort rule).

### D. Analysis views

- **Room use:** a heatmap of each room by day and hour; labs and theory rooms shown separately.
- **Teacher load:** hours per day, gaps and back-to-back classes per teacher.
- **Section quality:** isolated days, long gaps and late finishes per section.
- **Penalty breakdown:** all 10 terms, each with the list of sessions behind it.

### E. Issues explorer

Pre-check and audit results as one filterable table (severity, sheet, row, message) instead of
plain text. You could then sort by sheet and fix rows in Excel in order.

### F. Run history and comparison

- Save each run in `runs/<date-time>/`, with a copy of the inputs, settings, outputs and score.
- Pick any two runs and compare them: score, sessions moved, rooms changed. The scheduler's
  "changes" report already does part of this.
- Uploads would go into the run's folder, not over the project file. That fixes problems 1, 2
  and 6.

### G. Friendlier settings

- **Hours instead of slots,** matching the workbook.
- **One real-time limit,** with the effort limit moved to an "advanced" section.
- **Penalties grouped and explained** in plain words, perhaps with presets ("compact days",
  "teacher-friendly", "fewest changes").
- **An "unsaved changes" badge,** or save automatically.

### H. Small in-app edits (optional, later)

Editable tables for quick fixes, such as a teacher's unavailable times or a time lock, written
back to the workbook. Excel stays the main way to edit. Worth doing only if the department finds
the round trip to Excel slow.

## Suggested order

| Stage | Contents | Effort |
|---|---|---|
| 1. Quick fixes | Problems 3-5, 7, 13-16: correct run status, escaped and shortened log, unsaved-settings badge, title colour, `width=` instead of `use_container_width`, cleaner preview | About half a day |
| 2. Safe files | Run folders with history (F), uploads into them, file names and dates shown (problems 1, 2, 6) | About 1 day |
| 3. Dashboard core | Overview page (A), live run panel (B), timetable viewer (C) | 1-2 days |
| 4. Analysis | Room and teacher heatmaps, full penalty breakdown (D), issues explorer (E) | 1-2 days |
| 5. Settings and editing | Settings rework (G), optional in-app edits (H), offline HTML (17) | 1-2 days |

## Should it stay on Streamlit?

Yes, for now. It is a single-user tool run on one computer, and Streamlit gives tables, charts,
tabs and file handling with little code. Ideas A-G all fit in Streamlit. A different framework
would only be worth it if the app becomes a shared server that many staff use at once, with
logins. That is a separate decision.
