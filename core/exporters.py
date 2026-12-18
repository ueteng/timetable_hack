import openpyxl
import html as html_mod
import json
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

def _darker(hex_colour, factor=0.55):
    """A darker shade of a #rrggbb colour, for the coloured left edge of a class block."""
    h = hex_colour.lstrip("#")
    if len(h) != 6:
        return "#64748b"
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return "#{:02x}{:02x}{:02x}".format(int(r * factor), int(g * factor), int(b * factor))


def export_timetables(sorted_events, display_days, unique_cohorts, sorted_r_indices, extended_room_names, extended_room_types, slot_info, all_events, get_start_val, get_room_val, WORKING_DAYS, days,
                      department_name="DEPARTMENT TIMETABLE", slots_per_day=None, notes=None):
    notes = notes or {}
    distinct_palette = [
        "E2EFDA", "FFF2CC", "D9E1F2", "FCE4D6", "E1D5E7", "E8F0FE", "FCE8E6", "E6F4EA", "FDF2E9", "F3E8FD",
        "D5E8D4", "FFE6CC", "F1F3F4", "E1F5FE", "EDE7F6", "E8F5E9", "FFF3E0", "FCE4EC", "E0F2F1", "F9FBE7"
    ]
    cohort_colors_excel = {cohort: distinct_palette[i % len(distinct_palette)] for i, cohort in enumerate(unique_cohorts)}
    cohort_colors_html = {cohort: f"#{distinct_palette[i % len(distinct_palette)]}" for i, cohort in enumerate(unique_cohorts)}
    
    wb = openpyxl.Workbook()
    wb.remove(wb.active)  
    
    thin_border = Border(left=Side(style='thin', color='CBD5E1'), 
                         right=Side(style='thin', color='CBD5E1'), 
                         top=Side(style='thin', color='CBD5E1'), 
                         bottom=Side(style='thin', color='CBD5E1'))
    center_align = Alignment(horizontal='center', vertical='center', wrap_text=True)
    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(name="Segoe UI", size=10, bold=True, color="FFFFFF")
    title_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    title_font = Font(name="Segoe UI", size=14, bold=True, color="FFFFFF")
    legend_title_fill = PatternFill(start_color="334155", end_color="334155", fill_type="solid")
    legend_title_font = Font(name="Segoe UI", size=10, bold=True, color="FFFFFF")
    
    SLOTS_PER_DAY = slots_per_day or len(slot_info) // len(days)
    
    # Group cohorts by program for curriculum legend rows
    programs_dict = {}
    for cohort in unique_cohorts:
        prog, sem, sec = cohort
        programs_dict.setdefault(prog, []).append((sem, sec))
    program_names = sorted(list(programs_dict.keys()))

    for day_name in display_days:
        day_idx = days.index(day_name)
        ws = wb.create_sheet(title=day_name)
        ws.views.sheetView[0].showGridLines = True
        
        day_slots_count = len([s for s in slot_info if s["day"] == day_name])
        max_col_idx = day_slots_count + 1
        
        # Row 1: Title
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col_idx)
        title_cell = ws.cell(row=1, column=1, value=f"{department_name.upper()} — {day_name.upper()} TIMETABLE")
        title_cell.font = title_font
        title_cell.alignment = center_align
        title_cell.fill = title_fill
        ws.row_dimensions[1].height = 35
        for c in range(1, max_col_idx + 1):
            ws.cell(row=1, column=c).border = thin_border

        # Legend Rows: One row per curriculum/program
        legend_start_row = 2
        num_legend_rows = max(1, len(program_names))
        legend_end_row = legend_start_row + num_legend_rows - 1
        
        for idx, prog_name in enumerate(program_names):
            r = legend_start_row + idx
            ws.row_dimensions[r].height = 22
            
            # Program label in Col A
            prog_cell = ws.cell(row=r, column=1, value=f"CURRICULUM: {prog_name}")
            prog_cell.font = Font(name="Segoe UI", size=9, bold=True, color="FFFFFF")
            prog_cell.alignment = center_align
            prog_cell.fill = legend_title_fill
            prog_cell.border = thin_border
            
            # Fill remaining columns in the legend row with cohort info / color blocks
            cohorts_in_prog = sorted(programs_dict[prog_name], key=lambda x: (int(str(x[0])) if str(x[0]).isdigit() else 0, x[1]))
            cols_per_cohort = max(1, (max_col_idx - 1) // len(cohorts_in_prog)) if cohorts_in_prog else 1
            
            curr_col = 2
            for sem, sec in cohorts_in_prog:
                if curr_col > max_col_idx:
                    break
                cohort_tuple = (prog_name, sem, sec)
                color_hex = cohort_colors_excel.get(cohort_tuple, "FFFFFF")
                end_c = min(max_col_idx, curr_col + cols_per_cohort - 1)
                end_c = max(curr_col, end_c)
                
                if curr_col < end_c:
                    ws.merge_cells(start_row=r, start_column=curr_col, end_row=r, end_column=end_c)
                
                sample_cell = ws.cell(row=r, column=curr_col, value=f"Sem {sem} Sec {sec}")
                sample_cell.font = Font(name="Segoe UI", size=8, bold=True, color="0F172A")
                sample_cell.alignment = center_align
                
                for c in range(curr_col, end_c + 1):
                    cell_fill = ws.cell(row=r, column=c)
                    cell_fill.fill = PatternFill(start_color=color_hex, end_color=color_hex, fill_type="solid")
                    cell_fill.border = thin_border
                curr_col = end_c + 1
                
            # Fill any remaining trailing columns in this legend row
            while curr_col <= max_col_idx:
                fill_c = ws.cell(row=r, column=curr_col)
                fill_c.fill = legend_title_fill
                fill_c.border = thin_border
                curr_col += 1

        header_row_idx = legend_end_row + 2
        ws.row_dimensions[header_row_idx].height = 28
        
        ws.cell(row=header_row_idx, column=1, value="Room / Time").font = header_font
        ws.cell(row=header_row_idx, column=1).alignment = center_align
        ws.cell(row=header_row_idx, column=1).fill = header_fill
        ws.cell(row=header_row_idx, column=1).border = thin_border
        ws.column_dimensions['A'].width = 28
        
        day_slots = [s for s in slot_info if s["day"] == day_name]
        for col_idx, slot in enumerate(day_slots, start=2):
            cell = ws.cell(row=header_row_idx, column=col_idx, value=slot['start'])
            cell.font = header_font
            cell.alignment = center_align
            cell.fill = header_fill
            cell.border = thin_border
            ws.column_dimensions[get_column_letter(col_idx)].width = 14
            
        row_idx = header_row_idx + 1
        for r_idx in sorted_r_indices:
            r_name = extended_room_names[r_idx]
            r_type = extended_room_types[r_idx]
            
            if "⚠️" in r_name:
                used = any(get_room_val(ev["id"]) == r_idx and slot_info[get_start_val(ev["id"])]["day"] == day_name for ev in sorted_events)
                if not used:
                    continue
                    
            room_cell = ws.cell(row=row_idx, column=1, value=f"{r_name}\n({r_type})")
            room_cell.font = Font(name="Segoe UI", size=10, bold=True, color="0F172A")
            room_cell.alignment = center_align
            room_cell.border = thin_border
            
            c_idx = 0
            while c_idx < len(day_slots):
                abs_slot = day_idx * SLOTS_PER_DAY + c_idx
                ev_here = next((e for e in sorted_events if get_room_val(e["id"]) == r_idx and get_start_val(e["id"]) == abs_slot), None)
                
                excel_col = c_idx + 2
                if ev_here:
                    dur = ev_here["duration"]
                    cohort = (ev_here["program"], ev_here["semester"], ev_here["section"])
                    hex_color = cohort_colors_excel.get(cohort, "FFFFFF")
                    
                    target_cell = ws.cell(row=row_idx, column=excel_col)
                    target_cell.value = f"{ev_here['course_name']} ({ev_here['type']})\n{ev_here['program']} Sem {ev_here['semester']} Sec {ev_here['section']}\n👤 {ev_here['teacher']}"
                    target_cell.font = Font(name="Segoe UI", size=9)
                    target_cell.alignment = center_align
                    target_cell.fill = PatternFill(start_color=hex_color, end_color=hex_color, fill_type="solid")
                    
                    for merge_c in range(excel_col, excel_col + dur):
                        ws.cell(row=row_idx, column=merge_c).border = thin_border
                        
                    if dur > 1:
                        ws.merge_cells(start_row=row_idx, start_column=excel_col, end_row=row_idx, end_column=excel_col + dur - 1)
                        
                    c_idx += dur
                else:
                    empty_cell = ws.cell(row=row_idx, column=excel_col)
                    empty_cell.border = thin_border
                    c_idx += 1
                    
            ws.row_dimensions[row_idx].height = 60
            row_idx += 1
            
        ws.freeze_panes = f"B{header_row_idx + 1}"
        
    wb.save("Master_Timeline_Schedule.xlsx")

    unique_programs = sorted(list(set(ev["program"] for ev in all_events)))
    unique_semesters = sorted(list(set(str(ev["semester"]) for ev in all_events)), key=lambda x: int(x) if x.isdigit() else x)
    unique_sections = sorted(list(set(str(ev["section"]) for ev in all_events)))
    unique_teachers = sorted(list(set(ev["teacher"] for ev in all_events)))

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Interactive Timetable Dashboard</title>
    <style>/*UTILITY_CSS*/</style>
    <style>
        body {{
            font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
        }}
        .custom-scrollbar::-webkit-scrollbar {{
            height: 8px;
        }}
        .custom-scrollbar::-webkit-scrollbar-track {{
            background: #f1f1f1;
            border-radius: 4px;
        }}
        .custom-scrollbar::-webkit-scrollbar-thumb {{
            background: #cbd5e1;
            border-radius: 4px;
        }}
        .custom-scrollbar::-webkit-scrollbar-thumb:hover {{
            background: #94a3b8;
        }}
        .slot-col {{ width: 38px; min-width: 38px; padding: 6px 0 !important; font-size: 10px !important; }}
        .room-col {{ width: 6.5rem !important; }}
        .day-grid table {{ table-layout: fixed; width: 100%; }}
        .session-card > div {{ overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
        .event-cell .session-card {{ padding-left: 6px; padding-right: 4px; }}
        @media (min-width:768px) {{ .filters-panel {{ width: 17.5rem; flex: 0 0 17.5rem; }} }}
        .filters-hidden {{ display: none !important; }}
        .session-card {{ border-radius: 6px; min-height: 52px; line-height: 1.25; }}
        .event-cell {{ vertical-align: middle; }}
        .event-cell.filtered-out {{
            opacity: 0.15;
            filter: grayscale(90%);
        }}
        
        /* Print Stylesheet overrides to fit A4 / letter perfectly */
        @media print {{
            .no-print {{
                display: none !important;
            }}
            body {{
                background-color: white !important;
                color: black !important;
                padding: 0 !important;
                margin: 0 !important;
            }}
            .print-container {{
                display: block !important;
                width: 100% !important;
            }}
            .print-page {{
                page-break-after: always;
                page-break-inside: avoid;
                padding: 2px 0;
            }}
            @page {{
                size: A4 landscape;
                margin: 0.3cm;
            }}
            table {{
                width: 100% !important;
                table-layout: fixed !important;
                border-collapse: collapse !important;
            }}
            th, td {{
                font-size: 7px !important;
                padding: 2px 1px !important;
                border: 1px solid #cbd5e1 !important;
            }}
            .session-card {{
                box-shadow: none !important;
                border: 1px solid rgba(0,0,0,0.15) !important;
                padding: 1px !important;
            }}
            h1 {{
                font-size: 11px !important;
                margin-bottom: 2px !important;
            }}
        }}
    </style>
</head>
<body class="bg-slate-900 text-slate-100 min-h-screen flex flex-col">

    <header class="bg-slate-800 border-b border-slate-700 py-4 px-6 no-print flex flex-col sm:flex-row justify-between items-center gap-4">
        <div>
            <h1 class="text-xl font-bold tracking-tight text-white flex items-center gap-2">
                🗓️ Interactive Department Timetable
            </h1>
            <p class="text-xs text-slate-400 mt-0.5">{department_name} — Dynamic Viewing Engine</p>
        </div>
        <div class="flex gap-2">
            <button onclick="toggleFilters()" id="filters-toggle" class="bg-slate-700 hover:bg-slate-600 text-white text-sm font-semibold px-4 py-2 rounded-lg shadow-md transition duration-150 flex items-center gap-1.5">☰ Hide filters</button>
            <button onclick="printCurrentDay()" class="bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-semibold px-4 py-2 rounded-lg shadow-md transition duration-150 flex items-center gap-1.5">
                🖨️ Print Current View
            </button>
            <button onclick="printAllDays()" class="bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-semibold px-4 py-2 rounded-lg shadow-md transition duration-150 flex items-center gap-1.5">
                📅 Print All Days
            </button>
        </div>
    </header>

    <div class="flex-1 flex flex-col lg:flex-row no-print">
        <aside id="filters-panel" class="filters-panel w-full lg:w-80 bg-slate-800 border-r border-slate-700 p-6 flex flex-col gap-6 overflow-y-auto">
            <div>
                <h2 class="text-sm font-bold tracking-wider text-slate-400 uppercase mb-3">Quick Actions</h2>
                <div class="grid grid-cols-2 gap-2">
                    <button onclick="toggleAllFilters(true)" class="bg-slate-700 hover:bg-slate-600 text-xs py-2 px-3 rounded font-semibold transition text-white">
                        Select All
                    </button>
                    <button onclick="toggleAllFilters(false)" class="bg-slate-700 hover:bg-slate-600 text-xs py-2 px-3 rounded font-semibold transition text-white">
                        Clear All
                    </button>
                </div>
            </div>

            <!-- Sidebar Navigation Tabs -->
            <div class="flex border-b border-slate-700">
                <button onclick="switchSidebarTab('cohorts')" id="sidebar-tab-cohorts" class="flex-1 py-2 text-xs font-bold text-center text-white border-b-2 border-indigo-500">Cohorts</button>
                <button onclick="switchSidebarTab('teachers')" id="sidebar-tab-teachers" class="flex-1 py-2 text-xs font-bold text-center text-slate-400 border-b-2 border-transparent">Teachers</button>
            </div>

            <!-- Cohorts Tab Content -->
            <div id="sidebar-content-cohorts" class="flex flex-col gap-6">
                <div>
                    <h2 class="text-sm font-bold tracking-wider text-slate-400 uppercase mb-3">Programs</h2>
                    <div id="filter-programs" class="flex flex-col gap-2">
"""
    for prog in unique_programs:
        html_content += f'<label class="flex items-center gap-2 text-sm text-slate-300 hover:text-white cursor-pointer bg-slate-800/50 p-2 rounded border border-slate-700/50 transition"><input type="checkbox" class="filter-prog rounded border-slate-600 text-indigo-600 focus:ring-indigo-500 bg-slate-700" value="{prog}" checked onchange="applyFilters()"> {prog}</label>\n'

    html_content += """
                    </div>
                </div>

                <div>
                    <h2 class="text-sm font-bold tracking-wider text-slate-400 uppercase mb-3">Semesters</h2>
                    <div id="filter-semesters" class="grid grid-cols-2 gap-2">
"""
    for sem in unique_semesters:
        html_content += f'<label class="flex items-center gap-2 text-sm text-slate-300 hover:text-white cursor-pointer bg-slate-800/50 p-2 rounded border border-slate-700/50 transition"><input type="checkbox" class="filter-sem rounded border-slate-600 text-indigo-600 focus:ring-indigo-500 bg-slate-700" value="{sem}" checked onchange="applyFilters()"> Semester {sem}</label>\n'

    html_content += """
                    </div>
                </div>

                <div>
                    <h2 class="text-sm font-bold tracking-wider text-slate-400 uppercase mb-3">Sections</h2>
                    <div id="filter-sections" class="grid grid-cols-2 gap-2">
"""
    for sec in unique_sections:
        html_content += f'<label class="flex items-center gap-2 text-sm text-slate-300 hover:text-white cursor-pointer bg-slate-800/50 p-2 rounded border border-slate-700/50 transition"><input type="checkbox" class="filter-sec rounded border-slate-600 text-indigo-600 focus:ring-indigo-500 bg-slate-700" value="{sec}" checked onchange="applyFilters()"> Sec {sec}</label>\n'

    html_content += """
                    </div>
                </div>
            </div>

            <!-- Teachers Tab Content -->
            <div id="sidebar-content-teachers" class="flex flex-col gap-6" style="display: none;">
                <div>
                    <h2 class="text-sm font-bold tracking-wider text-slate-400 uppercase mb-3">Teachers</h2>
                    <div id="filter-teachers" class="flex flex-col gap-2 max-h-[400px] overflow-y-auto custom-scrollbar">
"""
    for teacher in unique_teachers:
        html_content += f'<label class="flex items-center gap-2 text-xs text-slate-300 hover:text-white cursor-pointer bg-slate-800/50 p-2 rounded border border-slate-700/50 transition"><input type="checkbox" class="filter-teacher rounded border-slate-600 text-indigo-600 focus:ring-indigo-500 bg-slate-700" value="{teacher}" checked onchange="applyFilters()"> {teacher}</label>\n'

    html_content += """
                    </div>
                </div>
            </div>
        </aside>

        <main class="flex-1 p-6 flex flex-col gap-6 overflow-hidden">
            <div class="flex flex-wrap gap-2 border-b border-slate-700 pb-4" id="day-tabs">
"""
    for idx, d in enumerate(display_days):
        active_class = "bg-indigo-600 text-white shadow-md" if idx == 0 else "bg-slate-800 text-slate-400 hover:text-white hover:bg-slate-700 border border-slate-700"
        html_content += f'<button id="tab-{d}" class="day-tab px-4 py-2 rounded-lg font-semibold text-sm transition {active_class}" onclick="showDay(\'{d}\')">{d}</button>\n'

    html_content += """
            </div>

            <div class="flex-1 bg-slate-800 rounded-xl border border-slate-700 shadow-xl overflow-hidden flex flex-col">
"""
    for idx, day_name in enumerate(display_days):
        day_idx = days.index(day_name)
        active_style = "" if idx == 0 else "display: none;"
        html_content += f'<div id="grid-{day_name}" class="day-grid flex-1 flex flex-col" style="{active_style}">\n'
        html_content += f'    <div class="bg-slate-800 px-6 py-4 border-b border-slate-700 flex justify-between items-center">\n'
        html_content += f'        <h3 class="text-lg font-bold text-white tracking-wide" id="current-day-label-{day_name}">{day_name.upper()}</h3>\n'
        html_content += f'        <span id="count-{day_name}" class="text-xs font-semibold px-2.5 py-1 bg-indigo-500/20 text-indigo-300 rounded-full border border-indigo-500/30">0 classes visible</span>\n'
        html_content += f'    </div>\n'
        html_content += f'    <div class="flex-1 overflow-auto custom-scrollbar p-6">\n'
        html_content += f'        <div class="inline-block min-w-full align-middle">\n'
        html_content += f'            <table class="min-w-full border-collapse" id="table-{day_name}">\n'
        html_content += f'                <thead>\n'
        html_content += f'                    <tr class="bg-slate-800/80 border-b border-slate-700">\n'
        html_content += f'                        <th class="p-3 text-left font-bold text-xs uppercase tracking-wider text-slate-400 room-col border-r border-slate-700">Room / Lab</th>\n'
        
        day_slots = [s for s in slot_info if s["day"] == day_name]
        for slot in day_slots:
            html_content += f'                        <th class="p-2 text-center text-xs font-semibold text-slate-300 border-r border-slate-700 slot-col">{slot["start"]}</th>\n'
        html_content += f'                    </tr>\n'
        html_content += f'                </thead>\n'
        html_content += f'                <tbody class="divide-y divide-slate-700">\n'
        
        for r_idx in sorted_r_indices:
            r_name = extended_room_names[r_idx]
            r_type = extended_room_types[r_idx]
            
            if "⚠️" in r_name:
                used = any(get_room_val(ev["id"]) == r_idx and slot_info[get_start_val(ev["id"])]["day"] == day_name for ev in sorted_events)
                if not used:
                    continue
                    
            row_bg = 'bg-slate-800/30' if r_type == 'Lab' else 'bg-slate-800'
            html_content += f'                    <tr class="{row_bg}">\n'
            html_content += f'                        <td class="p-3 text-xs border-r border-slate-700 font-bold text-white room-col">{r_name}<br><span class="text-[10px] text-slate-400 font-normal">({r_type})</span></td>\n'
            
            c_idx = 0
            while c_idx < len(day_slots):
                abs_slot = day_idx * SLOTS_PER_DAY + c_idx
                ev_here = next((e for e in sorted_events if get_room_val(e["id"]) == r_idx and get_start_val(e["id"]) == abs_slot), None)
                
                if ev_here:
                    dur = ev_here["duration"]
                    cohort = (ev_here["program"], ev_here["semester"], ev_here["section"])
                    color = cohort_colors_html.get(cohort, "#ffffff")
                    
                    edge = _darker(color)
                    html_content += f'                        <td colspan="{dur}" class="p-1 border-r border-slate-700 event-cell" '
                    html_content += f'data-day="{day_name}" data-program="{ev_here["program"]}" data-semester="{ev_here["semester"]}" data-section="{ev_here["section"]}" data-teacher="{ev_here["teacher"]}" title="{html_mod.escape(ev_here["course_name"] + " | " + str(ev_here["program"]) + " S" + str(ev_here["semester"]) + " Sec " + str(ev_here["section"]) + " | " + str(ev_here["teacher"]))}">'
                    html_content += f'                            <div class="text-left rounded px-2 py-1.5 shadow-sm text-slate-900 overflow-hidden h-full flex flex-col justify-center session-card" style="background-color: {color}; border-left: 4px solid {edge};">\n'
                    html_content += f'                                <div class="font-bold text-[10px] leading-tight truncate">{ev_here["course_name"]}</div>\n'
                    html_content += f'                                <div class="text-[9px] font-medium mt-0.5">{ev_here["program"]} S{ev_here["semester"]} Sec {ev_here["section"]} ({ev_here["type"]})</div>\n'
                    html_content += f'                                <div class="text-[8px] font-semibold opacity-80 mt-0.5">👤 {ev_here["teacher"]}</div>\n'
                    html_content += f'                            </div>\n'
                    html_content += f'                        </td>\n'
                    
                    c_idx += dur
                else:
                    html_content += f'                        <td class="p-2 border-r border-slate-700"></td>\n'
                    c_idx += 1
            html_content += f'                    </tr>\n'
        html_content += f'                </tbody>\n'
        html_content += f'            </table>\n'
        html_content += f'        </div>\n'
        html_content += f'    </div>\n'
        html_content += f'</div>\n'

    html_content += """
            </div>
        </main>
    </div>

    <!-- Hidden Printable Area -->
    <div id="print-all-container" class="hidden print-container"></div>

    <script>
        const days_list = """ + str(display_days).replace("'", '"') + """;
        const departmentName = """ + json.dumps(department_name) + """;
        let activeDay = days_list[0];

        function showDay(day) {
            activeDay = day;
            document.querySelectorAll('.day-grid').forEach(el => {
                el.style.display = 'none';
            });
            document.querySelectorAll('.day-tab').forEach(el => {
                el.className = "day-tab px-4 py-2 rounded-lg font-semibold text-sm transition bg-slate-800 text-slate-400 hover:text-white hover:bg-slate-700 border border-slate-700";
            });
            const targetGrid = document.getElementById('grid-'.concat(day));
            if (targetGrid) {
                targetGrid.style.display = 'flex';
            }
            const targetTab = document.getElementById('tab-'.concat(day));
            if (targetTab) {
                targetTab.className = "day-tab px-4 py-2 rounded-lg font-semibold text-sm transition bg-indigo-600 text-white shadow-md";
            }
            applyFilters();
        }

        function toggleAllFilters(checked) {
            const cohortsTab = document.getElementById('sidebar-content-cohorts');
            const isCohortsVisible = cohortsTab && cohortsTab.style.display !== 'none';
            
            // both tabs: Clear All starts from nothing, so ticking any box shows just those classes
            document.querySelectorAll("#sidebar-content-cohorts input[type='checkbox'], #sidebar-content-teachers input[type='checkbox']").forEach(cb => {
                cb.checked = checked;
            });
            applyFilters();
        }

        function toggleFilters() {
            const panel = document.getElementById('filters-panel');
            const hidden = panel.classList.toggle('filters-hidden');
            document.getElementById('filters-toggle').textContent = hidden ? '☰ Show filters' : '☰ Hide filters';
        }

        function switchSidebarTab(tab) {
            if (tab === 'cohorts') {
                document.getElementById('sidebar-content-cohorts').style.display = 'flex';
                document.getElementById('sidebar-content-teachers').style.display = 'none';
                document.getElementById('sidebar-tab-cohorts').className = 'flex-1 py-2 text-xs font-bold text-center text-white border-b-2 border-indigo-500';
                document.getElementById('sidebar-tab-teachers').className = 'flex-1 py-2 text-xs font-bold text-center text-slate-400 border-b-2 border-transparent';
            } else {
                document.getElementById('sidebar-content-cohorts').style.display = 'none';
                document.getElementById('sidebar-content-teachers').style.display = 'flex';
                document.getElementById('sidebar-tab-teachers').className = 'flex-1 py-2 text-xs font-bold text-center text-white border-b-2 border-indigo-500';
                document.getElementById('sidebar-tab-cohorts').className = 'flex-1 py-2 text-xs font-bold text-center text-slate-400 border-b-2 border-transparent';
            }
        }

        function applyFilters() {
            const selectedPrograms = Array.from(document.querySelectorAll('.filter-prog:checked')).map(el => String(el.value));
            const selectedSemesters = Array.from(document.querySelectorAll('.filter-sem:checked')).map(el => String(el.value));
            const selectedSections = Array.from(document.querySelectorAll('.filter-sec:checked')).map(el => String(el.value));
            const selectedTeachers = Array.from(document.querySelectorAll('.filter-teacher:checked')).map(el => String(el.value));

            days_list.forEach(day => {
                let visibleCount = 0;
                document.querySelectorAll(".event-cell[data-day='" + day + "']").forEach(cell => {
                    const prog = String(cell.getAttribute('data-program'));
                    const sem = String(cell.getAttribute('data-semester'));
                    const sec = String(cell.getAttribute('data-section'));
                    const teacher = String(cell.getAttribute('data-teacher'));

                    // A group with nothing ticked does not filter; nothing ticked at all shows nothing.
                    const anyTicked = selectedPrograms.length + selectedSemesters.length + selectedSections.length + selectedTeachers.length > 0;
                    const matchProg = selectedPrograms.length === 0 || selectedPrograms.includes(prog);
                    const matchSem = selectedSemesters.length === 0 || selectedSemesters.includes(sem);
                    const matchSec = selectedSections.length === 0 || selectedSections.includes(sec);
                    const matchTeacher = selectedTeachers.length === 0 || selectedTeachers.includes(teacher);

                    if (anyTicked && matchProg && matchSem && matchSec && matchTeacher) {
                        cell.classList.remove('filtered-out');
                        visibleCount++;
                    } else {
                        cell.classList.add('filtered-out');
                    }
                });
                const countBadge = document.getElementById('count-' + day);
                if (countBadge) {
                    countBadge.textContent = visibleCount + " classes visible";
                }
            });
        }

        function printCurrentDay() {
            const printContainer = document.getElementById("print-all-container");
            const gridEl = document.getElementById("grid-" + activeDay);
            if (gridEl) {
                const tableHTML = gridEl.querySelector('table').outerHTML;
                printContainer.innerHTML = '<div class="print-page"><h1 style="font-size: 11px; font-weight: bold; margin-bottom: 2px; color: black; text-transform: uppercase; text-align: center;">' + departmentName + ' — ' + activeDay.toUpperCase() + ' Schedule</h1>' + tableHTML + '</div>';
                window.print();
                printContainer.innerHTML = "";
            }
        }

        function printAllDays() {
            const printContainer = document.getElementById("print-all-container");
            printContainer.innerHTML = "";
            days_list.forEach(day => {
                const gridEl = document.getElementById("grid-" + day);
                if (gridEl) {
                    const tableHTML = gridEl.querySelector('table').outerHTML;
                    const dayDiv = document.createElement("div");
                    dayDiv.className = "print-page";
                    dayDiv.innerHTML = '<h1 style="font-size: 11px; font-weight: bold; margin-bottom: 2px; color: black; text-transform: uppercase; text-align: center;">' + departmentName + ' — ' + day.toUpperCase() + ' Schedule</h1>' + tableHTML;
                    printContainer.appendChild(dayDiv);
                }
            });
            window.print();
            printContainer.innerHTML = "";
        }

        window.addEventListener("DOMContentLoaded", () => {
            showDay(days_list[0]);
        });
    </script>
</body>
</html>
"""
    
    # Self-contained: the utility styles are built in (no CDN, works offline)
    from core.minicss import css_for
    html_content = html_content.replace("/*UTILITY_CSS*/", css_for(html_content), 1)
    with open("interactive_timetable.html", "w", encoding="utf-8") as f:
        f.write(html_content)

    wb_sem = openpyxl.Workbook()
    font_family_sem = "Segoe UI"
    header_fill_sem = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    zebra_fill_sem = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    header_font_sem = Font(name=font_family_sem, size=11, bold=True, color="FFFFFF")
    body_font_sem = Font(name=font_family_sem, size=10)
    
    def populate_tabular_sheet(ws, title, filtered_set):
        ws.title = title
        ws.views.sheetView[0].showGridLines = True
        headers = ["Event ID", "Program", "Semester", "Course Alias", "Section", "Type", "Teacher", "Class Duration", "Assigned Interval", "Room Assignment", "Notes"]
        
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.font = header_font_sem
            cell.fill = header_fill_sem
            cell.border = thin_border
            
        for row_idx, ev in enumerate(filtered_set, 2):
            eid = ev["id"]
            start_idx = get_start_val(eid)
            dur = ev["duration"]
            day_text = slot_info[start_idx]["day"]
            start_time = slot_info[start_idx]["start"]
            end_time = slot_info[start_idx + dur - 1]["end"]
            assigned_room = extended_room_names[get_room_val(eid)]
            
            row_values = [
                eid, ev["program"], f"Semester {ev['semester']}", ev["course_alias"],
                ev["section"], ev["type"], ev["teacher"], f"{dur * 30} mins",
                f"{day_text} ({start_time} - {end_time})", assigned_room, notes.get(eid, "")
            ]
            
            ws.append(row_values)
            for col_idx in range(1, len(row_values) + 1):
                cell = ws.cell(row=row_idx, column=col_idx)
                cell.border = thin_border
                cell.font = body_font_sem
                if row_idx % 2 == 0:
                    cell.fill = zebra_fill_sem
                    
        ws.freeze_panes = "A2"
        for col in ws.columns:
            max_len = max(len(str(cell.value or '')) for cell in col)
            ws.column_dimensions[get_column_letter(col[0].column)].width = max(max_len + 3, 12)
            
        if len(filtered_set) > 0:
            last_col_letter = get_column_letter(len(headers))
            table_ref = f"A1:{last_col_letter}{len(filtered_set) + 1}"
            safe_table_name = "T_" + "".join(c if c.isalnum() else "_" for c in title)[:25]
            tab = Table(displayName=safe_table_name, ref=table_ref)
            style = TableStyleInfo(name="TableStyleMedium9", showFirstColumn=False, showLastColumn=False, showRowStripes=True, showColumnStripes=True)
            tab.tableStyleInfo = style
            ws.add_table(tab)
            
    populate_tabular_sheet(wb_sem.active, "All Events", sorted_events)
    wb_sem.save("semester_timetable.xlsx")
