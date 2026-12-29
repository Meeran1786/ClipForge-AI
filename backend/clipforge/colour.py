"""Colour of the picture (Agent Studio, A7): brightness, contrast, saturation and warmth. No AI.

All four become one 3x4 matrix, so a frame costs one pass and the draft preview can show the same colours in the
browser. Only the picture changes: captions, texts, titles and logos are drawn afterwards.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

LUMA = (0.2126, 0.7152, 0.0722)  # Rec. 709: how much red, green and blue make up brightness
WARM = 0.15  # how far full warmth moves red up and blue down


class Colour(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brightness: float = Field(default=0.0, ge=-0.2, le=0.2)
    contrast: float = Field(default=1.0, ge=0.6, le=1.5)
    saturation: float = Field(default=1.0, ge=0.0, le=2.0)  # 0: black and white
    warmth: float = Field(default=0.0, ge=-1.0, le=1.0)  # + warmer, - cooler


NATURAL = Colour()
LOOKS: dict[str, tuple[str, Colour]] = {
    "natural": ("Natural", NATURAL),
    "warm": ("Warm", Colour(warmth=0.5, saturation=1.08, contrast=1.04)),
    "cool": ("Cool", Colour(warmth=-0.5, saturation=0.95, contrast=1.05)),
    "vivid": ("Vivid", Colour(saturation=1.35, contrast=1.12)),
    "faded": ("Faded", Colour(contrast=0.85, saturation=0.8, brightness=0.04)),
    "moody": ("Moody", Colour(brightness=-0.05, contrast=1.18, saturation=0.75, warmth=-0.25)),
    "mono": ("Black and white", Colour(saturation=0.0, contrast=1.1)),
}


def looks() -> list[dict[str, Any]]:
    return [{"id": k, "label": label, "colour": c.model_dump()} for k, (label, c) in LOOKS.items()]


def name(c: Colour | None) -> str | None:
    """What to call a colour: its look, "Custom", or None when the picture stays as filmed."""
    if c is None or c == NATURAL:
        return None
    return next((label for label, look in LOOKS.values() if look == c), "Custom")


def matrix(c: Colour) -> np.ndarray:
    """3x4, for red, green, blue from 0 to 1: warmth, then saturation, then contrast around mid grey and brightness."""
    warm = np.diag([1 + WARM * c.warmth, 1.0, 1 - WARM * c.warmth])
    sat = c.saturation * np.eye(3) + (1 - c.saturation) * np.tile(np.array(LUMA), (3, 1))
    offset = 0.5 * (1 - c.contrast) + c.brightness
    return np.hstack([c.contrast * sat @ warm, np.full((3, 1), offset)])


def for_browser(c: Colour | None) -> list[float] | None:
    """The same matrix as an SVG feColorMatrix wants it (4x5), or None when it changes nothing."""
    if c is None or c == NATURAL:
        return None
    rows = [[*r[:3], 0.0, r[3]] for r in matrix(c).tolist()] + [[0.0, 0.0, 0.0, 1.0, 0.0]]
    return [round(v, 5) for r in rows for v in r]


def apply(frame: np.ndarray, m: np.ndarray) -> np.ndarray:
    """A BGR frame through a matrix from `matrix`; what goes past black or white stops there."""
    import cv2

    bgr = np.hstack([m[::-1, 2::-1], m[::-1, 3:] * 255.0])
    return cv2.transform(frame, bgr)
