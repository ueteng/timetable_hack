# Presentation video script (4–5 minutes)

Order follows the hackathon brief. Times are targets; the total is about 4:30.
Before recording: open https://timetable-studio-ai.streamlit.app in a fresh tab, so the demo
workspace is ready, and keep the slides open in another tab.

## 1 · Project name and problem (0:00 – 0:35) · slides 1–2

> "Assalam o Alaikum. We are team **[TEAM NAME]**, and this is **TimeTable Studio, an AI
> timetable generator and assistant**.
> Every semester a department coordinator builds the timetable by hand: 8 semesters, 20-plus
> sections, over 200 classes a week, 40 teachers, 20 rooms. It takes weeks, clashes still
> reach students, and every change breaks it again. Nobody can even say how many rooms the
> department really needs."

## 2 · Solution (0:35 – 1:10) · slide 3

> "TimeTable Studio takes one Excel workbook and, in minutes, gives a complete timetable with
> **zero clashes**, keeps improving its quality, and proves how close it is to the best
> possible. It also finds the **fewest rooms** the curriculum needs. And a **generative-AI
> assistant** answers the coordinator's daily questions in plain words, using the real
> timetable data, and turns spoken rules into changes."

## 3 · Tech stack (1:10 – 1:35) · slide 4

> "It is written in Python. The optimiser is Google OR-Tools CP-SAT. The web app is Streamlit,
> hosted on Streamlit Community Cloud straight from GitHub. The assistant uses an open-weight
> LLM, GPT-OSS 120B, through the Groq API with tool calling. Inputs and outputs are Excel."

## 4 · How the parts talk (1:35 – 2:05) · slide 5 (architecture diagram)

> "The browser talks to the Streamlit app. Every visitor gets a private workspace folder.
> When you press Start, the app launches the solver as a separate process; it reads the
> workbook, runs CP-SAT, and writes the timetable and live progress back to the workspace.
> For the assistant, the app sends your question and a list of eight tools to the LLM. The
> LLM decides which tools to call, our code runs them on your timetable, sends the results
> back, and the LLM writes the answer. So the facts come from the data, not from the model's
> memory. Changes it proposes are applied only when you click."

## 5 · Live demo (2:05 – 4:05) · the app

1. **Dashboard** (10 s): "Here is the example department: 218 classes, 0 clashes, 18 rooms
   used; room planning says 11 rooms are enough, proven minimum."
2. **Run** (35 s): choose *New timetable*, time limit 1 minute, press **Start**. "The first
   complete timetable arrives in seconds. The chart shows the penalty falling toward the
   proven floor." Press **Stop & Save** (or let it finish).
3. **Timetables** (15 s): open a section, then a teacher. "Colour-coded week, clash-free."
4. **Assistant** (50 s):
   - click *"Can a BSEE 5 A student also take Microcontrollers and IC from semester 4?"* →
     "It checked every section combination: Microcontrollers D with IC B or D fits." Open
     *lookups behind this answer*.
   - type *"Dr. Farah Naz can't teach on Thursday mornings until 12. Add that rule."* → the
     proposed change appears; click **Apply**. "The workbook is updated, with a backup."
   - optional: *"Which labs are free on Tuesday 10:00–11:30?"*
5. **Results** (10 s): "Excel files, an offline interactive timetable, and an independent
   audit that passes."

## 6 · Team (4:05 – 4:30) · slide 7

> "This was built by **[NAME 1, role]**, **[NAME 2, role]**, **[NAME 3, role]**,
> **[NAME 4, role]**. Thank you. The app and code links are in the description."

### Recording tips
- Record the screen at 1920×1080 and zoom the browser to 110–125% so text is readable.
- Do the demo once before recording so the Streamlit app is awake (it sleeps when idle).
- If a live run is slow on the free host, the demo results are already loaded; show them.
