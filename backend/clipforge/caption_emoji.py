"""Emoji beside the captions (approved by the owner on 2026-12-09). Off unless the caption style turns it on.

An emoji is a picture drawn just above the caption line, never a word: the words on screen stay exactly what
was heard, and every caption check is unchanged. Which emoji is chosen by code, from the fixed list below,
when a word on it is said; the AI is never asked. At most one emoji per caption line, and never two within
GAP seconds, so the picture does not fill up.

The pictures are Google's Noto Emoji (the ones Android phones show; Apache 2.0, no credit needed), kept in
tools\\emoji as emoji_u<code>.png. Apple's iPhone emoji are not licensed for use in videos. A missing picture
is skipped and reported, never replaced by another.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

GAP = 2.0  # seconds between two emoji at least
MIN_SHOW = 0.8  # an emoji stays at least this long, even if its line ends sooner
POP = 0.15  # seconds the emoji takes to grow in
SIZE = 110  # pixels at 1080 wide
LIFT = 14  # pixels between the emoji and the top of the caption line

# emoji code point(s) -> words that bring it up (lower case, as said; simple endings are matched too)
EMOJI: dict[str, tuple[str, ...]] = {
    "1f602": ("laugh", "laughing", "laughed", "lol", "haha", "hahaha", "funny", "hilarious"),
    "1f525": ("fire", "lit", "flames"),
    "1f4b0": ("money", "cash", "dollar", "dollars", "rich", "paid", "million", "millions", "billion"),
    "2764": ("love", "loved", "loving", "heart"),
    "1f631": ("scared", "scary", "terrifying", "horror", "nightmare"),
    "1f62e": ("wow", "whoa", "woah", "omg"),
    "1f92f": ("crazy", "insane", "unbelievable", "mindblowing"),
    "1f389": ("party", "celebrate", "celebration", "congratulations", "congrats", "birthday"),
    "1f3c6": ("win", "won", "winner", "winning", "champion", "champions", "victory", "trophy"),
    "1f480": ("dead", "died", "dying", "killed", "skull"),
    "1f62d": ("cry", "crying", "cried", "tears"),
    "1f621": ("angry", "furious", "rage"),
    "1f914": ("wonder", "wondering", "hmm", "suspicious"),
    "26a1": ("fast", "faster", "fastest", "speed", "lightning"),
    "1f680": ("rocket", "launch", "launched"),
    "1f3ae": ("game", "games", "gaming", "gamer", "controller"),
    "26bd": ("football", "soccer"),
    "1f355": ("pizza",),
    "1f354": ("burger", "burgers", "hamburger"),
    "1f436": ("dog", "dogs", "puppy"),
    "1f431": ("cat", "cats", "kitten"),
    "1f697": ("car", "cars"),
    "1f4aa": ("strong", "strength", "gym", "workout", "muscle", "muscles"),
    "1f64f": ("thank", "thanks", "grateful", "pray", "praying"),
    "1f451": ("king", "queen", "crown"),
    "1f4af": ("perfect", "hundred", "percent"),
    "1f976": ("cold", "freezing", "frozen"),
    "1f634": ("sleep", "sleeping", "asleep", "tired", "sleepy"),
    "1f3b5": ("music", "song", "songs", "sing", "singing"),
    "1f494": ("heartbroken", "heartbreak", "breakup"),
    "1f91d": ("deal", "partner", "partners", "agreement"),
    "274c": ("wrong", "mistake", "fail", "failed"),
    "1f3af": ("target", "aim", "bullseye"),
    "1f30d": ("world", "earth", "planet"),
    "1f4a1": ("idea", "ideas", "genius"),
    "23f0": ("late", "deadline", "hurry"),
    "1f340": ("lucky", "luck"),
    "1f947": ("gold", "medal"),
    "1f60d": ("beautiful", "gorgeous", "cute"),
    "1f929": ("amazing", "awesome", "incredible", "epic"),
    "1f44f": ("clap", "applause", "bravo"),
    "1f62c": ("awkward", "yikes", "oops"),
    "1f92b": ("secret", "secrets"),
    "1f4a3": ("bomb", "explode", "exploded", "explosion", "boom"),
}
_WORD_TO_CODE = {w: code for code, words in EMOJI.items() for w in words}
_EDGE = re.compile(r"[^\w']+")


def code_for(word: str) -> str | None:
    """The emoji for one spoken word, or None. "Laughing!" -> 1f602; "cars" -> 1f697."""
    core = _EDGE.sub("", word.lower().replace("’", "'")).strip("'")
    if not core:
        return None
    if core in _WORD_TO_CODE:
        return _WORD_TO_CODE[core]
    for end in ("'s", "s", "es"):
        if core.endswith(end) and core[: -len(end)] in _WORD_TO_CODE:
            return _WORD_TO_CODE[core[: -len(end)]]
    return None


def pick(lines: list[dict[str, Any]], length: float) -> list[dict[str, Any]]:
    """Which emoji show when: the first listed word of a caption line, from when it is said until the line ends
    (at least MIN_SHOW), one per line, GAP seconds apart. `lines` are the caption lines on the clip's clock."""
    out: list[dict[str, Any]] = []
    for line in lines:
        for w in line.get("words") or []:
            code = code_for(str(w.get("w", "")))
            if code is None:
                continue
            t = float(w["s"])
            if out and t - out[-1]["start"] < GAP:
                break
            end = min(length, max(float(line["end"]), t + MIN_SHOW))
            out.append({"start": round(t, 3), "end": round(end, 3), "code": code, "word": str(w.get("w", ""))})
            break
    return out


