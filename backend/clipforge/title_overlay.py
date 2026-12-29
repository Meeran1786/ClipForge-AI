"""Opening title: the owner's own words over the first seconds of a Short. No AI.

The title, its subtitle, an optional background and accent bar are events in the clip's caption
file, so libass draws them in the same pass as the captions, for the preview and the final render
alike. An optional logo image is drawn by the frame compositor with the same timing curves.

Where it sits is worked out from what else is on screen during its seconds: the captions, the PART
label, the creator credit, Story-mode items, faces, and YouTube's own controls (the title zone
along the bottom and the button column down the right-hand side).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, field_validator

from .captions import (FONTS, FRAME_H, FRAME_W, LABEL_ZONE, PLATFORM_UI_ZONE, SAFE_WIDTH, Style, _ass_colour,
                       _ass_time, _escape, text_width)

DEFAULT_SECONDS = 3.0
MIN_SECONDS, MAX_SECONDS = 0.5, 10.0
TOP_WIDTH = 900  # YouTube's buttons start about 40% down, so a title above that may be wider than the captions
BUTTONS_FROM = 0.40
GAP = 24  # px kept clear between the title and anything else on screen
CAPTION_GAP = 64  # more from the captions, so the title does not read as one more caption line
SLIDE_PX = 60
MAX_LINES, SUB_MAX_LINES = 3, 2
SUB_MIN = 44  # px: smaller subtitles were hard to read over busy gameplay (Minecraft gate, 2026-12-06)
IN_SECONDS, OUT_SECONDS = 0.35, 0.30
MIN_SCALE = 0.6  # a title is shrunk to at most this share of its size to fit before it is moved
TOP_LIMIT = LABEL_ZONE * FRAME_H + GAP  # below the PART label and the creator credit's top corner
BOTTOM_LIMIT = PLATFORM_UI_ZONE * FRAME_H - GAP  # above YouTube's channel name and title
ZONES = ("top", "centre", "bottom")
HEX = r"^#[0-9A-Fa-f]{6}$"
LOGO_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


class TitleOverlay(BaseModel):
    """What the owner chose for one Short's opening title. An empty title means no title."""

    enabled: bool = True
    text: str = Field(default="", max_length=90)
    subtitle: str = Field(default="", max_length=90)
    seconds: float = Field(default=DEFAULT_SECONDS, ge=MIN_SECONDS, le=MAX_SECONDS)
    font: str = "Montserrat Black"
    size: int = Field(default=96, ge=48, le=150)
    text_color: str = Field(default="#FFFFFF", pattern=HEX)
    subtitle_color: str = Field(default="#FFE11A", pattern=HEX)
    outline: int = Field(default=7, ge=0, le=14)
    outline_color: str = Field(default="#000000", pattern=HEX)
    shadow: int = Field(default=3, ge=0, le=10)
    background: Literal["none", "box", "band"] = "none"
    background_color: str = Field(default="#000000", pattern=HEX)
    background_opacity: int = Field(default=65, ge=0, le=100)
    position: Literal["top", "centre", "bottom"] = "top"
    animation_in: Literal["pop", "fade", "slide", "none"] = "pop"
    animation_out: Literal["fade", "slide", "none"] = "fade"
    uppercase: bool = True
    accent_bar: bool = False
    logo: str | None = Field(default=None, max_length=80)  # a file in the project's title folder

    @field_validator("font")
    @classmethod
    def _known_font(cls, value: str) -> str:
        if value not in FONTS:
            raise ValueError(f"Unknown font: {value}. Available: {', '.join(FONTS)}")
        return value

    @field_validator("text", "subtitle")
    @classmethod
    def _one_line(cls, value: str) -> str:
        return " ".join(value.split())

    def active(self) -> bool:
        return self.enabled and bool(self.text.strip())


