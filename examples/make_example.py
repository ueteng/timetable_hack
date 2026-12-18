"""Builds examples/example_bsee.xlsx: a realistic, fully made-up input workbook.

One program (BSEE, Electrical Engineering), all 8 semesters, weekend section D in
semesters 3-5 (with 2-hour labs, as section variants), a combined class, a course shared with the next semester, technical,
IT and general-purpose labs, about 45 teachers with the usual kinds of limits, and a
few time locks. All names are invented.

    python examples/make_example.py            # writes examples/example_bsee.xlsx
"""
import os
import sys

import openpyxl

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.workbook_writer import write_blank  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "example_bsee.xlsx")
PROGRAM = "BSEE"

# ------------------------------------------------------------------ teachers
AREAS = {
    "math": ["Dr. Farah Naz", "Imran Qureshi", "Dr. Kamran Bashir", "Sadia Rehman"],
    "humanities": ["Ayesha Siddiqui", "Bilal Ahmed", "Hina Javed", "Dr. Nadia Hussain"],
    "circuits": ["Dr. Tariq Mehmood", "Usama Farooq", "Dr. Rabia Anwar", "Faisal Iqbal"],
    "embedded": ["Dr. Hamza Yousaf", "Mehwish Ali", "Dr. Adnan Riaz", "Zainab Tariq", "Omer Shahid"],
    "computing": ["Dr. Sana Malik", "Ahmed Raza", "Maryam Aslam", "Hassan Nawaz", "Dr. Fahad Khan"],
    "ai": ["Dr. Iqra Saeed", "Waqar Hussain", "Dr. Amna Butt"],
    "control": ["Dr. Junaid Akbar", "Saad Hameed"],
    "management": ["Prof. Dr. Saleem Akhtar", "Dr. Nadia Hussain"],
}
LAB_ENGINEERS = {
    "it": ["Engr. Umair Ghani", "Engr. Noor Fatima", "Engr. Hamid Ali", "Engr. Komal Shah"],
    "general": ["Engr. Mahnoor Asif", "Engr. Komal Shah"],
    "circuits": ["Engr. Zubair Ahmed", "Engr. Arslan Javed"],
    "digital": ["Engr. Fatima Zahra", "Engr. Arslan Javed"],
    "embedded": ["Engr. Sameer Butt", "Engr. Fatima Zahra", "Engr. Hira Naveed"],
    "robotics": ["Engr. Danish Kamal"],
    "mechanics": ["Engr. Zubair Ahmed"],
}
VISITING = ["Kashif Mirza", "Dr. Uzma Perveen", "Rizwan Haider"]   # teach the weekend section D

TEACHER_RULES = {   # name: (status, unavailable, available, prefer morning, avoid days)
    "Prof. Dr. Saleem Akhtar": ("regular", None, "Mon-Wed 12:00-14:00", None, None),
    "Dr. Farah Naz": ("regular", "Fri", None, None, None),
    "Imran Qureshi": ("regular", None, None, "Yes", None),
    "Dr. Tariq Mehmood": ("regular", "Tue, Thu 08:00-11:00", None, None, None),
    "Hina Javed": ("regular", None, None, None, "Fri"),
    "Dr. Iqra Saeed": ("regular", "Wed", None, None, None),
    "Dr. Junaid Akbar": ("regular", "Mon", None, "Yes", None),
    "Kashif Mirza": ("visiting", None, "Fri 14:00-18:00; Sat-Sun", None, None),
    "Dr. Uzma Perveen": ("visiting", None, "Fri 14:00-18:00; Sat-Sun", None, None),
    "Rizwan Haider": ("visiting", None, "Fri 14:00-18:00; Sat-Sun", None, None),
}

