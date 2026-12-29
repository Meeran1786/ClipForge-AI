"""Scene cuts and on-screen motion, read from the 360p preview copy.

FFmpeg hands over four tiny frames a second, so even a three-hour video is one
quick pass.
"""

from __future__ import annotations

import math
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

import numpy as np

from ..config import Settings
from ..media import MediaError

FPS = 4
W, H = 64, 36
HOP = 0.5
CUT_MIN = 0.08  # share of full-scale change that can be a cut at all
CUT_RATIO = 4.0  # ...and how many times the recent motion it must be
CUT_GAP = 1.0  # seconds between cuts
BLACK = 18.0  # mean brightness (0-255) at or below which a frame counts as black
FADE_FROM = 40.0  # a fade starts from a picture at least this bright ...
FADE_MIN, FADE_MAX = 0.5, 2.0  # ... and takes this long (seconds) to reach black, or to leave it
MOVE_PX = 4.0  # whole-picture shift between two frames (of 64 px wide) that counts as a sudden camera move
MOVE_RESPONSE = 0.15  # phase-correlation peak below which the shift is not trusted
EXPLAINED = 0.5  # ... and the shift must leave at most this share of the change between the two frames

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def analyse_video(
    settings: Settings,
    video: Path,
    duration: float | None,
    on_progress: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    if not settings.ffmpeg:
        raise MediaError("ffmpeg is not installed (expected in tools\\ffmpeg)")
    frame_bytes = W * H * 3
    cmd = [
        settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(video),
        "-an", "-vf", f"fps={FPS},scale={W}:{H}", "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
    ]
    diffs: list[float] = []
    luma: list[float] = []
    shifts: list[tuple[float, float, float]] = []
    expected = max(1.0, (duration or 0) * FPS)
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, creationflags=_NO_WINDOW)
        try:
            assert proc.stdout is not None
            previous: np.ndarray | None = None
            previous_gray: np.ndarray | None = None
            while True:
                raw = proc.stdout.read(frame_bytes)
                if len(raw) < frame_bytes:
                    break
                frame = np.frombuffer(raw, dtype=np.uint8).astype(np.int16)
                diffs.append(0.0 if previous is None else float(np.abs(frame - previous).mean() / 255.0))
                gray = frame.reshape(H, W, 3).astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
                luma.append(float(gray.mean()))
                shifts.append((0.0, 0.0, 0.0) if previous is None else _shift(previous_gray, gray))
                previous, previous_gray = frame, gray
                if on_progress and len(diffs) % (FPS * 30) == 0:
                    on_progress(min(0.99, len(diffs) / expected))
            proc.wait()
        except BaseException:
            proc.kill()
            proc.wait()
            raise
        if proc.returncode != 0:
            err.seek(0)
            tail = err.read().decode("utf-8", "replace").strip().splitlines()[-2:]
            raise MediaError(f"ffmpeg failed: {' | '.join(tail) or 'no output'}")

    d = np.asarray(diffs, dtype=np.float32)
    cuts: list[float] = []
    look_back = FPS * 2
    for i in range(1, len(d)):
        recent = d[max(1, i - look_back):i]
        usual = float(np.median(recent)) if len(recent) else 0.0
        if d[i] >= CUT_MIN and d[i] >= CUT_RATIO * usual:
            t = i / FPS
            if not cuts or t - cuts[-1] >= CUT_GAP:
                cuts.append(round(t, 2))

    per = round(HOP * FPS)
    usable = len(d) - len(d) % per
    motion = d[:usable].reshape(-1, per).max(axis=1) if usable else np.array([], dtype=np.float32)
    return {
        "hop": HOP,
        "frames": len(d),
        "motion": [round(float(v), 4) for v in motion],
        "cuts": cuts,
        "fps": FPS,
        "luma": [round(v, 1) for v in luma],
        "fades": find_fades(luma, FPS),
        "camera_moves": find_camera_moves(shifts, list(d), cuts, FPS),
    }


_WINDOW: np.ndarray | None = None