# Starting points for the owner's own look; every value stays editable.
PRESETS: dict[str, dict[str, Any]] = {
    "punch": {"label": "Gaming punch", "font": "Montserrat Black", "size": 100, "text_color": "#FFFFFF",
              "subtitle_color": "#FFE11A", "outline": 8, "outline_color": "#000000", "shadow": 3,
              "background": "none", "animation_in": "pop", "animation_out": "fade", "uppercase": True,
              "accent_bar": False},
    "boxed": {"label": "Boxed headline", "font": "Montserrat ExtraBold", "size": 84, "text_color": "#FFFFFF",
              "subtitle_color": "#FFE11A", "outline": 0, "shadow": 0, "background": "box",
              "background_color": "#000000", "background_opacity": 70, "animation_in": "slide",
              "animation_out": "slide", "uppercase": True, "accent_bar": False},
    "band": {"label": "Cinema band", "font": "Anton", "size": 116, "text_color": "#FFFFFF",
             "subtitle_color": "#FFE11A", "outline": 4, "outline_color": "#000000", "shadow": 0,
             "background": "band", "background_color": "#000000", "background_opacity": 55,
             "animation_in": "fade", "animation_out": "fade", "uppercase": True, "accent_bar": True},
    "clean": {"label": "Clean", "font": "Poppins SemiBold", "size": 76, "text_color": "#FFFFFF",
              "subtitle_color": "#D9D9D9", "outline": 0, "shadow": 5, "background": "none",
              "animation_in": "fade", "animation_out": "fade", "uppercase": False, "accent_bar": False},
    # The owner's reference reel (2026-12-07): one small yellow line in capitals on the backdrop.
    "reel": {"label": "Reel", "font": "Montserrat ExtraBold", "size": 60, "text_color": "#FFE11A",
             "subtitle_color": "#FFFFFF", "outline": 0, "outline_color": "#000000", "shadow": 3,
             "background": "none", "animation_in": "fade", "animation_out": "fade", "uppercase": True,
             "accent_bar": False},
}


def spec_of(stored: dict | None) -> TitleOverlay:
    """The stored title of a clip, or an empty (inactive) one. A record that no longer validates is ignored."""
    if not stored:
        return TitleOverlay()
    try:
        return TitleOverlay(**{k: v for k, v in stored.items() if k in TitleOverlay.model_fields})
    except ValueError:
        return TitleOverlay()


# ---- measuring --------------------------------------------------------------------------------


def _style(spec: TitleOverlay, size: int, outline: int) -> Style:
    return Style(font=spec.font, size=size, text_color=spec.text_color, highlight_color=spec.text_color,
                 emphasis_color=None, outline=outline, shadow=spec.shadow, position=0, uppercase=spec.uppercase,
                 words_per_line=1, animation="none", speed=1.0)


def _wrap(text: str, style: Style, width: float) -> list[str]:
    out: list[str] = []
    for word in text.split():
        candidate = f"{out[-1]} {word}" if out else word
        if out and text_width(candidate, style) <= width:
            out[-1] = candidate
        else:
            out.append(word)
    return out


@dataclass
class Block:
    """The title's parts measured at one size, stacked top to bottom (heights in 1080x1920 pixels)."""

    size: int
    sub_size: int
    lines: list[str]
    sub_lines: list[str]
    width: float
    pad: float
    logo: tuple[float, float] | None  # (w, h)
    bar: tuple[float, float] | None
    height: float
    band: bool = False  # a full-width strip behind the title

    def parts(self, top: float) -> dict[str, float]:
        """Vertical centres of each part when the block's top is at `top`."""
        y = top + self.pad
        out: dict[str, float] = {}
        if self.logo:
            out["logo"] = y + self.logo[1] / 2
            y += self.logo[1] + 16
        h = len(self.lines) * self.size
        out["title"] = y + h / 2
        y += h
        if self.bar:
            y += 14
            out["bar"] = y + self.bar[1] / 2
            y += self.bar[1]
        if self.sub_lines:
            y += 12
            h = len(self.sub_lines) * self.sub_size
            out["sub"] = y + h / 2
        return out


def _shown(text: str, spec: TitleOverlay) -> str:
    return text.upper() if spec.uppercase else text


