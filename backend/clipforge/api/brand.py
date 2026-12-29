"""Creator brand kits (11.6): saved profiles, their logo, and which projects use them."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import ValidationError
from sqlalchemy import select

from .. import brand as br
from ..context import AppContext, get_ctx
from ..models import BrandProfile, Project, iso, utcnow

router = APIRouter(prefix="/api/brand", tags=["brand"])


def _profile(body: dict) -> br.Profile:
    try:
        return br.Profile(**{k: v for k, v in body.items() if k in br.Profile.model_fields})
    except ValidationError as exc:
        first = exc.errors()[0]
        raise HTTPException(422, f"{'.'.join(str(x) for x in first['loc'])}: {first['msg']}") from exc


def _users(s, profile_id: int) -> list[Project]:
    return [p for p in s.scalars(select(Project)) if (p.options or {}).get("brand_profile_id") == profile_id]


def _row(s, profile_id: int) -> BrandProfile:
    row = s.get(BrandProfile, profile_id)
    if row is None:
        raise HTTPException(404, "No such brand profile")
    return row


def _out(ctx: AppContext, s, row: BrandProfile) -> dict:
    profile = br.Profile(**{**(row.data or {}), "name": row.name})
    users = _users(s, row.id)
    return {"id": row.id, **profile.model_dump(), "logo": row.logo,
            "has_logo": br.logo_path(ctx.settings, row) is not None, "fills": br.project_fields(profile),
            "used_by": [{"id": p.id, "title": p.title} for p in users],
            "created_at": iso(row.created_at), "updated_at": iso(row.updated_at)}


@router.get("")
def list_profiles(ctx: AppContext = Depends(get_ctx)) -> list[dict]:
    with ctx.session() as s:
        return [_out(ctx, s, r) for r in s.scalars(select(BrandProfile).order_by(BrandProfile.name))]


@router.post("", status_code=201)
def create_profile(body: dict, ctx: AppContext = Depends(get_ctx)) -> dict:
    profile = _profile(body)
    with ctx.session() as s:
        row = BrandProfile(name=profile.name, data=profile.model_dump(exclude={"name"}))
        s.add(row)
        s.commit()
        return _out(ctx, s, row)


@router.get("/{profile_id}")
def get_profile(profile_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.session() as s:
        return _out(ctx, s, _row(s, profile_id))


@router.patch("/{profile_id}")
def update_profile(profile_id: int, body: dict, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Change a profile. Projects using it pick up the watermark, title tone and thumbnail look at their
    next render; their caption look and layout stay as they are (they were copied when chosen)."""
    with ctx.session() as s:
        row = _row(s, profile_id)
        current = {**(row.data or {}), "name": row.name}
        profile = _profile({**current, **body})
        row.name, row.data, row.updated_at = profile.name, profile.model_dump(exclude={"name"}), utcnow()
        s.commit()
        return _out(ctx, s, row)


@router.delete("/{profile_id}")
def delete_profile(profile_id: int, confirm: bool = False, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Delete a profile. If projects use it, this asks first; with `confirm` they go back to no profile
    (their caption look and layout are kept as they are)."""
    with ctx.session() as s:
        row = _row(s, profile_id)
        users = _users(s, profile_id)
        if users and not confirm:
            names = ", ".join(f"“{p.title}”" for p in users[:3]) + (" and more" if len(users) > 3 else "")
            raise HTTPException(409, f"Used by {len(users)} project(s): {names}. Delete it anyway? They will "
                                     "have no brand profile: no watermark or title tone.")
        for p in users:
            p.options = {k: v for k, v in (p.options or {}).items() if k != "brand_profile_id"}
        s.delete(row)
        s.commit()
    br.remove_files(ctx.settings, profile_id)
    for p in users:
        ctx.bus.publish({"type": "project", "id": p.id})
    return {"deleted": profile_id, "projects_cleared": [p.id for p in users]}


@router.post("/{profile_id}/logo")
async def upload_logo(profile_id: int, file: UploadFile = File(...), ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.session() as s:
        _row(s, profile_id)
    suffix = Path(file.filename or "").suffix.lower()
    data = await file.read(br.MAX_LOGO + 1)
    why = br.check_logo(data, suffix)
    if why:
        raise HTTPException(422, why)
    name = br.save_logo(ctx.settings, profile_id, data, suffix)
    with ctx.session() as s:
        row = _row(s, profile_id)
        row.logo, row.updated_at = name, utcnow()
        s.commit()
        return _out(ctx, s, row)


@router.get("/{profile_id}/logo")
def get_logo(profile_id: int, ctx: AppContext = Depends(get_ctx)) -> FileResponse:
    with ctx.session() as s:
        path = br.logo_path(ctx.settings, _row(s, profile_id))
    if path is None:
        raise HTTPException(404, "No logo")
    return FileResponse(path, headers={"Cache-Control": "no-store"})
