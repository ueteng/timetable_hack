"""Reads an Excel sheet by its header names instead of column positions.

Extra columns are ignored, columns may be in any order, and header spelling is
forgiving ("Start Time", "start", "START" all match). Each row comes back with
a helper to name the exact cell when something is wrong.
"""
from openpyxl.utils import get_column_letter

from core import timeparse as tp


def norm(text):
    return "".join(ch for ch in str(text or "").lower() if ch.isalnum())


class Row(dict):
    def __init__(self, sheet, row_number, values, col_letters):
        super().__init__(values)
        self.sheet = sheet
        self.row_number = row_number
        self._cols = col_letters

    def where(self, key=None):
        if key and key in self._cols:
            return f"{self.sheet}!{self._cols[key]}{self.row_number}"
        return f"{self.sheet} row {self.row_number}"

    def text(self, key):
        v = self.get(key)
        if tp.is_blank(v):
            return ""
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        return str(v).strip()


def read_table(wb, sheet_name, columns, issues, required=True):
    """columns: {key: [accepted header names]}; a key ending in '!' is required.

    Returns a list of Row, or [] if the sheet is missing (an error only when
    required=True). Rows whose cells are all blank are skipped.
    """
    if sheet_name not in wb.sheetnames:
        match = next((s for s in wb.sheetnames if norm(s) == norm(sheet_name)), None)
        if match is None:
            if required:
                issues.error(sheet_name, f"Sheet '{sheet_name}' is missing from the workbook")
            return []
        sheet_name = match
    ws = wb[sheet_name]
    rows_iter = ws.iter_rows(values_only=True)
    try:
        header = next(rows_iter)
    except StopIteration:
        return []

    header_norm = [norm(h) for h in header]
    col_index, col_letters = {}, {}
    for key, names in columns.items():
        is_required = key.endswith("!")
        clean_key = key.rstrip("!")
        found = None
        for name in names:
            if norm(name) in header_norm:
                found = header_norm.index(norm(name))
                break
        if found is None:
            if is_required:
                issues.error(sheet_name, f"Sheet '{sheet_name}' has no '{names[0]}' column")
            continue
        col_index[clean_key] = found
        col_letters[clean_key] = get_column_letter(found + 1)

    rows = []
    for offset, raw in enumerate(rows_iter, start=2):
        if raw is None or all(tp.is_blank(c) for c in raw):
            continue
        values = {k: (raw[i] if i < len(raw) else None) for k, i in col_index.items()}
        rows.append(Row(sheet_name, offset, values, col_letters))
    return rows
