"""Manual clip editor (11.5): the owner's edit layer over the AI's cut. No AI.

The layer holds new start and end times (source seconds) and caption word fixes keyed by the word's start time.
It is applied by setting the clip's segments and passing the word fixes to the caption builder, so the edited
clip goes through the same cut, music, framing, caption, render and quality-check code as any other. The source
video is never touched. Every save is a revision, and the AI's own version is kept so it can be restored exactly.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from .colour import NATURAL, Colour

MIN_SECONDS = 3.0
MAX_SECONDS = 180.0  # YouTube's Shorts limit
EDGE = 0.02  # a boundary this close to a word's edge is on the edge, not inside the word
SENTENCE_END = (".", "!", "?", "…")
FOLLOW_ON = 0.7  # a next word starting within this many seconds carries the sentence on


CROP_LAYOUTS = ("full", "reaction")  # the layouts whose picture is one crop the owner can move
TRANSITIONS = ("cut", "crossfade", "dip")


class Camera(BaseModel):
    """The owner's camera for one clip, on top of the planned one: shift and zoom, and the push-in on or off."""
    x: float = Field(default=0.0, ge=-0.5, le=0.5)  # share of the source's width; + moves the view right
    y: float = Field(default=0.0, ge=-0.5, le=0.5)  # share of the source's height; + moves the view down
    zoom: float = Field(default=1.0, ge=1.0, le=2.5)  # extra zoom on top of the planned crop
    push_in: bool | None = None  # None: the project's setting


EFFECTS = ("punch", "shake", "flash")
TEXT_ANIMATIONS = ("pop", "slide", "fade", "typewriter", "words")


class Effect(BaseModel):
    """A short picture effect (Agent Studio, A6). `at` is on the clip's clock."""
    at: float = Field(ge=0)
    kind: Literal["punch", "shake", "flash"]


class MovingText(BaseModel):
    """An animated text (Agent Studio, A6). `at` is on the clip's clock."""
    at: float = Field(ge=0)
    seconds: float = Field(gt=0, le=10)
    text: str = Field(min_length=1, max_length=60)
    animation: Literal["pop", "slide", "fade", "typewriter", "words"] = "pop"
    position: Literal["top", "centre", "bottom"] = "top"


