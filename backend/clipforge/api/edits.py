"""Manual clip editor (11.5): new start and end, caption word fixes, revisions and restore. No AI.

Edits go into `clips.edits` and set the clip's segments, then the clip is cut, framed and captioned again by the
usual stages ("edit" job), so it is checked like any other. The source video is never written to."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from .. import clip_edits as ed
from ..context import AppContext, get_ctx
from ..models import Clip, ClipRevision, Project, TranscriptSegment, iso
from .projects import _busy, clip_to_dict

router = APIRouter(prefix="/api/projects", tags=["edits"])

AROUND = 20.0  # seconds of transcript either side of the clip offered for moving its edges


class Bounds(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)


class EditBody(Bounds):
    words: dict[str, str] = Field(default_factory=dict)
    cut_anyway: bool = False  # the owner chose to cut through the problems shown
    caption_style: dict | None = None  # this clip's own caption style (None: the project's)
    music_gap_db: int | None = Field(default=None, ge=6, le=30)  # music level under speech, this clip only
    camera: dict | None = None  # x, y (share of the picture), zoom (1-2.5), push_in (true/false/null)
    transition: str = "cut"  # at the joins: cut, crossfade or dip


class RestoreBody(BaseModel):
    to: Literal["ai", "revision"] = "ai"
    revision_id: int | None = None


def _load(s, project_id: int, clip_id: int) -> tuple[Project, Clip]:
    project, clip = s.get(Project, project_id), s.get(Clip, clip_id)
    if project is None or clip is None or clip.project_id != project_id:
        raise HTTPException(404, "Clip not found")
    return project, clip


def _ai(clip: Clip) -> dict:
    """The AI's own version: kept in the layer once the clip is edited, else the clip as it is."""
    layer = clip.edits or {}
    if isinstance(layer.get("ai"), dict) and layer["ai"].get("segments"):
        return layer["ai"]
    return {"start": clip.start, "end": clip.end, "segments": [list(x) for x in clip.segments or []],
            "duration": clip.duration}


def _words(s, project_id: int, start: float, end: float) -> list[dict]:
    rows = s.scalars(select(TranscriptSegment).where(TranscriptSegment.project_id == project_id,
                                                     TranscriptSegment.end >= start, TranscriptSegment.start <= end)
                     .order_by(TranscriptSegment.start, TranscriptSegment.id)).all()
    return sorted(({"s": float(w["s"]), "e": float(w["e"]), "w": str(w["w"]), "p": w.get("p")}
                   for r in rows for w in (r.words or []) if w.get("w") and start <= float(w["s"]) <= end),
                  key=lambda w: w["s"])


def _rev(r: ClipRevision) -> dict:
    e = r.edits or {}
    return {"id": r.id, "kind": r.kind, "created_at": iso(r.created_at), "note": r.note, "segments": r.segments,
            "start": e.get("start") if r.kind != "ai" else (r.segments or [[None]])[0][0],
            "end": e.get("end") if r.kind != "ai" else (r.segments or [[None, None]])[-1][-1],
            "words_fixed": len(e.get("words") or {})}


def _validate(s, project: Project, clip: Clip, start: float, end: float) -> dict:
    total = float((project.media or {}).get("duration") or 0) or None
    words = _words(s, project.id, start - AROUND, end + AROUND)
    soft, hard = ed.check_bounds(words, start, end, total)
    segments = ed.segments_for(_ai(clip)["segments"], start, end)
    return {"problems": soft, "blocking": hard, "segments": segments, "duration": ed.length(segments)}


def _apply(s, project: Project, clip: Clip, layer: dict | None, segments: list, kind: str, note: str | None) -> None:
    clip.edits, clip.segments = layer, segments
    clip.timeline = None  # a manual-editor change: the Agent Studio timeline starts again from this cut
    clip.start, clip.end = min(a for a, _ in segments), max(b for _, b in segments)  # pieces may play in any order
    clip.duration = ed.length(segments)
    s.add(ClipRevision(clip_id=clip.id, kind=kind, edits=layer, segments=segments, note=note))
    project.status, project.status_detail = "processing", None