def measure(spec: TitleOverlay, size: int, width: float, logo_aspect: float | None) -> Block | None:
    """The block at this size, or None when the title needs more lines than allowed or a word is too wide."""
    boxed = spec.background == "box"
    outline = 0 if boxed else spec.outline
    style = _style(spec, size, outline)
    lines = _wrap(_shown(spec.text, spec), style, width)
    if not lines or len(lines) > MAX_LINES or max(text_width(l, style) for l in lines) > width:
        return None
    sub_size = max(SUB_MIN, round(size * 0.5))
    sub_style = _style(spec, sub_size, 0 if boxed else max(2, round(outline * 0.6)))
    sub_lines = _wrap(_shown(spec.subtitle, spec), sub_style, width) if spec.subtitle else []
    if len(sub_lines) > SUB_MAX_LINES or (sub_lines and max(text_width(l, sub_style) for l in sub_lines) > width):
        return None
    widths = [text_width(l, style) for l in lines] + [text_width(l, sub_style) for l in sub_lines]
    pad = 26.0 if spec.background in ("box", "band") else 0.0
    logo = None
    if logo_aspect:
        lh = min(170.0, max(72.0, size * 1.2))
        lw = min(lh * logo_aspect, width * 0.6)
        logo = (lw, lw / logo_aspect)
    bar = (min(max(widths) * 0.5, 320.0), 10.0) if spec.accent_bar else None
    height = pad * 2 + len(lines) * size
    if logo:
        height += logo[1] + 16
    if bar:
        height += 14 + bar[1]
    if sub_lines:
        height += 12 + len(sub_lines) * sub_size
    return Block(size, sub_size, lines, sub_lines, max(widths + [logo[0] if logo else 0.0]), pad, logo, bar, height,
                 spec.background == "band")


# ---- placing ----------------------------------------------------------------------------------


@dataclass
class Obstacle:
    box: Any  # framing.Box
    what: str


@dataclass
class Layout:
    spec: TitleOverlay
    seconds: float
    zone: str
    block: Block
    top: float
    box: Any  # framing.Box, the whole block
    note: str | None = None
    face_share: float = 0.0
    overlaps: list[str] = field(default_factory=list)

    @property
    def t_in(self) -> float:
        return 0.0 if self.spec.animation_in == "none" else min(IN_SECONDS, self.seconds * 0.25)

    @property
    def t_out(self) -> float:
        return 0.0 if self.spec.animation_out == "none" else min(OUT_SECONDS, self.seconds * 0.25)

    def summary(self) -> dict[str, Any]:
        b = self.box
        return {"shown": True, "text": self.spec.text, "subtitle": self.spec.subtitle or None,
                "seconds": round(self.seconds, 2), "requested": self.spec.position, "position": self.zone,
                "size": self.block.size, "lines": len(self.block.lines), "moved": self.note,
                "face_share": round(self.face_share, 3), "overlaps": self.overlaps,
                "box": [round(b.x), round(b.y), round(b.w), round(b.h)], "logo": bool(self.block.logo),
                "animation_in": self.spec.animation_in, "animation_out": self.spec.animation_out}


def _zone_target(zone: str, h: float) -> tuple[float, float, float]:
    """(lowest top, highest top, preferred top) of a block of height h in a zone."""
    if zone == "top":
        return TOP_LIMIT, FRAME_H * 0.33, TOP_LIMIT
    if zone == "centre":
        centre = FRAME_H * 0.40
        return FRAME_H * 0.24 - h / 2, FRAME_H * 0.52 - h / 2, centre - h / 2
    return FRAME_H * 0.62 - h, BOTTOM_LIMIT - h, BOTTOM_LIMIT - h


def _block_box(block: Block, top: float):
    from .framing import Box

    w = FRAME_W if block.band else block.width + 2 * block.pad
    return Box(FRAME_W / 2 - w / 2, top, w, block.height)


def _clear(box, obstacles: list[Obstacle]) -> list[str]:
    from .framing import Box

    hit = []
    for o in obstacles:
        gap = CAPTION_GAP if o.what == "captions" else GAP
        grown = Box(o.box.x - gap, o.box.y - gap, o.box.w + 2 * gap, o.box.h + 2 * gap)
        if box.overlap(grown) > 0:
            hit.append(o.what)
    return hit


