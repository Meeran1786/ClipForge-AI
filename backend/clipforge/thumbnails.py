"""Thumbnails for a finished Short (11.4). No AI and no generated imagery.

Every candidate is a real frame of the rendered Short. They are ranked by what can be measured:
sharpness, brightness, a face and how big it is, and whether a caption is on screen at that moment.
The owner picks one (the best-ranked is only a suggestion) and may add their own words and the
project's logo; FFmpeg draws the design at 1280x720 (YouTube's thumbnail size) and 1080x1920.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from .captions import FONTS, LABEL_ZONE, Style, text_width
from .media import MediaError, _filter_path, read_frames, run

CANDIDATES = 12
SIZES = {"landscape": (1280, 720), "vertical": (1080, 1920)}
MAX_BYTES = 2 * 1024 * 1024  # YouTube's limit for a custom thumbnail
WEIGHTS = {"sharpness": 0.30, "brightness": 0.20, "face": 0.35, "clear": 0.15}
SHARP_GOOD = 400.0  # variance of the Laplacian on a 540 px frame that counts as fully sharp
FACE_GOOD = 0.30  # a face this wide (share of the frame) or wider counts as fully big
DETECT_WIDTH = 540
HEX = r"^#[0-9A-Fa-f]{6}$"
NOT_MEASURED = "Eyes open is not measured: the face model gives eye positions, not whether they are open."


def sample_times(duration: float, n: int = CANDIDATES) -> list[float]:
    """Evenly spread times inside the Short, away from its first and last moments."""
    if not duration or duration <= 0.5:
        return []
    a, b = duration * 0.05, duration * 0.95
    n = max(1, min(n, int((b - a) * 2) or 1))
    step = (b - a) / n
    return [round(a + step * (i + 0.5), 2) for i in range(n)]


def caption_on(t: float, lines: list[dict] | None) -> bool:
    return any(float(ln.get("start", 0)) <= t < float(ln.get("end", 0)) for ln in lines or [])


def measure(frame, faces: list[tuple[float, float, float, float]], covered: str | None) -> dict[str, Any]:
    """Each part 0-10 with the reasons that took points off, and the overall 0-100. `covered` names the
    text on screen at that moment (a caption, the opening title), if any."""
    import cv2
    import numpy as np

    h, w = frame.shape[:2]
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    if w > DETECT_WIDTH:
        gray = cv2.resize(gray, (DETECT_WIDTH, int(round(h * DETECT_WIDTH / w))), interpolation=cv2.INTER_AREA)
    sharp_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    sharp = 10 * min(1.0, math.log1p(sharp_var) / math.log1p(SHARP_GOOD))
    mean = float(np.mean(gray))
    if 80 <= mean <= 175:
        bright = 10.0
    elif mean < 80:
        bright = max(0.0, 10 * (mean - 15) / 65)
    else:
        bright = max(0.0, 10 * (245 - mean) / 70)
    face_w = max((f[2] for f in faces), default=0.0) / w
    face = 10 * min(1.0, face_w / FACE_GOOD)
    parts = {"sharpness": round(sharp, 1), "brightness": round(bright, 1), "face": round(face, 1),
             "clear": 0.0 if covered else 10.0}
    notes = []
    if sharp < 6:
        notes.append("blurred")
    if mean < 80:
        notes.append("dark")
    elif mean > 175:
        notes.append("very bright")
    if not faces:
        notes.append("no face")
    elif face < 5:
        notes.append("small face")
    if covered:
        notes.append(covered)
    score = round(sum(WEIGHTS[k] * parts[k] for k in WEIGHTS) * 10)
    return {"score": score, "parts": parts, "notes": notes, "faces": len(faces)}


def _write_jpeg(path: Path, frame, quality: int = 92) -> None:
    import cv2

    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise MediaError("Could not write a frame")
    path.parent.mkdir(parents=True, exist_ok=True)
    buf.tofile(str(path))


def candidates(settings, video: Path, size: tuple[int, int], duration: float, lines: list[dict] | None,
               detector, dest_dir: Path, n: int = CANDIDATES, title_until: float = 0.0) -> list[dict[str, Any]]:
    """Frames of the rendered Short, saved at full size and ranked, best first. `title_until`: the opening
    title is on screen until then."""
    import cv2

    W, H = size
    out = []
    for i, t in enumerate(sample_times(duration, n)):
        frame = next(iter(read_frames(settings, video, t, t + 0.2, 30, (W, H))), None)
        if frame is None:
            continue
        faces = []
        if detector is not None:
            small_w = min(DETECT_WIDTH, W)
            scale = W / small_w
            small = cv2.resize(frame, (small_w, int(round(H / scale))), interpolation=cv2.INTER_AREA)
            faces = [(x * scale, y * scale, fw * scale, fh * scale) for x, y, fw, fh in detector.detect(small)]
        file = dest_dir / f"frame_{i:02d}.jpg"
        _write_jpeg(file, frame)
        covered = ("opening title on screen" if t < title_until
                   else "caption on screen" if caption_on(t, lines) else None)
        out.append({"t": t, "file": file.name, **measure(frame, faces, covered)})
    out.sort(key=lambda c: (-c["score"], c["t"]))
    return out


class Design(BaseModel):
    """The owner's thumbnail: which frame, and their own words over it (none is fine)."""

    t: float = Field(ge=0)
    text: str = Field(default="", max_length=60)
    position: Literal["top", "centre", "bottom"] = "top"
    font: str = "Montserrat Black"
    size: int = Field(default=96, ge=40, le=180)  # at 1280x720; the vertical design is scaled to match
    text_color: str = Field(default="#FFFFFF", pattern=HEX)
    outline: int = Field(default=7, ge=0, le=14)
    outline_color: str = Field(default="#000000", pattern=HEX)
    uppercase: bool = True
    logo: str | None = Field(default=None, max_length=80)  # a logo file of the project (see title_overlay)

    @field_validator("font")
    @classmethod
    def _known_font(cls, value: str) -> str:
        if value not in FONTS:
            raise ValueError(f"Unknown font: {value}. Available: {', '.join(FONTS)}")
        return value

    @field_validator("text")
    @classmethod
    def _one_line(cls, value: str) -> str:
        return " ".join(value.split())


