"""Scene understanding (11.2): people tracked across sampled frames, and the video's cuts, fades and camera
moves. Read from what the framing and video-signals stages stored; nothing is re-scanned and no AI is asked."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from .. import scene
from ..context import AppContext, get_ctx
from ..framing import samples_from_json
from ..captions import clip_words
from ..models import Clip, Project, TranscriptSegment
from ..music import to_clip_time

router = APIRouter(prefix="/api", tags=["scene"])


def _on_clip(events: list[dict], segments: list) -> list[dict]:
    """Events inside the clip, on the clip's clock (an event across a removed gap keeps the parts it can)."""
    out = []
    for e in events:
        a, b = to_clip_time(e["start"], segments), to_clip_time(e["end"], segments)
        if a is None and b is None:
            continue
        out.append({**e, "start": a if a is not None else b, "end": b if b is not None else a})
    return out


@router.get("/projects/{project_id}/scene")
def project_scene(project_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.session() as s:
        project = s.get(Project, project_id)
        if project is None:
            raise HTTPException(404, "Project not found")
        clips = [(c.id, c.rank, c.part, [list(x) for x in (c.segments or [])], c.framing or {})
                 for c in s.scalars(select(Clip).where(Clip.project_id == project_id).order_by(Clip.rank, Clip.part, Clip.id))]
        words = [w for r in s.scalars(select(TranscriptSegment).where(TranscriptSegment.project_id == project_id)
                                      .order_by(TranscriptSegment.start, TranscriptSegment.id))
                 for w in (r.words or []) if w.get("w")]
    pdir = ctx.settings.project_dir(project_id)
    signals_file = pdir / "video_signals.json"
    signals = json.loads(signals_file.read_text(encoding="utf-8")) if signals_file.is_file() else {}
    whole = scene.transitions(signals)
    out_clips = []
    for cid, rank, part, segments, framing in clips:
        faces = pdir / "framing" / str(framing.get("faces_file") or "")
        row: dict = {"id": cid, "rank": rank, "part": part}
        if framing.get("faces_file") and faces.is_file():
            speech = [(w.s, w.e) for w in clip_words(words, segments)] if segments else []
            row["people"] = scene.clip_scene(samples_from_json(json.loads(faces.read_text(encoding="utf-8"))), speech)
            row["detector"] = bool(framing.get("detector", True))
        else:
            row["people"] = None
            row["note"] = "Not framed yet: faces are found when the clip is framed."
        row["transitions"] = {k: _on_clip(whole[k], segments) for k in ("cuts", "fades", "camera_moves")} if segments else None
        out_clips.append(row)
    return {
        "source": "measured",
        "seen_in": "sampled frames",
        "note": "Found from the picture by measurement (faces, brightness and movement), never by the AI. "
                "Who speaks is a guess from mouth movement while words are heard; voices are not recognised. "
                "Something that happens between two samples, or a face turned away, is missed.",
        "video": {"available": bool(signals), **whole},
        "clips": out_clips,
    }