# ------------------------------------------------------------------ curriculum
# (semester, alias, name, code, theory credits, lab hours, lab type, theory area, lab area)
COURSES = [
    (1, "Calculus", "Calculus and Analytical Geometry", "MT-111", 3, "", "", "math", None),
    (1, "English Comp", "English Composition and Comprehension", "HU-111", 1, "1", "general", "humanities", "general"),
    (1, "ICT", "Information and Communication Technologies", "CS-111", 2, "3", "IT", "computing", "it"),
    (1, "LCA", "Linear Circuit Analysis", "EE-111", 2, "3", "circuits", "circuits", "circuits"),
    (1, "Applied Physics", "Applied Physics", "PH-111", 2, "3", "mechanics", "math", "mechanics"),
    (1, "Pre-Calculus", "Pre-Calculus", "MT-100", 3, "", "", "math", None),
    (2, "DLD", "Digital Logic Design", "EE-121", 3, "3", "digital", "embedded", "digital"),
    (2, "PF", "Programming Fundamentals", "CS-121", 2, "3", "IT", "computing", "it"),
    (2, "Lin Algebra", "Linear Algebra and Differential Equations", "MT-121", 3, "", "", "math", None),
    (2, "Func English", "Functional English", "HU-121", 3, "", "", "humanities", None),
    (2, "Civics", "Civics and Community Engagement", "HU-122", 2, "", "", "humanities", None),
    (3, "DSD", "Digital System Design", "EE-231", 2, "3", "digital", "embedded", "digital"),
    (3, "EDA", "Electronic Devices and Applications", "EE-232", 2, "3", "circuits", "circuits", "circuits"),
    (3, "OOP", "Object-Oriented Programming", "CS-231", 2, "3", "IT", "computing", "it"),
    (3, "Signals", "Signals and Systems", "EE-233", 3, "", "", "circuits", None),
    (3, "Prob Stats", "Probability and Statistics", "MT-231", 3, "", "", "math", None),
    (4, "Comp Arch", "Computer Architecture", "EE-241", 3, "", "", "embedded", None),
    (4, "Data Structures", "Data Structures and Algorithms", "CS-241", 2, "3", "IT", "computing", "it"),
    (4, "IC", "Integrated Circuits", "EE-242", 2, "3", "circuits", "circuits", "circuits"),
    (4, "Microcontrollers", "Microcontrollers and Interfacing", "EE-243", 2, "3", "embedded", "embedded", "embedded"),
    (4, "Expository Writing", "Expository Writing", "HU-241", 3, "", "", "humanities", None),
    (5, "Embedded Sys Arch", "Embedded Systems Architecture", "EE-351", 3, "", "", "embedded", None),
    (5, "Embedded Sys Dev", "Embedded Systems Development", "EE-352", 0, "3, 3", "embedded", None, "embedded"),
    (5, "Intro AI", "Introduction to Artificial Intelligence", "CS-351", 2, "3", "IT", "ai", "it"),
    (5, "OS", "Operating Systems", "CS-352", 2, "3", "IT", "computing", "it"),
    (5, "Control Systems", "Linear Control Systems", "EE-353", 2, "3", "robotics", "control", "robotics"),
    (6, "Robotics", "Robotics and Automation", "EE-361", 2, "3", "robotics", "control", "robotics"),
    (6, "Comm Systems", "Communication Systems", "EE-362", 3, "3", "circuits", "circuits", "circuits"),
    (6, "Power Electronics", "Power Electronics", "EE-363", 2, "3", "circuits", "circuits", "circuits"),
    (6, "SoC Design", "System on Chip Design", "EE-364", 2, "3", "digital", "embedded", "digital"),
    (6, "Tech Writing", "Technical and Business Writing", "HU-361", 2, "", "", "humanities", None),
    (7, "FYP I", "Final Year Project I", "EE-471", 0, "3", "general", None, "general"),
    (7, "Machine Learning", "Machine Learning", "CS-471", 2, "3", "IT", "ai", "it"),
    (7, "IoT Security", "Cybersecurity for IoT Systems", "CS-472", 2, "3", "IT", "computing", "it"),
    (7, "Int Vision", "Intelligent Vision Systems", "CS-473", 2, "3", "IT", "ai", "it"),
    (7, "Intelligent Control", "Intelligent Control", "EE-471", 2, "3", "robotics", "control", "robotics"),
    (8, "FYP II", "Final Year Project II", "EE-481", 0, "3, 3", "general", None, "general"),
    (8, "IoT Systems", "Internet of Things Systems", "EE-482", 2, "3", "embedded", "embedded", "embedded"),
    (8, "Edge AI", "Edge AI Hardware", "EE-483", 2, "3", "digital, embedded", "ai", "embedded"),
    (8, "Eng Management", "Engineering Management", "MG-481", 3, "", "", "management", None),
    (8, "Prof Practice", "Professional Practice", "HU-481", 2, "", "", "humanities", None),
]
SECTIONS = {1: "ABC", 2: "ABC", 3: "ABCD", 4: "ABD", 5: "ABD", 6: "AB", 7: "AB", 8: "AB"}
CAPACITY = {1: 50, 2: 48, 3: 46, 4: 45, 5: 42, 6: 40, 7: 36, 8: 32}
COMBINED = {(1, "Pre-Calculus"): "A+B+C"}         # one class for these sections together
FIXED_TEACHER = {(8, "Eng Management", "A"): "Prof. Dr. Saleem Akhtar",
                 (8, "Eng Management", "B"): "Dr. Nadia Hussain"}
TWO_TEACHER_LABS = {(5, "Embedded Sys Dev", "A"): "Engr. Sameer Butt; Dr. Hamza Yousaf",
                    (8, "FYP II", "A"): "Dr. Sana Malik; Dr. Tariq Mehmood",
                    (8, "FYP II", "B"): "Dr. Iqra Saeed; Dr. Junaid Akbar"}

