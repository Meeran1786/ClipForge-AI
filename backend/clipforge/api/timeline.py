"""Agent Studio timeline API (stage A1): read a clip's timeline, check and apply operations, undo and redo. No AI.

Applying a batch writes the clip's edit layer and segments from the timeline and starts the usual "edit" job,
so the clip is cut, framed, captioned, rendered and checked by the same code as any other clip."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import colour as colour_mod
from .. import director
from .. import timeline as tlm
from ..clip_edits import CROP_LAYOUTS
from ..context import AppContext, get_ctx
from ..models import ClipRevision
from .edits import AROUND, _ai, _load, _words
from .projects import _busy, clip_to_dict

router = APIRouter(prefix="/api/projects", tags=["timeline"])


class OpsBody(BaseModel):
    ops: list[Any] = Field(default_factory=list)
    by: str = Field(default="owner", max_length=40)  # who sent the batch: the owner, or an agent's id
    cut_anyway: bool = False  # the owner accepts the soft problems shown (a piece edge inside a word)


def _current(clip) -> tlm.Timeline:
    return tlm.current(clip.timeline, clip.segments, clip.edits)


def _notes(clip, tl: tlm.Timeline) -> list[str]:
    """Settings that are kept but do nothing as the clip is framed now, so none is ignored silently."""
    layout, cam, notes = (clip.framing or {}).get("layout"), tl.video.camera, []
    if layout and layout not in CROP_LAYOUTS and cam and (cam.x or cam.y or cam.zoom != 1.0):
        notes.append(f"The whole clip's camera has no effect in the “{layout}” layout; it works in: "
                     + ", ".join(CROP_LAYOUTS) + ". A piece's own camera works in every layout.")
    if left_out := tlm.clip_effects(tl)[1]:
        notes.append(f"{left_out} effect(s) are left out: they come less than {tlm.EFFECT_GAP} s after another.")
    return notes


def _colours(tl: tlm.Timeline) -> list[list[float] | None]:
    """Each piece's colour as the browser's draft preview draws it: the renderer's own matrix."""
    return [colour_mod.for_browser(p.colour or tl.video.colour) for p in tl.video.items]


def _view(clip) -> dict:
    tl = _current(clip)
    return {"timeline": tl.model_dump(), "segments": tlm.segments(tl), "duration": clip.duration,
            "can_undo": tlm.can_undo(clip.timeline), "can_redo": tlm.can_redo(clip.timeline),
            "operations": list(tlm.OP_NAMES), "notes": _notes(clip, tl), "colours": _colours(tl),
            "looks": colour_mod.looks()}


def _write(s, project, clip, doc: dict) -> None:
    layer, segs = tlm.to_layer(doc, clip.edits, _ai(clip))
    clip.edits, clip.segments = layer, segs
    clip.start, clip.end = min(a for a, _ in segs), max(b for _, b in segs)
    clip.duration = round(sum(b - a for a, b in segs), 3)
    if (made := (clip.report or {}).get("studio")) is not None:  # a Short made here: its opening and ending are measured again
        words = _words(s, project.id, clip.start - AROUND, clip.end + AROUND)
        clip.valid, clip.report = director.short_report(segs, words, clip.report.get("requested_seconds") or 0, made)
    project.status, project.status_detail = "processing", None


def _render(ctx: AppContext, project_id: int, clip_id: int) -> dict:
    job = ctx.worker.enqueue("edit", project_id=project_id, params={"clip_ids": [clip_id]})
    ctx.bus.publish({"type": "project", "id": project_id})
    return job


