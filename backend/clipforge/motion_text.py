"""Animated text on a piece of an Agent Studio timeline: the owner's words, or words the Director proposed. No AI here.

It is not a caption: captions show what was heard and nothing here touches them. A text is measured, sized and placed
by the opening title's own code, clear of the captions, labels, faces and YouTube's controls for the seconds it shows.
"""

from __future__ import annotations

from typing import Any

from .captions import _ass_colour, _ass_time, _escape
from .title_overlay import FRAME_W, Layout, Obstacle, TitleOverlay, _stages, _tags, obstacles, place

FONT, SIZE, COLOR = "Montserrat Black", 92, "#FFE11A"  # yellow, so it does not read as one more caption
OUTLINE, SHADOW = 7, 3
TYPE_STEP = 0.045  # seconds per letter
WORD_STEP = 0.18  # seconds per word
REVEAL_SHARE = 0.4  # a text is fully written within this share of its time, so it can be read
MIN_SHOWN = 1.0


def layouts(texts: list[dict[str, Any]], length: float, placement: dict[str, Any], caption_size: int, caption_outline: int,
            caption_lines: list[dict], story: dict[str, Any], faces: list[tuple[float, list]],
            others: list[tuple[float, float, Obstacle]]) -> list[tuple[float, str, Layout]]:
    """(clip time, animation, where and how large) for each text. `faces` are (clip time, face boxes); `others` are
    (from, to, box) of what else is on screen."""
    out: list[tuple[float, str, Layout]] = []
    for x in texts:
        a = float(x["at"])
        b = min(length, a + float(x["seconds"]))
        if b - a < 0.5:
            continue
        there = dict(placement)
        label = there.get("label")
        if label and a >= float(label.get("until", 2.5)):
            there["label"] = None
        lines = [ln for ln in caption_lines if float(ln["start"]) < b and float(ln["end"]) > a]
        block = obstacles(there, caption_size, caption_outline, lines, story, b)
        block += [o for s, e, o in others if s < b and e > a]
        block += [Obstacle(ly.box, "another text") for t, _k, ly in out if t < b and t + ly.seconds > a]
        kind = x["animation"]
        spec = TitleOverlay(text=x["text"], seconds=round(b - a, 2), font=FONT, size=SIZE, text_color=COLOR, outline=OUTLINE,
                            shadow=SHADOW, position=x["position"],
                            animation_in=kind if kind in ("pop", "slide", "fade") else "none")
        seen = [boxes for t, boxes in faces if a - 0.5 <= t <= b + 0.5]
        ly = place(spec, b - a, block, seen)
        if ly is not None:
            out.append((a, kind, ly))
    return out


def _written(lines: list[str], kind: str, seconds: float) -> str:
    """The text appearing letter by letter or word by word. Every letter has its place from the start, so nothing moves."""
    units = [list(ln) if kind == "typewriter" else ln.split(" ") for ln in lines]
    count = sum(len([u for u in row if u.strip()]) for row in units)
    step = min(TYPE_STEP if kind == "typewriter" else WORD_STEP, seconds * REVEAL_SHARE / max(count, 1))
    rows, n = [], 0
    for row in units:
        parts = []
        for u in row:
            if not u.strip():
                parts.append(u)
                continue
            at = round(n * step * 1000)
            parts.append(f"{{\\alpha&HFF&\\t({at},{at + 60},\\1a&H00&\\3a&H00&\\4a&H60&)}}{_escape(u)}")
            n += 1
        rows.append(("" if kind == "typewriter" else " ").join(parts))
    return "\\N".join(rows)


def add_to_ass(ass: str, placed: list[tuple[float, str, Layout]]) -> str:
    """The texts' styles and events added to a clip's caption file, above the captions and below the opening title."""
    styles, events = [], []
    for n, (at, kind, ly) in enumerate(placed, start=1):
        colour = _ass_colour(ly.spec.text_color)
        styles.append(f"Style: Text{n},{ly.spec.font},{ly.block.size},{colour},{colour},&H00000000,"
                      f"{_ass_colour('#000000', 0x60)},0,0,0,0,100,100,1,0,1,{OUTLINE},{SHADOW},5,0,0,0,1")
        y = ly.block.parts(ly.top)["title"]
        plain = "\\N".join(_escape(ln) for ln in ly.block.lines)
        for stage, a, b in _stages(ly):
            text = _written(ly.block.lines, kind, ly.seconds) if stage == "hold" and kind in ("typewriter", "words") else plain
            events.append(f"Dialogue: 4,{_ass_time(at + a)},{_ass_time(at + b)},Text{n},,0,0,0,,"
                          f"{{{_tags(ly, stage, FRAME_W / 2, y)}}}{text}")
    if not events:
        return ass
    ass = ass.replace("\n\n[Events]", "\n" + "\n".join(styles) + "\n\n[Events]", 1)
    return ass.rstrip("\n") + "\n" + "\n".join(events) + "\n"


def summary(placed: list[tuple[float, str, Layout]]) -> list[dict[str, Any]]:
    return [{"at": round(at, 2), "seconds": ly.seconds, "text": ly.spec.text, "animation": kind, "position": ly.zone,
             "size": ly.block.size, "note": ly.note.replace("The title", "It") if ly.note else None, "overlaps": ly.overlaps} for at, kind, ly in placed]
