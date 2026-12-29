"""A Short's thumbnail (11.4): real frames of the final render, ranked by measurement; the owner's design
drawn at 1280x720 and 1080x1920; and, only when the owner asks, sent to YouTube for their uploaded Short."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import ValidationError

from .. import brand as br
from .. import thumbnails as th
from .. import title_overlay as to
from .. import youtube as yt
from ..captions import FONTS
from ..context import AppContext, get_ctx
from ..framing import make_detector
from ..media import MediaError, read_frames
from ..models import Clip, Project, iso, utcnow
from ..schemas import ProjectOptions, normalise_options
from sqlalchemy.orm import object_session

router = APIRouter(prefix="/api", tags=["thumbnails"])

_FRAME = re.compile(r"^frame_(\d{2}|custom)\.jpg$")


def _clip(s, project_id: int, clip_id: int) -> tuple[Project, Clip]:
    project, clip = s.get(Project, project_id), s.get(Clip, clip_id)
    if project is None or clip is None or clip.project_id != project_id:
        raise HTTPException(404, "Clip not found")
    return project, clip


def folder(ctx: AppContext, project_id: int, clip_id: int) -> Path:
    return ctx.settings.project_dir(project_id) / "thumbnails" / f"clip_{clip_id}"


def _final(clip: Clip) -> dict:
    final = clip.final or {}
    if not final.get("file") or not Path(final["file"]).is_file():
        raise HTTPException(409, "Render the final Short first: thumbnails are taken from it.")
    return final


def _logos(ctx: AppContext, project_id: int) -> list[str]:
    d = to.logo_dir(ctx.settings, project_id)
    return sorted(p.name for p in d.glob("logo_*") if p.suffix.lower() in to.LOGO_TYPES) if d.is_dir() else []


def _defaults(clip: Clip) -> dict:
    """A new design's starting look: the brand kit's thumbnail font and colour, if the project has one."""
    d = th.Design(t=0).model_dump()
    s = object_session(clip)
    try:
        options = ProjectOptions(**normalise_options(clip.project.options))
    except ValueError:
        return d
    _row, profile = br.profile_for(s, options) if s is not None else (None, None)
    if profile is not None:
        d.update({k: v for k, v in (("font", profile.thumbnail_font), ("text_color", profile.thumbnail_color))
                  if v})
    return d


def _out(ctx: AppContext, project_id: int, clip: Clip) -> dict:
    stored = clip.thumbnail or {}
    final = clip.final or {}
    return {
        "candidates": stored.get("candidates") or [],
        "from_render": stored.get("from_render"),
        "stale": bool(stored.get("candidates")) and stored.get("from_render") != final.get("rendered_at"),
        "design": stored.get("design"), "files": stored.get("files") or {}, "made_at": stored.get("made_at"),
        "youtube": stored.get("youtube"), "video_id": (clip.youtube or {}).get("video_id"),
        "has_final": bool(final.get("file")), "duration": final.get("duration") or clip.duration,
        "defaults": _defaults(clip), "fonts": list(FONTS), "logos": _logos(ctx, project_id),
        "weights": th.WEIGHTS, "not_measured": th.NOT_MEASURED,
    }


@router.get("/projects/{project_id}/clips/{clip_id}/thumbnail")
def get_thumbnail(project_id: int, clip_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.session() as s:
        _, clip = _clip(s, project_id, clip_id)
        return _out(ctx, project_id, clip)


@router.post("/projects/{project_id}/clips/{clip_id}/thumbnail/candidates")
def make_candidates(project_id: int, clip_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Take candidate frames from the final render and rank them. No AI; a few seconds."""
    with ctx.session() as s:
        _, clip = _clip(s, project_id, clip_id)
        final = dict(_final(clip))
        lines = list((clip.captions or {}).get("lines") or [])
        title = final.get("title") or {}
        title_until = float(title.get("seconds") or 0) + to.OUT_SECONDS if title.get("shown") else 0.0
    dest = folder(ctx, project_id, clip_id)
    for old in dest.glob("frame_*.jpg"):
        old.unlink(missing_ok=True)
    try:
        found = th.candidates(ctx.settings, Path(final["file"]), (int(final["width"]), int(final["height"])),
                              float(final.get("duration") or 0), lines, make_detector(ctx.settings), dest,
                              title_until=title_until)
    except MediaError as exc:
        raise HTTPException(409, str(exc)) from exc
    with ctx.session() as s:
        _, clip = _clip(s, project_id, clip_id)
        clip.thumbnail = {**(clip.thumbnail or {}), "candidates": found, "from_render": final.get("rendered_at")}
        s.commit()
        return _out(ctx, project_id, clip)