def _shift(a: np.ndarray, b: np.ndarray) -> tuple[float, float, float]:
    """How far the whole picture moved between two small grey frames (dx, dy in pixels) and how sure that is."""
    import cv2

    global _WINDOW
    if _WINDOW is None:
        _WINDOW = cv2.createHanningWindow((W, H), cv2.CV_32F)
    if float(a.std()) < 2.0 or float(b.std()) < 2.0:  # a flat picture has no position to follow
        return 0.0, 0.0, 0.0
    (dx, dy), response = cv2.phaseCorrelate(a.copy(), b.copy(), _WINDOW)  # it windows its inputs in place
    if math.hypot(dx, dy) >= MOVE_PX:
        # Only a move of the whole picture counts: shifted back, the earlier frame must explain most of the
        # change. Something moving inside a still shot (a player, an animation) does not.
        m = np.float32([[1, 0, dx], [0, 1, dy]])
        moved = cv2.warpAffine(a, m, (W, H), borderMode=cv2.BORDER_REFLECT)
        ix, iy = int(math.ceil(abs(dx))) + 1, int(math.ceil(abs(dy))) + 1
        inner = (slice(iy, H - iy), slice(ix, W - ix))
        if inner[0].start >= inner[0].stop or inner[1].start >= inner[1].stop:
            return 0.0, 0.0, 0.0
        raw = float(np.abs(b[inner] - a[inner]).mean())
        left = float(np.abs(b[inner] - moved[inner]).mean())
        if raw <= 0 or left > EXPLAINED * raw:
            response = 0.0
    return round(float(dx), 2), round(float(dy), 2), round(float(response), 3)


def find_fades(luma: list[float], fps: float) -> list[dict[str, Any]]:
    """Fades to black and up from black: a steady fall (or rise) in brightness lasting 0.5-2 s.

    A jump straight to black is a cut, not a fade. Confidence is how steady the change is."""
    out: list[dict[str, Any]] = []
    n = len(luma)
    longest = int(round(FADE_MAX * fps))
    for i in range(1, n):
        if luma[i] <= BLACK < luma[i - 1]:  # arrives at black: was it a fade out?
            j = i
            while j > 0 and i - j < longest and luma[j - 1] > luma[j] + 0.5:
                j -= 1
            fade = _fade(luma, j, i, fps, "fade_out")
            if fade:
                out.append(fade)
        if luma[i - 1] <= BLACK < luma[i]:  # leaves black: a fade in?
            k = i
            while k < n - 1 and k - (i - 1) < longest and luma[k + 1] > luma[k] + 0.5:
                k += 1
            fade = _fade(luma, i - 1, k, fps, "fade_in")
            if fade:
                out.append(fade)
    return out


def _fade(luma: list[float], a: int, b: int, fps: float, kind: str) -> dict[str, Any] | None:
    seconds = (b - a) / fps
    bright = max(luma[a], luma[b])
    if seconds < FADE_MIN or bright < FADE_FROM:
        return None
    steps = np.abs(np.diff(np.asarray(luma[a:b + 1], dtype=np.float32)))
    steady = 1.0 - float(steps.max() / max(steps.sum(), 1e-6))  # one big jump inside is less like a fade
    return {"kind": kind, "start": round(a / fps, 2), "end": round(b / fps, 2), "source": "measured",
            "confidence": round(max(0.0, min(1.0, 0.4 + 0.6 * steady)), 2)}


def find_camera_moves(shifts: list[tuple[float, float, float]], diffs: list[float], cuts: list[float],
                      fps: float) -> list[dict[str, Any]]:
    """Sudden camera moves: the whole picture sliding by a lot between frames (a whip pan or a jolt), not a cut."""
    out: list[dict[str, Any]] = []
    cut_frames = {int(round(c * fps)) + k for c in cuts for k in (-1, 0, 1)}  # a cut is not a camera move
    run: list[int] = []

    def close() -> None:
        if not run:
            return
        dx = sum(shifts[i][0] for i in run)
        dy = sum(shifts[i][1] for i in run)
        direction = ("left" if dx < 0 else "right") if abs(dx) >= abs(dy) else ("up" if dy < 0 else "down")
        conf = float(np.mean([shifts[i][2] for i in run]))
        out.append({"kind": "camera_move", "start": round((run[0] - 1) / fps, 2), "end": round(run[-1] / fps, 2),
                    "picture_moves": direction, "pixels": round(float(np.hypot(dx, dy)) * 1920 / W),
                    "source": "measured", "confidence": round(min(1.0, conf * 1.5), 2)})
        run.clear()

    for i, (dx, dy, response) in enumerate(shifts):
        if i not in cut_frames and response >= MOVE_RESPONSE and np.hypot(dx, dy) >= MOVE_PX:
            run.append(i)
        else:
            close()
    close()
    return out
