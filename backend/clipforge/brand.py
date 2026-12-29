"""Creator brand kit (11.6): saved profiles reused across projects. No AI.

A profile is chosen per project (`ProjectOptions.brand_profile_id`). Choosing one fills the project's
caption look and layout (still editable there); the profile itself gives the AI a tone for titles, gives
thumbnails their font and colour, and puts the creator's logo on every frame as a watermark. The
watermark goes in a corner that is clear of faces, captions, the PART label, the credit and the opening
title for the whole clip; if no corner is clear it is left off and the reason is kept. With no profile
nothing changes.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, field_validator

from .captions import FONTS, PLATFORM_UI_ZONE, PRESETS
from .title_overlay import LOGO_TYPES, Obstacle, _clear, load_logo

HEX = r"^#[0-9A-Fa-f]{6}$"
MAX_LOGO = 5 * 1024 * 1024
FRAME_W, FRAME_H = 1080, 1920
MARGIN = 40
MAX_WIDTH = 320  # a wide logo is scaled down to this
# YouTube's buttons run down the right-hand side from about 40% down, so no bottom-right corner
CORNERS = ("top_right", "top_left", "bottom_left")


class Watermark(BaseModel):
    enabled: bool = True
    corner: Literal["top_right", "top_left", "bottom_left"] = "top_right"
    opacity: int = Field(default=80, ge=10, le=100)
    size: int = Field(default=120, ge=60, le=260)  # logo height in px on the 1080x1920 frame


class Profile(BaseModel):
    """What a brand profile holds. Every field is optional except the name."""

    name: str = Field(min_length=1, max_length=60)
    creator_name: str = Field(default="", max_length=80)
    caption_preset: str | None = None
    caption_font: str | None = None
    caption_color: str | None = Field(default=None, pattern=HEX)
    highlight_color: str | None = Field(default=None, pattern=HEX)
    layout: Literal["auto", "stacked", "full", "facecam_inset", "reaction", "split"] | None = None
    title_tone: str = Field(default="", max_length=200)  # e.g. "dry humour, no hype"
    thumbnail_font: str | None = None
    thumbnail_color: str | None = Field(default=None, pattern=HEX)
    watermark: Watermark = Field(default_factory=Watermark)

    @field_validator("name", "creator_name", "title_tone")
    @classmethod
    def _one_line(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("caption_font", "thumbnail_font")
    @classmethod
    def _known_font(cls, value: str | None) -> str | None:
        if value is not None and value not in FONTS:
            raise ValueError(f"Unknown font: {value}. Available: {', '.join(FONTS)}")
        return value

    @field_validator("caption_preset")
    @classmethod
    def _known_preset(cls, value: str | None) -> str | None:
        if value is not None and value not in PRESETS:
            raise ValueError(f"Unknown caption style: {value}. Available: {', '.join(PRESETS)}")
        return value


def brand_dir(settings, profile_id: int) -> Path:
    return settings.data_dir / "brand" / str(profile_id)


def logo_path(settings, row) -> Path | None:
    if row is None or not row.logo:
        return None
    path = brand_dir(settings, row.id) / Path(row.logo).name
    return path if path.is_file() else None


def check_logo(data: bytes, suffix: str) -> str | None:
    """Why this file cannot be a logo, or None."""
    if suffix not in LOGO_TYPES:
        return "Use a PNG, JPG or WebP image."
    if len(data) > MAX_LOGO:
        return "The logo is over 5 MB."
    import cv2
    import numpy as np

    img = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    if img is None or img.ndim < 2 or min(img.shape[:2]) < 16:
        return "That file is not an image that can be read."
    return None


def save_logo(settings, profile_id: int, data: bytes, suffix: str) -> str:
    folder = brand_dir(settings, profile_id)
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("logo.*"):
        old.unlink(missing_ok=True)
    name = f"logo{suffix}"
    (folder / name).write_bytes(data)
    return name


def remove_files(settings, profile_id: int) -> None:
    shutil.rmtree(brand_dir(settings, profile_id), ignore_errors=True)


def project_fields(profile: Profile) -> dict[str, Any]:
    """The project options a profile fills when it is chosen (each still editable in the project)."""
    caption = {k: v for k, v in (("preset", profile.caption_preset), ("font", profile.caption_font),
                                 ("text_color", profile.caption_color),
                                 ("highlight_color", profile.highlight_color)) if v is not None}
    out: dict[str, Any] = {}
    if caption:
        out["caption_style"] = caption
    if profile.layout:
        out["layout"] = profile.layout
    return out


def profile_for(s, options) -> tuple[Any, Profile] | tuple[None, None]:
    """The project's brand profile row and its validated contents, or (None, None)."""
    from .models import BrandProfile

    pid = getattr(options, "brand_profile_id", None)
    if not pid:
        return None, None
    row = s.get(BrandProfile, int(pid))
    if row is None:
        return None, None
    try:
        return row, Profile(**{**(row.data or {}), "name": row.name})
    except ValueError:
        return None, None


