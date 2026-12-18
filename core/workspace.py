"""Per-visitor workspaces.

Each visitor (one browser tab, kept across refreshes by the `ws` value in the address) gets
its own folder under `workspaces/`, holding their input workbook, config.json, outputs and
run history. Nothing is shared between visitors, and no login is needed.

The engine reads and writes files relative to the current folder. A web server runs every
visitor in one process, and the current folder belongs to the whole process, so the app
holds a lock while a page is built inside a visitor's folder (`inside`), and lets go of it
while it waits (`pause`). The solver itself runs as a separate process started in the
visitor's folder, so it never needs the lock.
"""
import contextlib
import os
import re
import secrets
import shutil
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.environ.get("TIMETABLE_WORKSPACES", os.path.join(ROOT, "workspaces"))
EXAMPLE = os.path.join(ROOT, "examples", "example_bsee.xlsx")
DEMO = os.path.join(ROOT, "examples", "demo")   # ready results: timetable, room plan, run history
DEFAULT_CONFIG = os.path.join(ROOT, "config.json")
KEEP_DAYS = float(os.environ.get("TIMETABLE_WORKSPACE_DAYS", "3"))

_ID = re.compile(r"^[a-z0-9]{8,32}$")
_lock = threading.RLock()


def valid_id(ws_id):
    return bool(ws_id) and bool(_ID.match(ws_id))


def new_id():
    return secrets.token_hex(6)


def path(ws_id):
    if not valid_id(ws_id):
        raise ValueError(f"bad workspace id {ws_id!r}")
    return os.path.join(BASE, ws_id)


def ensure(ws_id):
    """Creates the workspace on first use, filled with the example, and returns its folder."""
    folder = path(ws_id)
    if not os.path.isdir(folder):
        os.makedirs(BASE, exist_ok=True)
        clean_old()
        tmp = folder + ".new"
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        reset(tmp)
        os.replace(tmp, folder)
    os.utime(folder)
    return folder


def reset(folder):
    """Puts the example workbook, the default settings and the ready demo results in a folder."""
    if os.path.exists(EXAMPLE):
        shutil.copy(EXAMPLE, os.path.join(folder, "timetable_input.xlsx"))
    if os.path.exists(DEFAULT_CONFIG):
        shutil.copy(DEFAULT_CONFIG, os.path.join(folder, "config.json"))
    if os.path.isdir(DEMO):
        shutil.copytree(DEMO, folder, dirs_exist_ok=True)


def clean_old(days=KEEP_DAYS):
    """Removes workspaces nobody has opened for `days` days."""
    if not os.path.isdir(BASE):
        return
    limit = time.time() - days * 86400
    for name in os.listdir(BASE):
        folder = os.path.join(BASE, name)
        try:
            if os.path.isdir(folder) and os.path.getmtime(folder) < limit:
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            pass


_current = threading.local()


@contextlib.contextmanager
def inside(folder):
    """Runs the block with `folder` as the current folder, one visitor at a time."""
    _lock.acquire()
    previous = os.getcwd()
    _current.folder = folder
    try:
        os.chdir(folder)
        yield folder
    finally:
        os.chdir(previous)
        _current.folder = None
        _lock.release()


def pause(seconds):
    """Waits without holding up other visitors, then returns to this visitor's folder."""
    folder = getattr(_current, "folder", None)
    if folder is None:
        time.sleep(seconds)
        return
    _lock.release()
    try:
        time.sleep(seconds)
    finally:
        _lock.acquire()
        os.chdir(folder)