class EditLayer(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    words: dict[str, str] = Field(default_factory=dict)  # "12.340" (the word's start) -> the owner's text
    cut_anyway: list[str] = Field(default_factory=list)  # the problems the owner chose to cut through
    ai: dict[str, Any] | None = None  # the AI's version: start, end, segments, duration
    caption_style: dict[str, Any] | None = None  # this clip's own caption style, instead of the project's
    music_gap_db: int | None = Field(default=None, ge=6, le=30)  # how far the music sits under speech, this clip only
    camera: Camera | None = None  # the owner's camera (full screen and reaction layouts)
    transition: str = "cut"  # what the picture does where two kept ranges meet: cut, crossfade or dip to black
    # Agent Studio (A2): one transition per join (the join before range i+1), and a camera per range (None: the
    # clip's camera). Both are None for clips made outside Agent Studio.
    joins: list[str] | None = None
    range_cameras: list[Camera | None] | None = None
    # Agent Studio (A6): where each range's camera has got to by its end (None: it stays still), effects and texts
    range_moves: list[Camera | None] | None = None
    effects: list[Effect] | None = None
    texts: list[MovingText] | None = None
    # Agent Studio (A7): the picture's colour for the whole clip, and per range (None: the clip's)
    colour: Colour | None = None
    range_colours: list[Colour | None] | None = None

    @field_validator("joins")
    @classmethod
    def _known_joins(cls, v: list[str] | None) -> list[str] | None:
        if v is not None and any(j not in TRANSITIONS for j in v):
            raise ValueError(f"Each transition must be one of: {', '.join(TRANSITIONS)}")
        return v

    @field_validator("transition")
    @classmethod
    def _known_transition(cls, v: str) -> str:
        if v not in TRANSITIONS:
            raise ValueError(f"The transition must be one of: {', '.join(TRANSITIONS)}")
        return v

    @field_validator("caption_style")
    @classmethod
    def _a_real_style(cls, v: dict[str, Any] | None) -> dict[str, Any] | None:
        from .captions import CaptionStyle

        return None if v is None else CaptionStyle(**v).model_dump()

    @field_validator("words")
    @classmethod
    def _one_word_each(cls, v: dict[str, str]) -> dict[str, str]:
        out = {}
        for k, text in v.items():
            float(k)
            text = str(text).strip()
            if not text or any(ch.isspace() for ch in text) or len(text) > 40:
                raise ValueError("Each caption word stays one word (no spaces, at most 40 letters), so it keeps its timing")
            out[f"{float(k):.3f}"] = text
        return out


def style_for(edits: dict | None, project_style):
    """The caption style a clip is rendered with: its own if the owner set one, else the project's."""
    from .captions import CaptionStyle

    layer, _bad = parse(edits)
    return CaptionStyle(**layer.caption_style) if layer and layer.caption_style else project_style


def apply_camera(plan, edits: dict | None, segments: list | None = None):
    """The framing plan with the owner's camera on top, or the plan as it is.

    With `segments`, a camera set on one range (Agent Studio) applies to that range only."""
    import dataclasses

    layer, _bad = parse(edits)
    cam = layer.camera if layer else None
    changes: dict[str, Any] = {}
    if cam is not None:
        if cam.push_in is not None:
            changes["zoom"] = cam.push_in
        if plan.layout in CROP_LAYOUTS:
            changes["manual_offset"], changes["manual_zoom"] = [cam.x, cam.y], cam.zoom
    if segments is not None:  # a piece's own camera, move and effects work in every layout (FramePlan.regions)
        if spans := camera_spans(edits, segments, plan):
            changes["manual_spans"] = spans
        if layer is not None and layer.effects:
            changes["effects"] = [[e.at, e.kind] for e in layer.effects]
        if colours := colour_spans(edits, segments):
            changes["colours"] = colours
    return dataclasses.replace(plan, **changes) if changes else plan


def transition_for(edits: dict | None, ranges: int | None = None) -> str | list[str]:
    """The clip's transition, or (Agent Studio) one per join when `ranges` is given and the layer has them."""
    layer, _bad = parse(edits)
    if layer is None:
        return "cut"
    if layer.joins is not None and ranges is not None and len(layer.joins) == max(ranges - 1, 0):
        return list(layer.joins)
    return layer.transition


def camera_spans(edits: dict | None, segments: list, plan=None) -> list[list[float]]:
    """(Agent Studio) [t0, t1, x, y, zoom] on the clip's clock for each range with its own camera, and three more
    figures (x, y, zoom at its end) when that camera moves."""
    layer, _bad = parse(edits)
    if layer is None:
        return []
    none = [None] * len(segments)
    cameras, moves = layer.range_cameras or none, layer.range_moves or none
    if len(cameras) != len(segments) or len(moves) != len(segments):
        return []
    still = layer.camera if layer.camera is not None and (plan is None or plan.layout in CROP_LAYOUTS) else Camera()
    spans, t = [], 0.0
    for (a, b), cam, move in zip(segments, cameras, moves):
        if cam is not None or move is not None:
            c = cam or still
            spans.append([round(t, 3), round(t + b - a, 3), c.x, c.y, c.zoom]
                         + ([move.x, move.y, move.zoom] if move is not None else []))
        t += b - a
    return spans


def colour_spans(edits: dict | None, segments: list) -> list[list[float]]:
    """(Agent Studio) [t0, t1, brightness, contrast, saturation, warmth] on the clip's clock where the colour changes."""
    layer, _bad = parse(edits)
    if layer is None:
        return []
    own = layer.range_colours or []
    own = own if len(own) == len(segments) else [None] * len(segments)
    spans, t = [], 0.0
    for (a, b), c in zip(segments, own):
        c = c or layer.colour
        if c is not None and c != NATURAL:
            spans.append([round(t, 3), round(t + b - a, 3), c.brightness, c.contrast, c.saturation, c.warmth])
        t += b - a
    return spans


def gap_for(edits: dict | None, project_gap: int) -> int:
    layer, _bad = parse(edits)
    return layer.music_gap_db if layer and layer.music_gap_db is not None else project_gap


def parse(data: dict | None) -> tuple[EditLayer | None, str | None]:
    """The stored layer, or None with the reason when it cannot be read (the AI version is used then)."""
    if not data:
        return None, None
    try:
        layer = EditLayer(**data)
    except (ValidationError, TypeError, ValueError) as e:
        return None, f"The saved edits could not be read ({str(e).splitlines()[0]}); the AI version is used."
    if layer.end <= layer.start:
        return None, "The saved edits end before they start; the AI version is used."
    return layer, None


def segments_for(ai_segments: list, start: float, end: float) -> list[list[float]]:
    """The AI's kept ranges trimmed to the new bounds, the first and last stretched out to them.

    Dead air the AI removed inside the clip stays removed; moving a boundary outward adds what is there."""
    segs = [[float(a), float(b)] for a, b in ai_segments if b > start and a < end]
    segs = [[max(a, start), min(b, end)] for a, b in segs]
    if not segs:
        return [[round(start, 3), round(end, 3)]]
    segs[0][0] = min(segs[0][0], start)
    segs[-1][1] = max(segs[-1][1], end)
    return [[round(a, 3), round(b, 3)] for a, b in segs if b - a > 0.01]


def length(segments: list) -> float:
    return round(sum(b - a for a, b in segments), 3)


def check_bounds(words: list[dict], start: float, end: float, total: float | None) -> tuple[list[str], list[str]]:
    """(problems the owner may cut through, problems that always stop the save), by the Smart Duration rules:
    no cut inside a word, no end in the middle of a sentence, and a length YouTube accepts."""
    hard: list[str] = []
    soft: list[str] = []
    if end <= start:
        hard.append("The end must come after the start.")
        return soft, hard
    if total and end > total + 0.05:
        hard.append(f"The video is only {total:.1f} s long.")
    if end - start < MIN_SECONDS:
        hard.append(f"A Short must be at least {MIN_SECONDS:.0f} s.")
    if end - start > MAX_SECONDS:
        hard.append(f"A Short can be at most {MAX_SECONDS:.0f} s.")
    for w in words:
        s, e = float(w["s"]), float(w["e"])
        if s + EDGE < start < e - EDGE:
            soft.append(f"The start cuts into the word “{w['w']}” ({s:.2f}–{e:.2f} s).")
        if s + EDGE < end < e - EDGE:
            soft.append(f"The end cuts into the word “{w['w']}” ({s:.2f}–{e:.2f} s).")
    inside = [w for w in words if float(w["e"]) <= end + EDGE and float(w["s"]) >= start - EDGE]
    after = [w for w in words if float(w["s"]) >= end - EDGE]
    if inside and after:
        last, nxt = inside[-1], after[0]
        if not str(last["w"]).rstrip("\"'”’)").endswith(SENTENCE_END) and float(nxt["s"]) - float(last["e"]) < FOLLOW_ON:
            soft.append(f"The end stops mid-sentence: “{last['w']}” is followed straight away by “{nxt['w']}”.")
    before = [w for w in words if float(w["e"]) <= start + EDGE]
    if inside and before:
        prev = before[-1]
        if not str(prev["w"]).rstrip("\"'”’)").endswith(SENTENCE_END) and float(inside[0]["s"]) - float(prev["e"]) < FOLLOW_ON:
            soft.append(f"The start comes in mid-sentence, just after “{prev['w']}”.")
    return soft, hard


def apply_words(words: list[dict], fixes: dict[str, str] | None) -> tuple[list[dict], list[dict]]:
    """The transcript words with the owner's fixes, each keeping its own timing; and what was changed."""
    if not fixes:
        return words, []
    out, changed = [], []
    for w in words:
        key = f"{float(w['s']):.3f}"
        if key in fixes and fixes[key] != w["w"]:
            changed.append({"t": float(w["s"]), "heard": w["w"], "shown": fixes[key]})
            w = {**w, "w": fixes[key], "edited": True, "p": 1.0}  # the owner has checked it
        out.append(w)
    return out, changed