# ---- the watermark ------------------------------------------------------------------------------


def _corner_box(corner: str, w: float, h: float):
    from .framing import Box

    x = MARGIN if corner.endswith("left") else FRAME_W - MARGIN - w
    y = MARGIN if corner.startswith("top") else PLATFORM_UI_ZONE * FRAME_H - MARGIN - h
    return Box(x, y, w, h)


def place_watermark(mark: Watermark, aspect: float, obstacles: list[Obstacle],
                    faces: list[list[Any]]) -> dict[str, Any]:
    """The corner for the logo: the chosen one if it is clear for the whole clip, else the next clear one.
    Clear means no face in any sampled frame and nothing else drawn there. None clear: not shown."""
    from .framing import covered_share

    h = float(mark.size)
    w = min(MAX_WIDTH, h * aspect)
    h = w / aspect if aspect else h
    tried = []
    for corner in (mark.corner, *[c for c in CORNERS if c != mark.corner]):
        box = _corner_box(corner, w, h)
        hit = _clear(box, obstacles)
        face = covered_share(box, faces, 0.0) if faces else 0.0
        if not hit and face == 0:
            note = None if corner == mark.corner else (
                f"Moved to the {corner.replace('_', ' ')} corner: the {mark.corner.replace('_', ' ')} one "
                f"was not clear ({tried[0]}).")
            return {"shown": True, "corner": corner, "requested": mark.corner, "note": note,
                    "box": [round(box.x), round(box.y), round(box.w), round(box.h)], "opacity": mark.opacity}
        tried.append(", ".join(hit) if hit else "a face")
    return {"shown": False, "requested": mark.corner,
            "note": "Left off: no corner was clear of faces and text for the whole clip "
                    f"({'; '.join(f'{c.replace(chr(95), chr(32))}: {why}' for c, why in zip((mark.corner, *[c for c in CORNERS if c != mark.corner]), tried))})."}


def watermark_for(settings, row, profile: Profile | None, obstacles: list[Obstacle],
                  faces: list[list[Any]]) -> tuple[dict[str, Any] | None, Any]:
    """(placement summary, logo image) for a clip, or (None, None) with no profile, logo or watermark."""
    if profile is None or not profile.watermark.enabled:
        return None, None
    logo = load_logo(logo_path(settings, row))
    if logo is None:
        return None, None
    aspect = logo.shape[1] / max(1, logo.shape[0])
    return place_watermark(profile.watermark, aspect, obstacles, faces), logo


def with_watermark(draw: Callable[[Any, float], Any], placed: dict[str, Any] | None, logo, out_w: int):
    """The frame drawer with the logo blended into its corner on every frame."""
    if not placed or not placed.get("shown") or logo is None:
        return draw
    import cv2
    import numpy as np

    k = out_w / FRAME_W
    x, y, w, h = placed["box"]
    x0, y0, pw, ph = round(x * k), round(y * k), max(2, round(w * k)), max(2, round(h * k))
    img = cv2.resize(logo, (pw, ph), interpolation=cv2.INTER_AREA if pw < logo.shape[1] else cv2.INTER_CUBIC)
    alpha = (img[:, :, 3:4].astype(np.float32) / 255.0) * (placed["opacity"] / 100.0)
    colour = img[:, :, :3].astype(np.float32)

    def drawn(frame, t: float):
        out = draw(frame, t)
        H, W = out.shape[:2]
        ax1, ay1 = min(x0 + pw, W), min(y0 + ph, H)
        if ax1 <= x0 or ay1 <= y0:
            return out
        a = alpha[:ay1 - y0, :ax1 - x0]
        region = out[y0:ay1, x0:ax1].astype(np.float32)
        out[y0:ay1, x0:ax1] = (region * (1 - a) + colour[:ay1 - y0, :ax1 - x0] * a).astype(np.uint8)
        return out

    return drawn