def _frame_for(ctx: AppContext, project_id: int, clip_id: int, clip: Clip, t: float) -> Path:
    """The candidate frame at t, or that exact frame of the final render taken now."""
    for c in (clip.thumbnail or {}).get("candidates") or []:
        if abs(float(c["t"]) - t) < 0.005:
            path = folder(ctx, project_id, clip_id) / c["file"]
            if path.is_file():
                return path
    final = _final(clip)
    if t > float(final.get("duration") or 0):
        raise HTTPException(422, "That time is after the end of the Short.")
    W, H = int(final["width"]), int(final["height"])
    frame = next(iter(read_frames(ctx.settings, Path(final["file"]), t, t + 0.2, 30, (W, H))), None)
    if frame is None:
        raise HTTPException(409, "Could not read that frame.")
    path = folder(ctx, project_id, clip_id) / "frame_custom.jpg"
    th._write_jpeg(path, frame)
    return path


@router.put("/projects/{project_id}/clips/{clip_id}/thumbnail")
def save_design(project_id: int, clip_id: int, body: dict, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Draw the owner's design at both sizes and keep it. It goes into the next export."""
    try:
        design = th.Design(**{k: v for k, v in body.items() if k in th.Design.model_fields})
    except ValidationError as exc:
        first = exc.errors()[0]
        raise HTTPException(422, f"{'.'.join(str(x) for x in first['loc'])}: {first['msg']}") from exc
    if design.logo and design.logo not in _logos(ctx, project_id):
        raise HTTPException(422, "That logo is not in this project. Add it again.")
    with ctx.session() as s:
        _, clip = _clip(s, project_id, clip_id)
        frame = _frame_for(ctx, project_id, clip_id, clip, design.t)
    logo = to.logo_dir(ctx.settings, project_id) / design.logo if design.logo else None
    dest = folder(ctx, project_id, clip_id)
    files = {}
    try:
        for fmt in th.SIZES:
            path = dest / f"thumbnail_{fmt}.jpg"
            files[fmt] = {**th.render(ctx.settings, frame, design, fmt, path, logo), "path": str(path)}
    except MediaError as exc:
        raise HTTPException(409, str(exc)) from exc
    with ctx.session() as s:
        _, clip = _clip(s, project_id, clip_id)
        clip.thumbnail = {**(clip.thumbnail or {}), "design": design.model_dump(), "files": files,
                          "made_at": iso(utcnow())}
        s.commit()
        out = _out(ctx, project_id, clip)
    ctx.bus.publish({"type": "project", "id": project_id})
    return out


@router.get("/projects/{project_id}/clips/{clip_id}/thumbnail/frames/{name}")
def get_frame(project_id: int, clip_id: int, name: str, ctx: AppContext = Depends(get_ctx)) -> FileResponse:
    if not _FRAME.match(name):
        raise HTTPException(404, "No such frame")
    path = folder(ctx, project_id, clip_id) / name
    if not path.is_file():
        raise HTTPException(404, "No such frame")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/projects/{project_id}/clips/{clip_id}/thumbnail.jpg")
def get_image(project_id: int, clip_id: int, format: Literal["landscape", "vertical"] = "landscape",
              ctx: AppContext = Depends(get_ctx)) -> FileResponse:
    path = folder(ctx, project_id, clip_id) / f"thumbnail_{format}.jpg"
    if not path.is_file():
        raise HTTPException(404, "No thumbnail made yet")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.post("/projects/{project_id}/clips/{clip_id}/thumbnail/youtube")
def send_to_youtube(project_id: int, clip_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Send the 1280x720 thumbnail to the owner's uploaded Short, once, because the owner pressed the button.
    If YouTube refuses (for example a channel not verified for custom thumbnails), that is shown, not retried."""
    with ctx.session() as s:
        _, clip = _clip(s, project_id, clip_id)
        video_id = (clip.youtube or {}).get("video_id")
        if not video_id:
            raise HTTPException(409, "Upload the Short to YouTube first.")
    path = folder(ctx, project_id, clip_id) / "thumbnail_landscape.jpg"
    if not path.is_file():
        raise HTTPException(409, "Make the thumbnail first.")
    http = yt.make_http()
    record = {"at": iso(utcnow()), "video_id": video_id, "bytes": path.stat().st_size}
    try:
        yt.set_thumbnail(ctx.settings, http, video_id, path)
        record["status"] = "sent"
    except yt.YouTubeError as exc:
        record.update(status="refused" if isinstance(exc, yt.Refused) else "failed", error=str(exc))
    except httpx.HTTPError as exc:
        record.update(status="failed", error=f"YouTube could not be reached ({exc}).")
    finally:
        http.close()
    with ctx.session() as s:
        _, clip = _clip(s, project_id, clip_id)
        clip.thumbnail = {**(clip.thumbnail or {}), "youtube": record}
        s.commit()
        out = _out(ctx, project_id, clip)
    if record["status"] != "sent":
        raise HTTPException(409 if record["status"] == "refused" else 502, record["error"])
    return out
