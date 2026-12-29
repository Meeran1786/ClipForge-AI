"""Deleting original videos and posted Shorts' files, by hand or automatically; see cleanup.py."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from .. import cleanup
from ..context import AppContext, get_ctx
from ..models import Clip, Project
from ..rights import download_blocker
from ..schemas import project_to_dict

router = APIRouter(prefix="/api", tags=["cleanup"])


class CleanupSettings(BaseModel):
    originals: bool | None = None
    shorts: bool | None = None


def _status(ctx: AppContext) -> dict:
    with ctx.session() as s:
        rows = [cleanup.original_status(ctx.settings, s, p) for p in s.scalars(select(Project).order_by(Project.id))]
        leaving = [{"clip_id": c.id, "project_id": c.project_id, "title": (c.meta or {}).get("title"),
                    "remove_at": view["remove_at"]}
                   for c in s.scalars(select(Clip).where(Clip.cleanup.is_not(None)))
                   if (view := cleanup.short_view(c)) and view["remove_at"]]
        return {"settings": cleanup.load(s), "hours": cleanup.HOURS,
                "originals": sorted((r for r in rows if r["exists"]), key=lambda r: -r["bytes"]),
                "shorts": sorted(leaving, key=lambda r: r["remove_at"])}


@router.get("/settings/cleanup")
def get_cleanup(ctx: AppContext = Depends(get_ctx)) -> dict:
    return _status(ctx)


@router.put("/settings/cleanup")
def put_cleanup(body: CleanupSettings, ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.session() as s:
        cleanup.save(s, body.model_dump(exclude_none=True))
    if ctx.outreach is not None:
        ctx.outreach.wake()
    return _status(ctx)


def _project(s, project_id: int) -> Project:
    project = s.get(Project, project_id)
    if project is None:
        raise HTTPException(404, "Project not found")
    return project


@router.get("/projects/{project_id}/original")
def original(project_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.session() as s:
        return cleanup.original_status(ctx.settings, s, _project(s, project_id))


@router.delete("/projects/{project_id}/original")
def delete_original(project_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Delete the downloaded original. Clips, finished Shorts, transcript and preview copy stay."""
    with ctx.session() as s:
        try:
            cleanup.remove_original(ctx.settings, s, _project(s, project_id), "owner")
        except cleanup.Blocked as exc:
            raise HTTPException(409, str(exc)) from exc
        out = cleanup.original_status(ctx.settings, s, s.get(Project, project_id))
    ctx.bus.publish({"type": "project", "id": project_id})
    return out


@router.post("/projects/{project_id}/original")
def original_again(project_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Download a deleted original again, under the same rights check as the first time."""
    with ctx.session() as s:
        project = _project(s, project_id)
        if not cleanup.original_status(ctx.settings, s, project)["removed_at"] or not project.source_url:
            raise HTTPException(409, "This project's original was not deleted.")
        if cleanup._busy(s, project_id):
            raise HTTPException(409, "This project is still processing. Wait for it to finish first.")
        why = download_blocker(project.rights_status, project.creator, project.rights_note)
        if why:
            raise HTTPException(409, why)
        project.status, project.status_detail = "processing", None
        s.commit()
        data = project_to_dict(project)
    ctx.worker.enqueue("original_again", project_id=project_id)
    ctx.bus.publish({"type": "project", "id": project_id})
    return data


@router.delete("/projects/{project_id}/clips/{clip_id}/final")
def delete_short_file(project_id: int, clip_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Delete a Short's finished file from this computer. What is on the platforms is not touched."""
    from .projects import clip_to_dict

    with ctx.session() as s:
        clip = s.get(Clip, clip_id)
        if clip is None or clip.project_id != project_id:
            raise HTTPException(404, "Clip not found")
        try:
            cleanup.remove_short(s, clip, "owner")
        except cleanup.Blocked as exc:
            raise HTTPException(409, str(exc)) from exc
        data = clip_to_dict(clip)
    ctx.bus.publish({"type": "project", "id": project_id})
    return data