@router.get("/{project_id}/clips/{clip_id}/timeline")
def get_timeline(project_id: int, clip_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.session() as s:
        _project, clip = _load(s, project_id, clip_id)
        return _view(clip)


def _check(s, project, clip, body: OpsBody) -> dict:
    total = float((project.media or {}).get("duration") or 0) or None
    tl = _current(clip)
    lo = min([p.src_in for p in tl.video.items] or [0.0]) - AROUND
    hi = max([p.src_out for p in tl.video.items] or [0.0]) + AROUND
    for raw in body.ops:  # words around any new range too, for the word-edge check
        if isinstance(raw, dict):
            for k in ("src_in", "src_out", "at"):
                if isinstance(raw.get(k), (int, float)):
                    lo, hi = min(lo, raw[k] - AROUND), max(hi, raw[k] + AROUND)
    return tlm.apply_batch(tl, body.ops, total, _words(s, project.id, lo, hi))


@router.post("/{project_id}/clips/{clip_id}/timeline/check")
def check_ops(project_id: int, clip_id: int, body: OpsBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    """What the batch would do, without applying it."""
    with ctx.session() as s:
        project, clip = _load(s, project_id, clip_id)
        result = _check(s, project, clip, body)
        new = tlm.Timeline(**result["timeline"]) if result["ok"] else None
        return {**result, "notes": _notes(clip, new) if new else [], "colours": _colours(new) if new else []}


@router.post("/{project_id}/clips/{clip_id}/timeline/ops")
def apply_ops(project_id: int, clip_id: int, body: OpsBody, ctx: AppContext = Depends(get_ctx)):
    with ctx.session() as s:
        project, clip = _load(s, project_id, clip_id)
        if _busy(s, project_id):
            raise HTTPException(409, "This project is still processing. Wait for it to finish first.")
        result = _check(s, project, clip, body)
        if not result["ok"]:
            return JSONResponse(status_code=422, content={
                "error": "Nothing was applied: " + "; ".join(r["reason"] for r in result["refused"]),
                "refused": result["refused"]})
        if result["problems"] and not body.cut_anyway:
            return JSONResponse(status_code=409, content={
                "error": "This edit breaks the Smart Duration rules. Choose “Cut here anyway” to keep it.",
                "problems": result["problems"]})
        if not clip.timeline:  # the clip as it was is the first revision, so the first batch can be undone
            start = _current(clip).model_dump()
            first = ClipRevision(clip_id=clip.id, kind="timeline", segments=[list(x) for x in clip.segments or []],
                                 edits={**(clip.edits or {}), "doc": start, "ops": [], "by": "start"},
                                 note="Timeline started from the clip as it was")
            s.add(first)
            s.flush()
            clip.timeline = tlm.pushed(None, start, first.id)
        doc = result["timeline"]
        _write(s, project, clip, doc)
        note = f"{body.by}: " + ", ".join(str(o.get("op")) for o in body.ops if isinstance(o, dict))
        if body.cut_anyway and result["problems"]:
            note += " (cut here anyway: " + " ".join(result["problems"]) + ")"
        rev = ClipRevision(clip_id=clip.id, kind="timeline", segments=clip.segments,
                           edits={**clip.edits, "doc": doc, "ops": body.ops, "by": body.by}, note=note[:500])
        s.add(rev)
        s.flush()
        clip.timeline = tlm.pushed(clip.timeline, doc, rev.id)
        s.commit()
        data, view = clip_to_dict(clip), _view(clip)
    return {"clip": data, **view, "job": _render(ctx, project_id, clip_id), "problems": result["problems"]}


def _step(project_id: int, clip_id: int, ctx: AppContext, delta: int) -> dict:
    with ctx.session() as s:
        project, clip = _load(s, project_id, clip_id)
        if _busy(s, project_id):
            raise HTTPException(409, "This project is still processing. Wait for it to finish first.")
        st = tlm.state(clip.timeline)
        pos = st["pos"] + delta
        if not 0 <= pos < len(st["history"]):
            raise HTTPException(409, "Nothing to undo." if delta < 0 else "Nothing to redo.")
        rev = s.get(ClipRevision, st["history"][pos])
        if rev is None or rev.clip_id != clip.id or not (rev.edits or {}).get("doc"):
            raise HTTPException(409, "That step of the history is missing.")
        doc = rev.edits["doc"]
        _write(s, project, clip, doc)
        clip.timeline = {**st, "doc": doc, "pos": pos}
        s.commit()
        data, view = clip_to_dict(clip), _view(clip)
    return {"clip": data, **view, "job": _render(ctx, project_id, clip_id)}


@router.post("/{project_id}/clips/{clip_id}/timeline/undo")
def undo(project_id: int, clip_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    return _step(project_id, clip_id, ctx, -1)


@router.post("/{project_id}/clips/{clip_id}/timeline/redo")
def redo(project_id: int, clip_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    return _step(project_id, clip_id, ctx, +1)
