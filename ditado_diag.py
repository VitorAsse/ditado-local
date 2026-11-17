"""Temporary local diagnostics: hotkey latency and window activity.

Writes only timings, event names and caller function names (never text, audio
or clipboard) to %LOCALAPPDATA%/faster-whisper/diagnostics/hotkey.log.
Writing happens on a background thread so the hotkey path only enqueues.
"""

import ctypes
import os
import queue
import sys
import threading
import time
from pathlib import Path

LOG_PATH = Path(os.environ.get("LOCALAPPDATA", ".")) / "faster-whisper" / "diagnostics" / "hotkey.log"
MAX_BYTES = 2_000_000

_queue = queue.SimpleQueue()
_press = {"t": None, "mode": None}
_first_audio = {"t": None}
_started = False
_lock = threading.Lock()


class _MemoryStatus(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _free_ram_mb():
    try:
        status = _MemoryStatus(dwLength=ctypes.sizeof(_MemoryStatus))
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
        return int(status.ullAvailPhys / 1_048_576)
    except Exception:
        return -1


def _writer():
    while True:
        line = _queue.get()
        try:
            LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            if LOG_PATH.exists() and LOG_PATH.stat().st_size > MAX_BYTES:
                LOG_PATH.replace(LOG_PATH.with_suffix(".old.log"))
            with open(LOG_PATH, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except Exception:
            pass


def _ensure_writer():
    global _started
    if _started:
        return
    with _lock:
        if not _started:
            threading.Thread(target=_writer, name="ditado-diag", daemon=True).start()
            _started = True


def caller(depth=4):
    names = []
    try:
        frame = sys._getframe(2)
        while frame is not None and len(names) < depth:
            names.append(frame.f_code.co_name)
            frame = frame.f_back
    except Exception:
        pass
    return "<".join(names)


def since_press_ms():
    start = _press["t"]
    return None if start is None else round((time.perf_counter() - start) * 1000, 1)


def log(event, **fields):
    _ensure_writer()
    stamp = time.strftime("%H:%M:%S") + f".{int(time.time() * 1000) % 1000:03d}"
    parts = [stamp, event]
    for key, value in fields.items():
        parts.append(f"{key}={value}")
    _queue.put(" ".join(parts))


def mark_press(mode):
    _press["t"] = time.perf_counter()
    _press["mode"] = mode
    _first_audio["t"] = None
    log("press", mode=mode, free_ram_mb=_free_ram_mb())


def first_audio():
    """Called from the audio callback; logs only the first chunk after a press."""
    if _first_audio["t"] is None and _press["t"] is not None:
        _first_audio["t"] = time.perf_counter()
        log("first_audio", ms=since_press_ms())


def step(name, started_at):
    log("step", name=name, ms=round((time.perf_counter() - started_at) * 1000, 1), since_press=since_press_ms())


_heartbeat = {"t": time.perf_counter()}


def beat():
    _heartbeat["t"] = time.perf_counter()


def start_watchdog(main_ident, threshold=0.25, interval=0.05):
    """Log the UI thread stack whenever it stops beating for longer than threshold."""
    import traceback

    def run():
        stall_logged = None
        last_stack = None
        while True:
            time.sleep(interval)
            stalled = time.perf_counter() - _heartbeat["t"]
            if stalled < threshold:
                if stall_logged is not None:
                    log("stall_end", ms=round((time.perf_counter() - stall_logged) * 1000 + threshold * 1000))
                stall_logged = None
                last_stack = None
                continue
            frame = sys._current_frames().get(main_ident)
            if frame is None:
                continue
            stack = " | ".join(
                f"{os.path.basename(item.filename)}:{item.lineno}:{item.name}"
                for item in traceback.extract_stack(frame)[-8:]
            )
            if stall_logged is None:
                stall_logged = time.perf_counter()
                log("stall", ms=round(stalled * 1000), stack=stack)
            elif stack != last_stack:
                log("stall_stack", ms=round(stalled * 1000), stack=stack)
            last_stack = stack

    threading.Thread(target=run, name="ditado-diag-watchdog", daemon=True).start()
