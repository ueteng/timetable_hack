"""Tolerant parsing of the values people type into Excel.

Handles times written as text ("8:00", "08:00", "8.30", "0800"), real Excel
time cells, day names in any case or abbreviated ("mon", "Thu"), and the
compact availability notation used by the new workbook, for example:

    Mon-Fri 08:00-12:00; Sun
    Fri 14:00-17:00; Sat; Sun

Every parser raises ValueError with a readable message on bad input, so the
readers can turn it into a validation issue that points at the exact cell.
"""
import datetime
import re

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
DAY_INDEX = {d: i for i, d in enumerate(DAYS)}

_DAY_LOOKUP = {}
for _d in DAYS:
    _DAY_LOOKUP[_d.lower()] = _d
    _DAY_LOOKUP[_d[:3].lower()] = _d
_DAY_LOOKUP.update({"tues": "Tuesday", "wed": "Wednesday", "thur": "Thursday", "thurs": "Thursday"})


def is_blank(value):
    return value is None or (isinstance(value, str) and value.strip() == "")


def parse_day(value):
    """Return the canonical day name ("Monday") or raise ValueError."""
    if is_blank(value):
        raise ValueError("day is empty")
    key = str(value).strip().lower().rstrip(".")
    if key not in _DAY_LOOKUP:
        raise ValueError(f"'{value}' is not a day name (use Monday..Sunday or Mon..Sun)")
    return _DAY_LOOKUP[key]


def parse_time(value):
    """Return a time as "HH:MM" text or raise ValueError.

    Accepts datetime.time / datetime.datetime cells, Excel day fractions
    (0.5 == 12:00) and text such as "8:00", "08:00", "8.30", "0830", "8".
    """
    if is_blank(value):
        raise ValueError("time is empty")
    if isinstance(value, datetime.datetime):
        value = value.time()
    if isinstance(value, datetime.time):
        return f"{value.hour:02d}:{value.minute:02d}"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if 0 <= value < 1:  # Excel stores times as a fraction of a day
            minutes = int(round(value * 24 * 60))
            return f"{minutes // 60:02d}:{minutes % 60:02d}"
        if float(value).is_integer() and 0 <= value <= 24:
            return f"{int(value):02d}:00"
        raise ValueError(f"'{value}' is not a time")
    text = str(value).strip()
    m = re.fullmatch(r"(\d{1,2})(?:[:.](\d{2}))?(?::\d{2})?", text) or re.fullmatch(r"(\d{2})(\d{2})", text)
    if not m:
        raise ValueError(f"'{value}' is not a time (use HH:MM, e.g. 08:30)")
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    if hour > 24 or minute > 59 or (hour == 24 and minute):
        raise ValueError(f"'{value}' is not a valid time")
    return f"{hour:02d}:{minute:02d}"


def time_to_minutes(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def parse_bool(value):
    """Yes/No style cells. Blank is False."""
    if is_blank(value):
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    if text in ("yes", "y", "true", "t", "1", "x", "✓"):
        return True
    if text in ("no", "n", "false", "f", "0", "-"):
        return False
    raise ValueError(f"'{value}' is not yes/no")


def split_list(value):
    """Split a comma / semicolon / newline separated cell into stripped items."""
    if is_blank(value):
        return []
    return [p.strip() for p in re.split(r"[,;\n]", str(value)) if p.strip()]


def parse_days_list(value):
    """"Sat, Sun" / "Mon-Wed" / "Saturday" -> list of canonical day names."""
    days = []
    for part in split_list(value):
        for d in _expand_day_token(part):
            if d not in days:
                days.append(d)
    return days


def _expand_day_token(token):
    token = token.strip()
    if "-" in token:
        a, b = [t.strip() for t in token.split("-", 1)]
        start, end = DAY_INDEX[parse_day(a)], DAY_INDEX[parse_day(b)]
        if end < start:
            raise ValueError(f"day range '{token}' goes backwards")
        return DAYS[start:end + 1]
    return [parse_day(token)]


def parse_time_spec(value):
    """Parse the compact availability notation.

    Returns a list of {"day", "start", "end"} dicts; a day without times
    covers the whole day (start/end are None). Entries are separated by ";"
    or new lines; days inside one entry by "," or a range "Mon-Fri".
    """
    if is_blank(value):
        return []
    rules = []
    for entry in re.split(r"[;\n]", str(value)):
        entry = entry.strip()
        if not entry:
            continue
        m = re.fullmatch(r"(.+?)\s+(\S+)\s*-\s*(\S+)", entry)
        if m and re.match(r"\d", m.group(2)):
            day_part, start, end = m.group(1), parse_time(m.group(2)), parse_time(m.group(3))
            if time_to_minutes(end) <= time_to_minutes(start):
                raise ValueError(f"'{entry}': end time must be after start time")
        else:
            day_part, start, end = entry, None, None
        day_part = re.sub(r"\s*-\s*", "-", day_part.strip())
        day_tokens = [t for t in re.split(r"[,\s]+", day_part) if t]
        days = []
        for tok in day_tokens:
            days.extend(_expand_day_token(tok))
        if not days:
            raise ValueError(f"'{entry}' has no day")
        for d in days:
            rules.append({"day": d, "start": start, "end": end})
    return rules


def format_time_spec(rules):
    """Inverse of parse_time_spec."""
    parts = []
    for r in rules:
        if r.get("start") is None:
            parts.append(r["day"][:3])
        else:
            parts.append(f"{r['day'][:3]} {r['start']}-{r['end']}")
    return "; ".join(parts)