def wrap(text: str, font: str, size: int, outline: int, uppercase: bool, width: float) -> list[str]:
    style = Style(font=font, size=size, text_color="#FFFFFF", highlight_color="#FFFFFF", emphasis_color=None,
                  outline=outline, shadow=0, position=0, uppercase=uppercase, words_per_line=1, animation="none",
                  speed=1.0)
    lines: list[str] = []
    for word in text.split():
        candidate = f"{lines[-1]} {word}" if lines else word
        if lines and text_width(candidate, style) <= width:
            lines[-1] = candidate
        else:
            lines.append(word)
    return lines


def em_size(font_file: Path, size: int) -> int:
    """FFmpeg's drawtext sizes a font by its em square; captions and titles size it by its full line height
    (winAscent + winDescent, as libass does). The drawtext size that gives letters of caption size `size`."""
    import struct

    try:
        data = font_file.read_bytes()
        tables = {}
        for i in range(struct.unpack(">H", data[4:6])[0]):
            tag, _, offset, _ = struct.unpack(">4sLLL", data[12 + 16 * i:28 + 16 * i])
            tables[tag] = offset
        units = struct.unpack(">H", data[tables[b"head"] + 18:tables[b"head"] + 20])[0]
        ascent, descent = struct.unpack(">HH", data[tables[b"OS/2"] + 74:tables[b"OS/2"] + 78])
        return max(8, round(size * units / ((ascent + descent) or units)))
    except (OSError, KeyError, struct.error):
        return max(8, round(size * 0.8))


def _colour(hex_: str) -> str:
    return "0x" + hex_.lstrip("#")


def render(settings, frame: Path, design: Design, fmt: str, dest: Path, logo: Path | None = None) -> dict[str, Any]:
    """Draw one design. Landscape puts the vertical frame over a blurred copy of itself; vertical fills
    the frame. The JPEG is kept under YouTube's 2 MB limit."""
    if not settings.ffmpeg:
        raise MediaError("ffmpeg is not installed (expected in tools\\ffmpeg)")
    W, H = SIZES[fmt]
    k = 1.0 if fmt == "landscape" else W / 1280 * 1.25
    size, outline = max(20, round(design.size * k)), round(design.outline * k)
    text = design.text.upper() if design.uppercase else design.text
    graph = []
    if fmt == "landscape":
        graph.append(f"[0:v]split[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                     f"gblur=sigma=28,eq=brightness=-0.12[bg];[b]scale=-2:{H}[fg];[bg][fg]overlay=(W-w)/2:0[base]")
    else:
        graph.append(f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}[base]")
    last = "base"
    inputs = ["-i", str(frame)]
    margin = round(H * 0.05)
    if logo is not None and logo.is_file():
        inputs += ["-i", str(logo)]
        # the corner away from the text: bottom right, or top right when the text is at the bottom
        ly = f"{round(LABEL_ZONE * H) if fmt == 'vertical' else margin}" if design.position == "bottom" else f"H-h-{margin}"
        graph.append(f"[1:v]scale=-1:{round(H * 0.12)}[lg];[{last}][lg]overlay=W-w-{margin}:{ly}[withlogo]")
        last = "withlogo"
    dest.parent.mkdir(parents=True, exist_ok=True)
    text_file = dest.with_suffix(".txt")
    lines = wrap(text, design.font, size, outline, design.uppercase, W * 0.86) if text else []
    if lines:
        text_file.write_bytes("\n".join(lines).encode("utf-8"))  # write_text would give "\r\n": two breaks
        font = settings.fonts_dir / FONTS[design.font]
        if design.position == "top":  # the vertical frame has the PART label and creator credit at its top
            y = str(round(LABEL_ZONE * H) if fmt == "vertical" else margin)
        elif design.position == "centre":
            y = "(h-text_h)/2"
        else:
            y = f"h-text_h-{margin}"
        graph.append(f"[{last}]drawtext=fontfile={_filter_path(font)}:textfile={_filter_path(text_file)}"
                     f":expansion=none:fontsize={em_size(font, size)}:fontcolor={_colour(design.text_color)}"
                     f":borderw={outline}:bordercolor={_colour(design.outline_color)}"
                     f":line_spacing={round(size * 0.08)}:text_align=center:x=(w-text_w)/2:y={y}[out]")
        last = "out"
    try:
        for q in (2, 4, 7, 10):
            run([settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *inputs,
                 "-filter_complex", ";".join(graph), "-map", f"[{last}]", "-frames:v", "1", "-q:v", str(q),
                 str(dest)], timeout=60)
            if dest.is_file() and dest.stat().st_size <= MAX_BYTES:
                break
    finally:
        text_file.unlink(missing_ok=True)
    if not dest.is_file():
        raise MediaError("Could not draw the thumbnail")
    return {"file": dest.name, "width": W, "height": H, "bytes": dest.stat().st_size, "lines": lines}