def place(spec: TitleOverlay, length: float, obstacles: list[Obstacle], faces: list[list[Any]] | None = None,
          logo_aspect: float | None = None) -> Layout | None:
    """Where the title goes and at what size, or None when there is no title to show.

    The requested zone is tried first, at the chosen size and then smaller (to 60%); a spot that
    covers a face is used only if no zone has a face-free one. Nothing is ever drawn over YouTube's
    controls: the search stops above its title zone and below the PART label area.
    """
    from .framing import FACE_OVERLAP, covered_share

    if not spec.active() or length <= 0:
        return None
    seconds = round(min(spec.seconds, length), 2)
    faces = faces or []
    allowed = 0.0 if spec.background != "none" else FACE_OVERLAP
    found: list[tuple[str, Block, float, Any, float]] = []
    order = [spec.position, *[z for z in ZONES if z != spec.position]]
    # Each zone gets the largest size that fits clear of the other text (shrinking is only for long
    # titles); within it the spot nearest the zone's anchor, preferring one that covers no face.
    for zone in order:
        best = None
        size = spec.size
        while best is None and size >= round(spec.size * MIN_SCALE):
            for width in ((TOP_WIDTH, SAFE_WIDTH) if zone == "top" else (SAFE_WIDTH,)):
                block = measure(spec, size, width, logo_aspect)
                if block is None:
                    continue
                lo, hi, want = _zone_target(zone, block.height)
                lo, hi = max(lo, TOP_LIMIT), min(hi, BOTTOM_LIMIT - block.height)
                if hi < lo:
                    continue
                spots = sorted({min(max(want, lo), hi), *[lo + k * 8.0 for k in range(int((hi - lo) / 8) + 1)]},
                               key=lambda y: abs(y - want))
                for top in spots:
                    box = _block_box(block, top)
                    if width == TOP_WIDTH and box.y1 > FRAME_H * BUTTONS_FROM:
                        continue  # wider than the captions only above YouTube's buttons
                    if _clear(box, obstacles):
                        continue
                    here = (zone, block, top, box, covered_share(box, faces, allowed=allowed))
                    if best is None or (here[4] < best[4]):
                        best = here
                    if best[4] == 0:
                        break
                if best is not None:
                    break
            size -= max(2, round(spec.size * 0.06))
        if best:
            found.append(best)
    if not found:
        # nothing fits clear of everything: the smallest size in the requested zone, and say what it overlaps
        size = round(spec.size * MIN_SCALE)
        block = measure(spec, size, SAFE_WIDTH, logo_aspect) or measure(spec, size, TOP_WIDTH, logo_aspect)
        if block is None:
            block = Block(size, max(SUB_MIN, round(size * 0.5)), [_shown(spec.text, spec)], [], SAFE_WIDTH, 0.0,
                          None, None, size, spec.background == "band")
        lo, hi, want = _zone_target(spec.position, block.height)
        top = min(max(want, TOP_LIMIT), BOTTOM_LIMIT - block.height)
        box = _block_box(block, top)
        hit = _clear(box, obstacles)
        return Layout(spec, seconds, spec.position, block, top, box,
                      f"The title is too large to fit clear of the {', '.join(hit)}; it overlaps them.",
                      covered_share(box, faces, allowed=allowed), hit)
    zone, block, top, box, share = min(found, key=lambda f: (f[4] > 0, f[4], order.index(f[0])))
    notes = []
    if zone != spec.position:
        if share > 0:
            notes.append(f"No spot is clear of faces for its seconds; moved from {spec.position} to {zone}, where it "
                         f"covers one least ({share:.0%} of the time).")
        elif found[0][0] == spec.position and found[0][4] > 0:
            notes.append(f"Moved from {spec.position} to {zone} so it does not cover a face.")
        else:
            notes.append(f"Moved from {spec.position} to {zone}: there was no room clear of the captions and labels.")
    elif share > 0:
        notes.append(f"Covers a face {share:.0%} of the time; no spot was clear.")
    if block.size < spec.size:
        notes.append(f"Shrunk from size {spec.size} to {block.size} to fit.")
    return Layout(spec, seconds, zone, block, top, box, " ".join(notes) or None, share)


def obstacles(placement: dict[str, Any], caption_size: int, caption_outline: int, caption_lines: list[dict],
              story: dict[str, Any], seconds: float) -> list[Obstacle]:
    """Everything else on screen during the title's seconds, as boxes on the 1080x1920 frame."""
    from .captions import label_size, tag_size
    from .framing import Box, caption_band
    from . import story as story_mod

    out: list[Obstacle] = []
    if any(float(l["start"]) < seconds for l in caption_lines):
        out.append(Obstacle(caption_band(placement["caption_position"], caption_size, caption_outline), "captions"))
    label = placement.get("label")
    if label and label.get("text"):
        w, h = label_size(label["text"])
        out.append(Obstacle(Box(label["x"] - w / 2, label["y"] - h / 2, w, h), "PART label"))
    tag = placement.get("tag")
    if tag and tag.get("text"):
        w, h = tag_size(tag["text"])
        out.append(Obstacle(Box(tag["x"] - w / 2, tag["y"] - h / 2, w, h), "creator credit"))
    for line in story_mod.recorded(story):
        if float(line["at"]) < seconds:
            y = FRAME_H * story_mod.NARRATOR_Y
            out.append(Obstacle(Box(170, y - 70, 740, 140), "narration box"))
    for card in story.get("cards") or []:
        if float(card["at"]) < seconds:
            y = FRAME_H * story_mod.CARD_Y
            out.append(Obstacle(Box(100, y - 50, 880, 100), "story card"))
    for st in story.get("stickers") or []:
        if float(st["at"]) < seconds:
            cap = placement.get("caption_position")  # stickers move clear of the captions
            y = FRAME_H * story_mod.sticker_y(float(cap) / 100 if cap is not None else None)
            out.append(Obstacle(Box(190, y - 75, 700, 150), "sticker"))
    return out