@router.get("/{project_id}/clips/{clip_id}/edits")
def get_edits(project_id: int, clip_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.session() as s:
        project, clip = _load(s, project_id, clip_id)
        layer, problem = ed.parse(clip.edits)
        ai = _ai(clip)
        lo, hi = min(ai["start"], clip.start or 0) - AROUND, max(ai["end"], clip.end or 0) + AROUND
        fixes = layer.words if layer else {}
        words = [{**w, "fixed": fixes.get(f"{w['s']:.3f}"), "in_clip": any(a - ed.EDGE <= w["s"] < b for a, b in clip.segments or [])}
                 for w in _words(s, project_id, lo, hi)]
        return {"edited": layer is not None, "problem": problem, "layer": layer.model_dump() if layer else None,
                "start": clip.start, "end": clip.end, "duration": clip.duration, "segments": clip.segments,
                "ai": ai, "words": words, "video_duration": (project.media or {}).get("duration")}


@router.post("/{project_id}/clips/{clip_id}/edits/validate")
def validate_edits(project_id: int, clip_id: int, body: Bounds, ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.session() as s:
        project, clip = _load(s, project_id, clip_id)
        return _validate(s, project, clip, body.start, body.end)


@router.put("/{project_id}/clips/{clip_id}/edits")
def save_edits(project_id: int, clip_id: int, body: EditBody, ctx: AppContext = Depends(get_ctx)):
    with ctx.session() as s:
        project, clip = _load(s, project_id, clip_id)
        if _busy(s, project_id):
            raise HTTPException(409, "This project is still processing. Wait for it to finish first.")
        check = _validate(s, project, clip, body.start, body.end)
        before, _ = ed.parse(clip.edits)
        moved = abs(body.start - float(clip.start or 0)) > 0.005 or abs(body.end - float(clip.end or 0)) > 0.005
        if not moved:  # only the words, style or music changed: the cut stands as it was
            check["problems"], check["blocking"] = [], []
            if before is not None:
                check["segments"] = [list(x) for x in clip.segments or []]
        if check["blocking"]:
            raise HTTPException(422, " ".join(check["blocking"]))
        if check["problems"] and not body.cut_anyway:
            return JSONResponse(status_code=409, content={
                "error": "This cut breaks the Smart Duration rules. Choose “Cut here anyway” to keep it.",
                "problems": check["problems"]})
        try:
            kept = before.cut_anyway if (before is not None and not moved) else []
            layer = ed.EditLayer(start=body.start, end=body.end, words=body.words,
                                 cut_anyway=check["problems"] if body.cut_anyway else kept, ai=_ai(clip),
                                 caption_style=body.caption_style, music_gap_db=body.music_gap_db,
                                 camera=body.camera, transition=body.transition)
            layer.colour = before.colour if before is not None else None  # the whole clip's, wherever it is cut
            if before is not None and not moved:  # same pieces: what Agent Studio set on them stays
                layer.range_cameras, layer.range_moves = before.range_cameras, before.range_moves
                layer.effects, layer.texts, layer.range_colours = before.effects, before.texts, before.range_colours
                if body.transition == before.transition:
                    layer.joins = before.joins
        except ValueError as e:
            lines = [ln.strip() for ln in str(e).splitlines() if ln.strip()]
            raise HTTPException(422, next((ln.removeprefix("Value error, ") for ln in lines if ln.startswith(("Value error", "Input"))),
                                          lines[-1] if lines else "Invalid edit"))
        first = not clip.edits
        if first:  # the AI's version is the first revision, so it can always be restored exactly
            ai = layer.ai or {}
            s.add(ClipRevision(clip_id=clip.id, kind="ai", edits=None, segments=ai.get("segments"),
                               note="The AI's cut"))
        _apply(s, project, clip, layer.model_dump(), check["segments"], "edit",
               "Cut here anyway: " + " ".join(check["problems"]) if body.cut_anyway and check["problems"] else None)
        s.commit()
        data = clip_to_dict(clip)
    job = ctx.worker.enqueue("edit", project_id=project_id, params={"clip_ids": [clip_id]})
    ctx.bus.publish({"type": "project", "id": project_id})
    return {"clip": data, "job": job, "recorded_problems": layer.cut_anyway}


@router.get("/{project_id}/clips/{clip_id}/revisions")
def revisions(project_id: int, clip_id: int, ctx: AppContext = Depends(get_ctx)) -> list[dict]:
    with ctx.session() as s:
        _load(s, project_id, clip_id)
        rows = s.scalars(select(ClipRevision).where(ClipRevision.clip_id == clip_id)
                         .order_by(ClipRevision.id.desc())).all()
        return [_rev(r) for r in rows]


@router.post("/{project_id}/clips/{clip_id}/restore")
def restore(project_id: int, clip_id: int, body: RestoreBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.session() as s:
        project, clip = _load(s, project_id, clip_id)
        if _busy(s, project_id):
            raise HTTPException(409, "This project is still processing. Wait for it to finish first.")
        if body.to == "ai":
            ai = _ai(clip)
            _apply(s, project, clip, None, [list(x) for x in ai["segments"]], "restore", "Back to the AI's cut")
        else:
            rev = s.get(ClipRevision, body.revision_id or -1)
            if rev is None or rev.clip_id != clip_id or not rev.segments:
                raise HTTPException(404, "Revision not found")
            if rev.kind == "ai":
                _apply(s, project, clip, None, [list(x) for x in rev.segments], "restore", "Back to the AI's cut")
            else:
                layer, problem = ed.parse(rev.edits)
                if layer is None:
                    raise HTTPException(422, problem or "That revision cannot be read")
                _apply(s, project, clip, {**layer.model_dump(), "ai": _ai(clip)}, [list(x) for x in rev.segments],
                       "restore", f"Back to revision {rev.id}")
        s.commit()
        data = clip_to_dict(clip)
    job = ctx.worker.enqueue("edit", project_id=project_id, params={"clip_ids": [clip_id]})
    ctx.bus.publish({"type": "project", "id": project_id})
    return {"clip": data, "job": job}
