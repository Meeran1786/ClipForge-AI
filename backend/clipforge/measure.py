"""How much memory a job stage really used: this process and the programs it started (FFmpeg), sampled while it runs.

No extra package: Windows' own process functions, or `ps` elsewhere. Where neither works the figure is None, never a guess."""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from os import getpid

EVERY = 0.5  # seconds between samples; a shorter spike can be missed


def _tree(rows: list[tuple[int, int]], root: int) -> set[int]:
    children: dict[int, list[int]] = {}
    for pid, parent in rows:
        children.setdefault(parent, []).append(pid)
    found, todo = set(), [root]
    while todo:
        pid = todo.pop()
        if pid not in found:
            found.add(pid)
            todo += children.get(pid, [])
    return found


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes as w

    class _Entry(ctypes.Structure):
        _fields_ = [("dwSize", w.DWORD), ("cntUsage", w.DWORD), ("pid", w.DWORD), ("heap", ctypes.c_size_t),
                    ("module", w.DWORD), ("threads", w.DWORD), ("parent", w.DWORD), ("base", w.LONG),
                    ("flags", w.DWORD), ("exe", w.WCHAR * 260)]

    class _Memory(ctypes.Structure):
        _fields_ = [("cb", w.DWORD), ("faults", w.DWORD), *((n, ctypes.c_size_t) for n in (
            "peak_working_set", "working_set", "peak_paged", "paged", "peak_nonpaged", "nonpaged", "pagefile",
            "peak_pagefile"))]

    _k = ctypes.WinDLL("kernel32", use_last_error=True)
    _k.CreateToolhelp32Snapshot.argtypes, _k.CreateToolhelp32Snapshot.restype = [w.DWORD, w.DWORD], w.HANDLE
    _k.Process32FirstW.argtypes = _k.Process32NextW.argtypes = [w.HANDLE, ctypes.POINTER(_Entry)]
    _k.OpenProcess.argtypes, _k.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
    _k.CloseHandle.argtypes = [w.HANDLE]
    _k.K32GetProcessMemoryInfo.argtypes = [w.HANDLE, ctypes.POINTER(_Memory), w.DWORD]

    def used_bytes() -> int | None:
        snap = _k.CreateToolhelp32Snapshot(0x2, 0)  # every process
        if not snap or snap == w.HANDLE(-1).value:
            return None
        rows, entry = [], _Entry(dwSize=ctypes.sizeof(_Entry))
        try:
            more = _k.Process32FirstW(snap, ctypes.byref(entry))
            while more:
                rows.append((entry.pid, entry.parent))
                more = _k.Process32NextW(snap, ctypes.byref(entry))
        finally:
            _k.CloseHandle(snap)
        total = 0
        for pid in _tree(rows, getpid()):
            handle = _k.OpenProcess(0x1000, False, pid)  # limited information only
            if not handle:
                continue  # it has just ended
            try:
                m = _Memory(cb=ctypes.sizeof(_Memory))
                if _k.K32GetProcessMemoryInfo(handle, ctypes.byref(m), m.cb):
                    total += m.working_set
            finally:
                _k.CloseHandle(handle)
        return total or None
else:
    def used_bytes() -> int | None:
        try:
            out = subprocess.run(["ps", "-axo", "pid=,ppid=,rss="], capture_output=True, text=True, timeout=5).stdout
            rows = [tuple(int(x) for x in ln.split()) for ln in out.splitlines() if len(ln.split()) == 3]
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
        mine = _tree([(p, q) for p, q, _ in rows], getpid())
        return sum(kb for p, _q, kb in rows if p in mine) * 1024 or None


class Measured:
    """`with Measured() as m: ...` and then `m.result()`: seconds, and the most memory in use at a sample."""

    def __enter__(self) -> "Measured":
        self._start, self._peak, self._stop = time.monotonic(), 0, threading.Event()
        self._sample()
        self._thread = threading.Thread(target=self._loop, name="clipforge-measure", daemon=True)
        self._thread.start()
        return self

    def _sample(self) -> None:
        try:
            self._peak = max(self._peak, used_bytes() or 0)
        except Exception:  # measuring must never fail the work it measures
            pass

    def _loop(self) -> None:
        while not self._stop.wait(EVERY):
            self._sample()

    def __exit__(self, *_exc) -> None:
        self._stop.set()
        self._thread.join(2)
        self._sample()
        self.seconds = round(time.monotonic() - self._start, 1)

    def result(self) -> dict:
        return {"seconds": self.seconds, "peak_mb": round(self._peak / 1024**2) if self._peak else None}
