"""The opening title of one Short: the owner's words, look and timing, a logo, and a preview still."""

from __future__ import annotations

import secrets
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, ValidationError

from .. import pipelines
from .. import title_overlay as to
from ..captions import FONTS
from ..context import AppContext, get_ctx
from ..media import MediaError
from ..models import Clip, Project, iso, utcnow

router = APIRouter(prefix="/api", tags=["title"])

MAX_LOGO = 5 * 1024 * 1024


class PreviewIn(BaseModel):
    title: dict
    at: float = Field(default=1.5, ge=0)


def _clip(s, project_id: int, clip_id: int) -> tuple[Project, Clip]:
    project, clip = s.get(Project, project_id), s.get(Clip, clip_id)
    if project is None or clip is None or clip.project_id != project_id:
        raise HTTPException(404, "Clip not found")
    return project, clip


def _logos(ctx: AppContext, project_id: int) -> list[str]:
    folder = to.logo_dir(ctx.settings, project_id)
    return sorted(p.name for p in folder.glob("logo_*") if p.suffix.lower() in to.LOGO_TYPES) if folder.is_dir() else []


def _spec(ctx: AppContext, project_id: int, body: dict) -> to.TitleOverlay:
    try:
        spec = to.TitleOverlay(**{k: v for k, v in body.items() if k in to.TitleOverlay.model_fields})
    except ValidationError as exc:
        first = exc.errors()[0]
        raise HTTPException(422, f"{'.'.join(str(x) for x in first['loc'])}: {first['msg']}") from exc
    if spec.logo and spec.logo not in _logos(ctx, project_id):
        raise HTTPException(422, "That logo is not in this project. Add it again.")
    return spec


def _out(ctx: AppContext, project_id: int, clip: Clip) -> dict:
    stored = clip.title_overlay or {}
    spec = to.spec_of(stored)
    final = clip.final or {}
    updated = stored.get("updated_at") or ""
    return {
        "title": spec.model_dump(), "active": spec.active(), "updated_at": updated or None,
        "in_preview": (clip.captions or {}).get("title"), "in_final": final.get("title") if final else None,
        "render_needed": bool(final) and updated > (final.get("rendered_at") or ""),
        "length": float(clip.duration or 0), "defaults": to.TitleOverlay().model_dump(),
        "presets": to.PRESETS, "fonts": list(FONTS), "logos": _logos(ctx, project_id),
        "limits": {"seconds": [to.MIN_SECONDS, to.MAX_SECONDS], "size": [48, 150]},
    }


@router.get("/projects/{project_id}/clips/{clip_id}/title")
def get_title(project_id: int, clip_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.session() as s:
        _, clip = _clip(s, project_id, clip_id)
        return _out(ctx, project_id, clip)


@router.put("/projects/{project_id}/clips/{clip_id}/title")
def save_title(project_id: int, clip_id: int, body: dict, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Keep the owner's title for this Short. It shows in the next preview and final render; nothing is re-cut."""
    spec = _spec(ctx, project_id, body)
    with ctx.session() as s:
        _, clip = _clip(s, project_id, clip_id)
        clip.title_overlay = {**spec.model_dump(), "updated_at": iso(utcnow())}
        s.commit()
        out = _out(ctx, project_id, clip)
    ctx.bus.publish({"type": "project", "id": project_id})
    return out


@router.post("/projects/{project_id}/clips/{clip_id}/title/preview")
def preview(project_id: int, clip_id: int, body: PreviewIn, ctx: AppContext = Depends(get_ctx)) -> Response:
    """A still of the Short at `at` seconds with this (unsaved) title, drawn by the real renderer."""
    spec = _spec(ctx, project_id, body.title)
    folder = Path(tempfile.mkdtemp(prefix="title_", dir=ctx.settings.project_dir(project_id)))
    dest = folder / "still.png"
    try:
        with ctx.session() as s:
            _clip(s, project_id, clip_id)
            info = pipelines.title_still(ctx.settings, s, project_id, clip_id, spec.model_dump(), body.at, dest)
        data = dest.read_bytes()
    except MediaError as exc:
        raise HTTPException(409, str(exc)) from exc
    finally:
        for p in folder.glob("*"):
            p.unlink(missing_ok=True)
        folder.rmdir()
    headers = {"Cache-Control": "no-store", "X-Title-Moved": (info["title"] or {}).get("moved") or "",
               "X-Title-Position": (info["title"] or {}).get("position") or ""}
    return Response(content=data, media_type="image/png", headers={k: v for k, v in headers.items() if v})


@router.post("/projects/{project_id}/title/logo")
async def upload_logo(project_id: int, file: UploadFile = File(...), ctx: AppContext = Depends(get_ctx)) -> dict:
    """A small logo or badge (PNG with transparency works best) for this project's titles."""
    with ctx.session() as s:
        if s.get(Project, project_id) is None:
            raise HTTPException(404, "Project not found")
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in to.LOGO_TYPES:
        raise HTTPException(422, "Use a PNG, JPG or WebP image.")
    data = await file.read(MAX_LOGO + 1)
    if len(data) > MAX_LOGO:
        raise HTTPException(413, "The image is too large (over 5 MB).")
    folder = to.logo_dir(ctx.settings, project_id)
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"logo_{secrets.token_hex(4)}{suffix}"
    dest.write_bytes(data)
    if to.load_logo(dest) is None:
        dest.unlink(missing_ok=True)
        raise HTTPException(422, "That file could not be read as an image.")
    return {"logo": dest.name, "logos": _logos(ctx, project_id)}


@router.get("/projects/{project_id}/title/logo/{name}")
def get_logo(project_id: int, name: str, ctx: AppContext = Depends(get_ctx)) -> FileResponse:
    if name not in _logos(ctx, project_id):
        raise HTTPException(404, "No such logo")
    path = to.logo_dir(ctx.settings, project_id) / name
    return FileResponse(path, media_type=to.LOGO_TYPES[path.suffix.lower()])