def image_path(folder: Path, code: str) -> Path:
    return folder / f"emoji_u{code}.png"


def load(folder: Path, picks: list[dict[str, Any]]) -> tuple[dict[str, Any], list[str]]:
    """The pictures the picks need, as BGRA arrays, and the codes whose picture is missing."""
    from .title_overlay import load_logo

    images, missing = {}, []
    for code in sorted({p["code"] for p in picks}):
        img = load_logo(image_path(folder, code))
        if img is None:
            missing.append(code)
        else:
            images[code] = img
    return images, missing


def anchor_y(position: float, size: float, outline: float, frame_h: float = 1920.0) -> float:
    """The centre height of an emoji, just above a one-line caption at `position` % down the frame."""
    top = frame_h * position / 100 - (size * 0.7 + outline)
    return top - LIFT - SIZE / 2


def with_emoji(draw: Callable[[Any, float], Any], picks: list[dict[str, Any]], images: dict[str, Any],
               centre_y: float, out_w: int) -> Callable[[Any, float], Any]:
    """The frame drawer with each emoji blended in over its time, growing in over POP seconds."""
    shown = [p for p in picks if p["code"] in images]
    if not shown:
        return draw
    import cv2
    import numpy as np

    k = out_w / 1080

    def drawn(frame, t: float):
        out = draw(frame, t)
        for p in shown:
            if not p["start"] <= t < p["end"]:
                continue
            grow = min(1.0, (t - p["start"]) / POP)
            scale = 0.6 + 0.4 * grow
            side = max(2, round(SIZE * scale * k))
            img = cv2.resize(images[p["code"]], (side, side), interpolation=cv2.INTER_AREA)
            x0, y0 = round(out_w / 2 - side / 2), round(centre_y * k - side / 2)
            H, W = out.shape[:2]
            ax0, ay0, ax1, ay1 = max(x0, 0), max(y0, 0), min(x0 + side, W), min(y0 + side, H)
            if ax1 <= ax0 or ay1 <= ay0:
                continue
            piece = img[ay0 - y0:ay1 - y0, ax0 - x0:ax1 - x0]
            a = (piece[:, :, 3:4].astype(np.float32) / 255.0) * grow
            region = out[ay0:ay1, ax0:ax1].astype(np.float32)
            out[ay0:ay1, ax0:ax1] = (region * (1 - a) + piece[:, :, :3].astype(np.float32) * a).astype(np.uint8)
        return out

    return drawn