# ---- timing curves (shared by the caption events and the logo) ------------------------------


def phase(layout: Layout, t: float) -> tuple[float, float, float]:
    """(opacity 0..1, vertical offset px, scale) of the title at clip time t, as libass draws it."""
    T, tin, tout = layout.seconds, layout.t_in, layout.t_out
    spec = layout.spec
    if t < 0 or t >= T:
        return 0.0, 0.0, 1.0
    if tin and t < tin:
        f = t / tin
        if spec.animation_in == "slide":
            return f, SLIDE_PX * (1 - f), 1.0
        if spec.animation_in == "pop":
            a = tin * 0.6
            scale = 0.7 + 0.36 * (t / a) if t < a else 1.06 - 0.06 * ((t - a) / (tin - a))
            return min(1.0, t / min(0.12, tin)), 0.0, scale
        return f, 0.0, 1.0
    if tout and t >= T - tout:
        f = (t - (T - tout)) / tout
        if spec.animation_out == "slide":
            return 1 - f, -SLIDE_PX * f, 1.0
        return 1 - f, 0.0, 1.0
    return 1.0, 0.0, 1.0


def _ms(seconds: float) -> int:
    return int(round(seconds * 100)) * 10  # ASS times are in hundredths


def _tags(layout: Layout, stage: str, x: float, y: float, *, scales: bool = True) -> str:
    spec = layout.spec
    tin, tout = _ms(layout.t_in), _ms(layout.t_out)
    x, y = round(x), round(y)
    if stage == "in":
        if spec.animation_in == "slide":
            return f"\\move({x},{y + SLIDE_PX},{x},{y},0,{tin})\\fad({tin},0)"
        if spec.animation_in == "pop":
            fade = min(120, tin)
            if not scales:
                return f"\\pos({x},{y})\\fad({fade},0)"
            a = round(tin * 0.6)
            return (f"\\pos({x},{y})\\fad({fade},0)\\fscx70\\fscy70\\t(0,{a},\\fscx106\\fscy106)"
                    f"\\t({a},{tin},\\fscx100\\fscy100)")
        return f"\\pos({x},{y})\\fad({tin},0)"
    if stage == "out":
        if spec.animation_out == "slide":
            return f"\\move({x},{y},{x},{y - SLIDE_PX},0,{tout})\\fad(0,{tout})"
        return f"\\pos({x},{y})\\fad(0,{tout})"
    return f"\\pos({x},{y})"


def _stages(layout: Layout) -> list[tuple[str, float, float]]:
    T = layout.seconds
    tin, tout = _ms(layout.t_in) / 1000, _ms(layout.t_out) / 1000
    out = []
    if tin:
        out.append(("in", 0.0, tin))
    if T - tout > tin:
        out.append(("hold", tin, T - tout))
    if tout:
        out.append(("out", T - tout, T))
    return out