ROOMS = (
    [(f"Room-{n}", "Theory", 60, "", "Sat, Sun" if n <= 103 else "", "") for n in range(101, 109)]
    + [("Seminar-Hall", "Theory", 120, "", "", "Wed 14:00-18:00")]
    + [("IT-Lab-1", "Lab", 50, "IT, general", "Sat, Sun", ""),
       ("IT-Lab-2", "Lab", 50, "IT, general", "", ""),
       ("IT-Lab-3", "Lab", 50, "IT, general", "", "Fri"),
       ("Computing-Lab-1", "Lab", 50, "general", "Sat, Sun", ""),
       ("Computing-Lab-2", "Lab", 35, "general", "", ""),
       ("Embedded-Lab", "Lab", 50, "embedded, digital", "Sat, Sun", ""),
       ("Electronics-Lab", "Lab", 50, "circuits", "Sat, Sun", ""),
       ("Digital-Lab", "Lab", 50, "digital", "Sat, Sun", ""),
       ("Robotics-Lab", "Lab", 50, "robotics, embedded", "Sat, Sun", ""),
       ("Physics-Lab", "Lab", 50, "mechanics", "", "")]
)

TIME_LOCKS = [   # Program, Semester, Course Alias, Section, Type, Session, Mode, Day, Start, Window Start, Window End
    (PROGRAM, 8, "FYP II", "A", "Lab", 1, "Fixed", "Thu", "14:00", None, None),
    (PROGRAM, 6, "Robotics", "A", "Lab", None, "Window", "Fri", None, "08:00", "13:00"),
    (PROGRAM, 6, "Comm Systems", "B", "Theory", None, "Back-to-back", "Tue", None, "11:00", "16:00"),
]
SHARED = [   # Source Program, Source Semester, Course Alias, Source Sections, Target Program, Target Semester, Target Sections
    (PROGRAM, 1, "Pre-Calculus", "A+B+C", PROGRAM, 1, "A, B, C"),
    (PROGRAM, 7, "IoT Security", "A", PROGRAM, 8, "A"),
]


def _cycle(names, i):
    return names[i % len(names)]


def build():
    rows, counter = [], {}
    for sem, alias, name, code, th, lab, lab_type, t_area, l_area in COURSES:
        secs = [COMBINED[(sem, alias)]] if (sem, alias) in COMBINED else list(SECTIONS[sem])
        for i, sec in enumerate(secs):
            weekend = sec == "D"
            theory = lab_t = None
            if th:
                if (sem, alias, sec) in FIXED_TEACHER:
                    theory = FIXED_TEACHER[(sem, alias, sec)]
                elif weekend:
                    theory = _cycle(VISITING, counter.setdefault("visiting", 0)); counter["visiting"] += 1
                else:
                    k = counter.setdefault(t_area, 0); counter[t_area] += 1
                    theory = _cycle(AREAS[t_area], k)
            if lab:
                if (sem, alias, sec) in TWO_TEACHER_LABS:
                    lab_t = TWO_TEACHER_LABS[(sem, alias, sec)]
                else:
                    key = "lab_" + l_area
                    k = counter.setdefault(key, 0); counter[key] += 1
                    lab_t = _cycle(LAB_ENGINEERS[l_area], k)
            # The weekend section has only Friday afternoon and the weekend, so its labs are
            # 2 hours instead of 3: a section variant (own alias) as real departments do it
            row_alias, row_lab = alias, lab
            if weekend and lab:
                row_alias = f"{alias}-D"
                row_lab = ", ".join("2" for _ in lab.split(","))
            rows.append([PROGRAM, sem, code, name, row_alias, th, row_lab or 0, lab_type or None, None, None, sec,
                         theory, lab_t, CAPACITY[sem], None, None, None])
    return rows


def main():
    if os.path.exists(OUT):
        os.remove(OUT)
    write_blank(OUT)
    wb = openpyxl.load_workbook(OUT)

    def fill(sheet, data):
        ws = wb[sheet]
        head = [c.value for c in ws[1]]
        for row in data:
            ws.append(list(row) + [None] * (len(head) - len(row)))

    ws = wb["Settings"]
    for r in range(2, ws.max_row + 1):
        if ws.cell(r, 1).value == "Department Name":
            ws.cell(r, 2).value = "DEPARTMENT OF ELECTRICAL ENGINEERING"
    fill("Rooms", ROOMS)
    fill("Curriculum", build())
    teachers = sorted({t for names in list(AREAS.values()) + list(LAB_ENGINEERS.values()) for t in names} | set(VISITING))
    trows = []
    for t in teachers:
        status, unav, avail, morning, avoid = TEACHER_RULES.get(t, ("regular", None, None, None, None))
        trows.append([t, status, unav, avail, morning, avoid])
    fill("Teachers", trows)
    fill("Cohorts", [(PROGRAM, "*", "D", "Fri 14:00-18:00; Sat-Sun")])
    fill("TimeLocks", TIME_LOCKS)
    fill("SharedCourses", SHARED)
    wb.save(OUT)
    print(f"Written {OUT}")


if __name__ == "__main__":
    main()
