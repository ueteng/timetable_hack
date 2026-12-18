# Input format

The scheduler reads **one workbook**, `timetable_input.xlsx`. It is the only input: the
department keeps every fact in it, each entered once.

The workbook is read **by header name**: columns can be in any order and extra columns
are ignored. Header spelling is forgiving (case, spaces and punctuation don't matter).

## Writing times and days

| What | How to write it | Examples |
|---|---|---|
| Time | `HH:MM` on the half hour. Text or real Excel time cells both work | `08:00`, `8:30`, `14:00` |
| Day | Full name or first three letters, any case | `Monday`, `mon`, `Fri` |
| Day list | Comma separated, or a range | `Sat, Sun`, `Mon-Wed` |
| Time list | Entries separated by `;` or new lines. A day without times means the whole day | `Mon-Fri 08:00-12:00; Sun`, `Fri 14:00-17:00; Sat; Sun` |
| Yes/No | `Yes`/`No`, `Y`/`N`, `1`/`0`, `TRUE`/`FALSE`. Blank = No | |

This is a fixed short notation, not free text: anything else is reported by the pre-check
with the sheet and cell, so a typo never changes the timetable silently.

| You write | It means |
|---|---|
| `Mon-Fri 08:00-12:00` | Every day Monday to Friday, 08:00-12:00 |
| `Mon, Sun 08:00-17:00` | Monday and Sunday, 08:00-17:00 (the time applies to every day of the entry) |
| `Mon; Sun` or `Sun, Mon` | Monday and Sunday, whole days |
| `Mon-Wed 08:00-12:00; Mon-Wed 14:00-18:00; Thu-Sun` | Three entries: separate entries with `;` or a new line |
| `Sun-Mon` | ❌ error: a range runs Monday → Sunday, so it would go backwards. Write `Mon, Sun` |
| `Mon 08:00-12:00, Tue 14:00-16:00` | ❌ error: a comma only separates days; use `;` between entries |
| `12-2pm` | ❌ error: use 24-hour `12:00-14:00` |

**Whole days are safest.** Write `Mon` rather than `Mon 08:00-17:00`: if the teaching day is
later extended to 18:00, a written end time of 17:00 would leave 17:00-18:00 open.

## The single workbook

Start from **Blank template** in Step 1 of the app, or from the command line:

```bash
python -m core.workbook_writer --blank my_template.xlsx   # empty template
```

The workbook starts with a **ReadMe** sheet that repeats this guide.

### Settings

Institution rules that used to be hard-coded. (Hours, working days, session splits and
penalty weights stay in the app / `config.json`.)

| Setting | Default | Meaning |
|---|---|---|
| Department Name | DEPARTMENT OF ELECTRICAL ENGINEERING | Title on the exported timetables |
| Breaks | `Fri 13:00-14:00` | No class may start inside a break or run through it. Blank = no breaks |
| Labs May Span Break | Yes | A lab may run through a break if it ends by the break's end (e.g. a Friday 11:00–14:00 lab) |
| Regular Daily Cap | 2 | Soft maximum sessions a day for a regular teacher |
| Visiting Daily Cap | 3 | Soft maximum for a visiting teacher |
| Heavy Load Sessions | 11 | A regular teacher with at least this many sessions a week is "heavy-load" |
| Heavy Load Daily Cap | 3 | Soft maximum for a heavy-load teacher |
| Morning Cutoff | 13:00 | For "Prefer Morning": a class starting at or after this is "afternoon" |
| Oversize Factor | 2 | A room more than this many times bigger than the section counts as oversized |

### Rooms

| Column | Required | Meaning |
|---|---|---|
| Room | ✔ | Room name, used everywhere else |
| Type | ✔ | `Theory` or `Lab` |
| Capacity | ✔ | Seats. A section only goes in a room at least its size |
| Lab Type | | The equipment in this lab: one type or several, comma separated, e.g. `circuits` or `IT, general`. A course's lab can go to any lab that has its equipment |
| Weekend Days | | Which of Saturday/Sunday the room may be used: `Sat, Sun`, `Sat`, `Yes` (both). Blank = no weekends |
| Unavailable | | Time list of when the room is closed, e.g. `Mon-Fri 08:00-11:00` |

This replaces the old Rooms, RoomUnavailability and WeekendRoomAllowed sheets, and the lab
part of CourseRoomRestrictions.

### Curriculum

One row per **course section**. Course-level columns (credits, lab hours, lab type, room
lists) repeat on each section row. If they disagree, the pre-check warns and the first row
wins.

| Column | Required | Meaning |
|---|---|---|
| Program | ✔ | e.g. `BSEE` |
| Semester | ✔ | Number |
| Course Code | | |
| Course Name | | Shown on the timetable |
| Alias | ✔ | Short name used in locks, shared courses and outputs |
| Theory Credits | ✔ | 1, 2 or 3 are split into sessions as set in the app (3 → two 90-minute sessions by default). 0 = no theory |
| Lab Contact Hours | | `3` = one 3-hour lab a week; `3, 3` = two. 0/blank = no lab |
| Lab Type | | Equipment the lab needs, e.g. `digital`. The lab goes to any lab room that has it (several types, comma separated, means all of them) |
| Theory Rooms | | Allowed rooms for this section's theory sessions, e.g. `IT-Lab-1` (overrides Type; may name a lab) |
| Lab Rooms | | Allowed rooms for this section's labs (overrides Lab Type) |
| Section | ✔ | e.g. `A` |
| Theory Teacher | | Blank = theory not scheduled. Several teachers, one per session, separated by `;` (see below) |
| Lab Teacher | | Blank = lab not scheduled. Several teachers, one per session, separated by `;` |
| Capacity | | Section size, default 50 |
| New Theory Teacher / New Lab Teacher | | Used only by *Relabelling Mode*: the new teacher(s) of this section in the existing timetable (`A; B` per session as usual). When final, the app's Step 3 button (or `python -m core.relabel --copy`) moves them into Theory/Lab Teacher |
| Theory Sessions | | Optional. Exact theory session lengths in hours, e.g. `1.5, 1.5` or `2.5`. Overrides the split from Theory Credits |

**Section variants.** All sections of one course share Theory Credits, Lab Contact Hours,
Theory Sessions and Lab Type. A section that genuinely runs differently gets its own Alias,
e.g. `DSD-D` for the weekend section D with shorter, 2-hour labs (`Lab Contact Hours` `2`)
while other sections have `3`. The weekend times themselves come from the Cohorts sheet, so the
variant row only states the lengths; the Cohorts row decides when they happen.

**Which rooms can a session use?**
1. If the section's row has a room list for that type (Theory Rooms / Lab Rooms), only those.
   The list applies to that row only: to limit every section, fill it on every row.
   A list may name a lab for theory, e.g. a writing class held in an IT lab.
2. Otherwise, for a lab with a Lab Type, only labs that have that equipment.
3. Otherwise, any room of the right Type (Theory/Lab).

The room must also be big enough. If no real room is free, the session goes into a virtual
`⚠️ REQUIRED_NEW_THEORY_n` / `⚠️ REQUIRED_NEW_LAB_n` room. This is heavily penalised, so it
only happens when unavoidable. The log, the Notes column of `semester_timetable.xlsx` and
Step 3 of the app then say what kind of room is needed.

### Teachers

One row per teacher. This replaces TeacherUnavailability and TeacherPreferences.

| Column | Meaning |
|---|---|
| Teacher | Must match the names in Curriculum exactly. The pre-check lists names that don't match |
| Status | `regular` (default) or `visiting`. Visiting teachers have no rest-gap rule and a higher daily cap |
| Unavailable | Times the teacher cannot teach, e.g. `Mon-Fri 08:00-12:00` or `Mon; Sun` |
| Available | If filled, the **only** times the teacher may teach, e.g. `Mon-Wed 12:00-14:00` |
| Prefer Morning | Yes = classes before the Morning Cutoff preferred (soft) |
| Avoid Days | e.g. `Fri, Sat` (soft) |

A teacher who isn't listed, or whose Unavailable and Available are both blank, counts as
always available: any time of the teaching day (Settings hours, e.g. 08:00-18:00) on any day of
the week. Classes on days outside the working days (normally Saturday and Sunday) are allowed
but penalised, and only happen for weekend cohorts or when nothing else fits.

**Available or Unavailable?** Use whichever is shorter to write. Both can be used together: the
teacher must be inside an Available time and outside every Unavailable time.

| Situation | Write |
|---|---|
| Off on Monday and Sunday | Unavailable `Mon; Sun` |
| Not in the mornings | Unavailable `Mon-Fri 08:00-12:00` |
| Only teaches Mon-Wed 12:00-14:00 | Available `Mon-Wed 12:00-14:00` (instead of Unavailable `Mon-Wed 08:00-12:00; Mon-Wed 14:00-18:00; Thu-Sun`) |
| Only Tue and Thu, but never Thu after 16:00 | Available `Tue, Thu`, Unavailable `Thu 16:00-18:00` |

Teacher limits belong here rather than in TimeLocks: they then apply to every course and
section the teacher teaches. Keep a teacher's Available time large enough for their load; the
pre-check compares the hours needed with the hours possible.

**One teacher per row.** Several teachers sharing a course are written with `;` only in the
Curriculum's teacher columns; each of them has their own row here, and each session follows
its own teacher's row. The pre-check warns about a Teachers row that holds several names.

### Cohorts

Limits **every class of a section** to certain times. This replaces writing a window lock for
each course, for example for the weekend section:

| Program | Semester | Section | Allowed Times |
|---|---|---|---|
| BSEE | * | D | Fri 14:00-17:00; Sat; Sun |

Semester `*` or blank means every semester. A class must fit completely inside one of the
listed times. Weekend days still need rooms with matching **Weekend Days**.

### TimeLocks

Pins or bounds the sessions of one course section. This replaces SpecificTimeConstraints.

| Column | Meaning |
|---|---|
| Program, Semester, Course Alias, Section, Type | Which sessions (Type = Theory or Lab) |
| Session | `1`, `2`, … Blank = every session of that type |
| Mode | `Fixed`, `Window` or `Back-to-back` (blank: Fixed if Start is given, else Window) |
| Day | Day name |
| Start | For Fixed / Back-to-back: exact start time |
| Window Start, Window End | For Window / Back-to-back: the session(s) must lie inside. Blank = the whole day |

- **Fixed**: the session starts exactly at Day / Start.
- **Window**: the session lies inside Day between Window Start and Window End. Several Window
  rows for the same session mean "any one of these".
- **Back-to-back** (the "super lecture"): sessions 1 and 2 run on the same day, the second
  starting as the first ends. You can add Day / Start, or a window, for the pair.

How the old SpecificTimeConstraints rows map:

| Old way | Mode now |
|---|---|
| A session at a fixed day and time (`Session` 1 or 2 of a 3-credit course) | **Fixed** with Day, Start and Session |
| A session somewhere inside a time window | **Window** with Day, Window Start, Window End |
| "Sequential" / super lecture: both sessions of a 3-credit course joined | **Back-to-back** |
| A Start with no Session on a course with two sessions | Was silently made back-to-back; now write Back-to-back |

1- and 2-credit theory courses (and a single lab) have one session: leave **Session** blank.
Back-to-back needs at least two sessions. Examples:

| Program | Semester | Course Alias | Section | Type | Session | Mode | Day | Start | Window Start | Window End |
|---|---|---|---|---|---|---|---|---|---|---|
| BSEE | 3 | Soft Arch | A | Theory | 1 | Fixed | Mon | 08:00 | | |
| BSEE | 3 | Soft Arch | A | Theory | 2 | Window | Thu | | 10:00 | 14:00 |
| BSEE | 3 | DSD | A | Theory | | Fixed | Tue | 09:00 | | |
| BSEE | 3 | DSD | A | Lab | | Window | Fri | | 08:00 | 13:00 |
| BSEE | 3 | Soft Arch | B | Theory | | Back-to-back | Wed | | 08:00 | 13:00 |

Software Architecture (3 credits) has two 90-minute sessions: section A's session 1 is fixed at
Monday 08:00 and session 2 falls somewhere on Thursday 10:00-14:00. DSD (2 credits) has one
2-hour theory session, so Session stays blank: it is fixed at Tuesday 09:00, and its lab is on
Friday morning. The last row joins section B's two sessions into one 3-hour block on Wednesday
between 08:00 and 13:00.
Step 4 of the app can generate Fixed rows from a finished timetable, to keep parts of it.

Locks combine with everything else (cohort times, teacher unavailability, breaks). If nothing
is left, the pre-check stops with an error naming the rule that removed the last option.

### SharedCourses

A course taken by students from other sections (for example a pre-calculus class mixing
students from several sections). Its classes must not clash with the target sections' classes.

| Column | Meaning |
|---|---|
| Source Program, Source Semester, Course Alias | The shared course |
| Source Sections | Which of its sections. Blank = all |
| Target Program, Target Semester, Target Sections | Sections whose students attend it, e.g. `A, B, C` |

### LabKinds (optional, Room Planning only)

The kinds of lab that may be built, for Room Planning mode. Leave the sheet empty (or delete it)
and the kinds are taken from the labs in the Rooms sheet, one kind per distinct equipment set.
Fill it when planning a new curriculum or trying another setup.

| Column | Meaning |
|---|---|
| Kind | A name, e.g. `IT lab` |
| Equipment | What it has, e.g. `IT, general` (same words as Lab Type) |
| Weight | How much one lab of this kind counts against the others. Blank = 1; e.g. `3` for an expensive lab |
| Notes | Ignored |

A lab session may use any kind that has everything its course's Lab Type needs. Example:

| Kind | Equipment | Weight |
|---|---|---|
| IT lab | IT, general | |
| Electronics lab | circuits, digital, embedded | 2 |
| Robotics lab | robotics, embedded, digital, IT | 3 |

With these, a course needing `circuits, embedded` uses an Electronics lab. A course needing
`mechanics` has no kind, so the plan adds a "Lab [mechanics]" kind and says so.

### Two teachers on one course

When a section's weekly sessions are split between teachers, write the names in session
order, separated by `;`. Example: a course with two 3-hour labs and Lab Teacher
`Dr. Sara Khan; Ali Raza` gives lab 1 to Dr. Sara Khan and lab 2 to Ali Raza. If there
are more sessions than names, the last name takes the rest; extra names are reported by the
pre-check. Session order is the order of the lengths as written (Theory Sessions, Lab Contact
Hours); with the standard credit split, theory sessions are equal so the order does not matter.
