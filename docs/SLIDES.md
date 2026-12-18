# Slide content (7 slides)

Paste into the course template. Items in [brackets] need the team's details.

## 1 · Title
**TimeTable Studio**
AI Timetable Generator & Assistant · EdTech
Team [TEAM NAME] · PakAngels GenAI & Agentic AI, Cohort 12
App: timetable-studio-ai.streamlit.app · Code: github.com/ueteng/timetable_hack

## 2 · The problem
- Timetables built by hand in spreadsheets: **2–4 weeks every semester**
- 8 semesters · 20+ sections · 200+ classes a week · 40+ teachers · ~20 rooms
- Clashes reach students; every change means rework
- No answer to "how many rooms and labs do we really need?"

## 3 · Our solution
- 🚀 **Clash-free timetable in minutes** from one Excel workbook, with proof of quality
- 🏗️ **Room planning**: example needs **11 rooms of 19**, proven minimum
- 📅 Week grids per section, teacher, room; Excel and offline HTML; independent audit
- 🧰 Toolbox: clashes, repeating-student enrolment, free slots, free rooms
- 🤖 **AI assistant**: plain-word questions answered from the real data; plain-word rules
  become one-click changes

## 4 · Tech stack
Python 3.12 · Google OR-Tools CP-SAT · Streamlit · Groq API (GPT-OSS 120B, tool calling) ·
openpyxl / pandas · GitHub → Streamlit Community Cloud

## 5 · How it works (architecture)
Use the diagram from the README ("How it works"); GitHub draws it. Key message:
**the LLM decides which tools to call; our code runs them on the user's data; facts never
come from the model's memory; changes need a human click.**

## 6 · Business: costs for 100 and 1,000 users
| | 100 users | 1,000 users |
|---|---|---|
| AI (LLM) | ≈ $23 / mo | ≈ $225 / mo |
| Servers, storage, other | ≈ $100 / mo | ≈ $790 / mo |
| **Total** | **≈ $125 / mo** | **≈ $1,015 / mo** |
| Revenue (30% pay $15) | $450 | $4,500 |
| Margin | ≈ 72% | ≈ 77% |
Free for the hackathon (free hosting and free AI tier). Details in the PRD.

## 7 · Team
| Name | Role | Registered e-mail |
|---|---|---|
| [Name 1] (Leader) | [role] | [email] |
| [Name 2] | [role] | [email] |
| [Name 3] | [role] | [email] |
| [Name 4] | [role] | [email] |