def add_to_ass(ass: str, layout: Layout | None) -> str:
    """The title's styles and events added to a clip's caption file (layers above captions and story)."""
    if layout is None:
        return ass
    spec, block = layout.spec, layout.block
    boxed = spec.background == "box"
    shadow_back = _ass_colour("#000000", 0x60)
    bg = _ass_colour(spec.background_color, round(255 * (1 - spec.background_opacity / 100)))
    if boxed:
        border, outline, title_out, shadow = 3, 18, bg, 0
    else:
        border, outline, title_out, shadow = 1, spec.outline, _ass_colour(spec.outline_color), spec.shadow
    sub_outline = 12 if boxed else max(2, round(spec.outline * 0.6)) if spec.outline else 0
    styles = (
        f"Style: Title,{spec.font},{block.size},{_ass_colour(spec.text_color)},{_ass_colour(spec.text_color)},"
        f"{title_out},{shadow_back},0,0,0,0,100,100,1,0,{border},{outline},{shadow},5,0,0,0,1\n"
        f"Style: TitleSub,{spec.font},{block.sub_size},{_ass_colour(spec.subtitle_color)},"
        f"{_ass_colour(spec.subtitle_color)},{title_out},{shadow_back},0,0,0,0,100,100,1,0,{border},{sub_outline},"
        f"{min(shadow, 2)},5,0,0,0,1\n"
        "Style: TitleShape,Arial,20,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1\n"
    )
    if "\n\n[Events]" in ass:
        ass = ass.replace("\n\n[Events]", "\n" + styles.rstrip("\n") + "\n\n[Events]", 1)
    parts = block.parts(layout.top)
    cx = FRAME_W / 2
    events: list[str] = []
    for stage, a, b in _stages(layout):
        start, end = _ass_time(a), _ass_time(b)
        if spec.background == "band":
            y = layout.top + block.height / 2
            h = round(block.height)
            events.append(f"Dialogue: 5,{start},{end},TitleShape,,0,0,0,,{{\\an5{_tags(layout, stage, cx, y, scales=False)}"
                          f"\\p1\\1c{bg[:2]}{bg[4:]}&\\1a&H{bg[2:4]}&}}m 0 0 l {FRAME_W} 0 {FRAME_W} {h} 0 {h}{{\\p0}}")
        title = "\\N".join(_escape(l) for l in block.lines)
        events.append(f"Dialogue: 7,{start},{end},Title,,0,0,0,,{{{_tags(layout, stage, cx, parts['title'])}}}{title}")
        if block.bar:
            w, h = round(block.bar[0]), round(block.bar[1])
            colour = _ass_colour(spec.subtitle_color)
            events.append(f"Dialogue: 6,{start},{end},TitleShape,,0,0,0,,{{\\an5{_tags(layout, stage, cx, parts['bar'])}"
                          f"\\p1\\1c&H{colour[4:]}&}}m 0 0 l {w} 0 {w} {h} 0 {h}{{\\p0}}")
        if block.sub_lines:
            sub = "\\N".join(_escape(l) for l in block.sub_lines)
            events.append(f"Dialogue: 7,{start},{end},TitleSub,,0,0,0,,{{{_tags(layout, stage, cx, parts['sub'])}}}{sub}")
    return ass.rstrip("\n") + "\n" + "\n".join(events) + "\n"


# ---- the logo ---------------------------------------------------------------------------------


def logo_dir(settings, project_id: int) -> Path:
    return settings.project_dir(project_id) / "title"


def load_logo(path: Path | None):
    """The logo as a BGRA array, or None if there is none or it cannot be read."""
    if path is None or not path.is_file():
        return None
    import cv2
    import numpy as np

    img = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    if img is None:
        return None
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
    elif img.shape[2] == 3:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
    return img


def with_logo(draw: Callable[[Any, float], Any], layout: Layout | None, logo, out_w: int):
    """The frame drawer with the logo blended in over the title's seconds, moving as the title does."""
    if layout is None or logo is None or not layout.block.logo:
        return draw
    import cv2
    import numpy as np

    k = out_w / FRAME_W
    lw, lh = layout.block.logo
    cy = layout.block.parts(layout.top)["logo"]

    def drawn(frame, t: float):
        out = draw(frame, t)
        alpha, dy, scale = phase(layout, t)
        if alpha <= 0.004:
            return out
        w, h = max(2, round(lw * scale * k)), max(2, round(lh * scale * k))
        img = cv2.resize(logo, (w, h), interpolation=cv2.INTER_AREA if w < logo.shape[1] else cv2.INTER_CUBIC)
        x0, y0 = round(FRAME_W / 2 * k - w / 2), round((cy + dy) * k - h / 2)
        H, W = out.shape[:2]
        ax0, ay0, ax1, ay1 = max(x0, 0), max(y0, 0), min(x0 + w, W), min(y0 + h, H)
        if ax1 <= ax0 or ay1 <= ay0:
            return out
        piece = img[ay0 - y0:ay1 - y0, ax0 - x0:ax1 - x0]
        a = (piece[:, :, 3:4].astype(np.float32) / 255.0) * alpha
        region = out[ay0:ay1, ax0:ax1].astype(np.float32)
        out[ay0:ay1, ax0:ax1] = (region * (1 - a) + piece[:, :, :3].astype(np.float32) * a).astype(np.uint8)
        return out

    return drawn


def logo_aspect(logo) -> float | None:
    if logo is None:
        return None
    return logo.shape[1] / max(1, logo.shape[0])
