"""Suggest hooks (Phase 12, Stage 5): ask, edit, and choose what to use. Nothing is applied by itself."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from .. import hooks as hk
from .. import metadata as md
from ..context import AppContext, get_ctx
from ..jobs.engine import ACTIVE_JOB
from ..models import Clip, Job, Moment, Project, iso, utcnow
from ..title_overlay import TitleOverlay
from .projects import clip_to_dict

router = APIRouter(prefix="/api/projects", tags=["hooks"])


class SuggestRequest(BaseModel):
    clip_ids: list[int] = Field(min_length=1, max_length=30)


class Caption(BaseModel):
    name: str = Field(max_length=60)
    how: str = Field(default="", max_length=200)


class SuggestionEdit(BaseModel):
    hooks: list[str] | None = Field(default=None, max_length=5)
    titles: list[str] | None = Field(default=None, max_length=5)
    captions: list[Caption] | None = Field(default=None, max_length=4)
    summary: str | None = Field(default=None, max_length=500)
    ending: str | None = Field(default=None, max_length=500)
    why_watch: str | None = Field(default=None, max_length=500)


class Use(BaseModel):
    kind: Literal["title", "hook", "edges", "edges_undo"]
    text: str | None = Field(default=None, max_length=200)


def _clip(s, project_id: int, clip_id: int) -> Clip:
    clip = s.get(Clip, clip_id)
    if clip is None or clip.project_id != project_id:
        raise HTTPException(404, "Clip not found")
    return clip


@router.post("/{project_id}/suggest-hooks")
def suggest_hooks(project_id: int, body: SuggestRequest, ctx: AppContext = Depends(get_ctx)) -> dict:
    """One AI request for the named clips. Only stores suggestions."""
    with ctx.session() as s:
        if s.get(Project, project_id) is None:
            raise HTTPException(404, "Project not found")
        busy = s.scalars(select(Job).where(Job.project_id == project_id, Job.status.in_(ACTIVE_JOB))).first()
        if busy is not None:
            raise HTTPException(409, "This project is still processing. Wait for it to finish first.")
        ids = {c.id for c in s.scalars(select(Clip).where(Clip.project_id == project_id))}
        if not set(body.clip_ids) <= ids:
            raise HTTPException(404, "Clip not found")
    return ctx.worker.enqueue("hooks", project_id=project_id, params={"clip_ids": body.clip_ids})


@router.patch("/{project_id}/clips/{clip_id}/suggestions")
def edit_suggestions(project_id: int, clip_id: int, body: SuggestionEdit, ctx: AppContext = Depends(get_ctx)) -> dict:
    """The owner's own wording of the suggestions (links are still taken out)."""
    with ctx.session() as s:
        clip = _clip(s, project_id, clip_id)
        if not clip.suggestions:
            raise HTTPException(409, "Ask for suggestions first.")
        sug = dict(clip.suggestions)
        if body.hooks is not None:
            sug["hooks"] = [t for t in (hk.no_links(h, hk.HOOK_MAX) for h in body.hooks) if t]
        if body.titles is not None:
            sug["titles"] = [t for t in (hk.no_links(x, md.TITLE_MAX) for x in body.titles) if t]
        if body.captions is not None:
            sug["captions"] = [{"name": hk.no_links(c.name, 60), "how": hk.no_links(c.how, 200)} for c in body.captions]
        for k in ("summary", "ending", "why_watch"):
            v = getattr(body, k)
            if v is not None:
                sug[k] = hk.no_links(v, 500)
        sug["edited"], sug["edited_at"] = True, iso(utcnow())
        clip.suggestions = sug
        s.commit()
        data = clip_to_dict(clip)
    ctx.bus.publish({"type": "project", "id": project_id})
    return data


@router.post("/{project_id}/clips/{clip_id}/suggestions/use")
def use_suggestion(project_id: int, clip_id: int, body: Use, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Use one suggestion, chosen (and possibly reworded) by the owner.

    * title: becomes the Short's title (part numbers and limits added by code; the description, with its
      credits, is not touched). Without text yet, it is kept and used when the text is written.
    * hook: becomes the opening title's text (its look is kept, or the default look).
    * edges: the moment's span becomes the one Smart Duration placed; it takes effect at the next "Cut again".
    * edges_undo: puts the moment's span back as it was.
    """
    note = None
    with ctx.session() as s:
        clip = _clip(s, project_id, clip_id)
        sug = dict(clip.suggestions or {})
        if body.kind in ("title", "hook"):
            text = " ".join((body.text or "").split())
            text = hk.no_links(text, md.TITLE_MAX if body.kind == "title" else hk.HOOK_MAX)
            if not text:
                raise HTTPException(422, "Give the text to use.")
            if body.kind == "title":
                title = md.clean_title(text, clip.part or 1, clip.parts or 1)
                if clip.meta:
                    clip.meta = {**clip.meta, "title": title, "edited": True}
                else:
                    note = "This Short has no text yet: the title is kept and used when its text is written."
                sug["chosen_title"] = text
            else:
                current = dict(clip.title_overlay or {})
                base = {k: v for k, v in current.items() if k != "updated_at"} or TitleOverlay().model_dump()
                clip.title_overlay = {**TitleOverlay(**{**base, "text": text, "enabled": True}).model_dump(),
                                      "updated_at": iso(utcnow())}
                sug["chosen_hook"] = text
        else:
            moment = s.get(Moment, clip.moment_id) if clip.moment_id else None
            if moment is None:
                raise HTTPException(409, "This clip has no moment to change.")
            flags = dict(moment.flags or {})
            if body.kind == "edges":
                edges = sug.get("edges") or {}
                if not edges.get("usable"):
                    raise HTTPException(409, edges.get("why") or "There are no usable suggested edges.")
                flags.setdefault("core_before_hooks", [moment.core_start, moment.core_end])
                moment.core_start, moment.core_end = edges["core_start"], edges["core_end"]
                note = "Press Cut again to cut the clips with the new span (no AI is asked)."
            else:
                before = flags.pop("core_before_hooks", None)
                if before is None:
                    raise HTTPException(409, "The span was not changed by a suggestion.")
                moment.core_start, moment.core_end = before
                note = "The span is back as it was. Press Cut again to cut with it."
            moment.flags = flags
            sug["edges_used"] = body.kind == "edges"
        clip.suggestions = sug
        s.commit()
        data = clip_to_dict(clip)
    ctx.bus.publish({"type": "project", "id": project_id})
    return {**data, "note": note}


# ---- 11.3: key words and translated captions -------------------------------------------------------

class KeyWords(BaseModel):
    words: list[str] = Field(default_factory=list, max_length=10)


def _busy(s, project_id: int) -> bool:
    return s.scalars(select(Job).where(Job.project_id == project_id, Job.status.in_(ACTIVE_JOB))).first() is not None


@router.put("/{project_id}/clips/{clip_id}/key-words")
def set_key_words(project_id: int, clip_id: int, body: KeyWords, ctx: AppContext = Depends(get_ctx)) -> dict:
    """The words the owner wants emphasised in this clip's captions. Only words said in the clip are kept;
    the captions are made again (no re-cut, no AI)."""
    from ..captions import clean_key_words

    with ctx.session() as s:
        clip = s.get(Clip, clip_id)
        if clip is None or clip.project_id != project_id:
            raise HTTPException(404, "Clip not found")
        if _busy(s, project_id):
            raise HTTPException(409, "This project is still processing. Wait for it to finish first.")
        said = " ".join(w["w"] for ln in (clip.captions or {}).get("lines") or [] for w in ln.get("words") or [])
        kept = clean_key_words(body.words, said)
        dropped = [w for w in body.words if w.strip() and w.strip().lower().strip(".,!?\"'") not in kept]
        clip.captions = {**(clip.captions or {}), "chosen_key_words": kept}
        s.commit()
    job = ctx.worker.enqueue("caption", project_id=project_id, params={"clip_ids": [clip_id]})
    return {"key_words": kept, "not_said": dropped, "job": job}


class TranslateRequest(BaseModel):
    language: str = Field(min_length=2, max_length=40)
    consent: bool
    clip_ids: list[int] | None = Field(default=None, max_length=30)


@router.post("/{project_id}/translate")
def translate(project_id: int, body: TranslateRequest, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Send the clips' caption lines to the AI for translation, only with the owner's consent. The original
    captions stay; turn on "translated captions" in the caption style to burn the translation in."""
    if body.consent is not True:
        raise HTTPException(422, "Nothing is sent without your consent.")
    with ctx.session() as s:
        if s.get(Project, project_id) is None:
            raise HTTPException(404, "Project not found")
        if _busy(s, project_id):
            raise HTTPException(409, "This project is still processing. Wait for it to finish first.")
        clips = [c for c in s.scalars(select(Clip).where(Clip.project_id == project_id))
                 if (c.captions or {}).get("lines") and (body.clip_ids is None or c.id in body.clip_ids)]
        if not clips:
            raise HTTPException(409, "There are no captions to translate yet.")
    return ctx.worker.enqueue("translate", project_id=project_id,
                              params={"language": " ".join(body.language.split()), "clip_ids": [c.id for c in clips]})


@router.delete("/{project_id}/clips/{clip_id}/translation")
def delete_translation(project_id: int, clip_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.session() as s:
        clip = s.get(Clip, clip_id)
        if clip is None or clip.project_id != project_id:
            raise HTTPException(404, "Clip not found")
        had = "translation" in (clip.captions or {})
        clip.captions = {k: v for k, v in (clip.captions or {}).items() if k != "translation"}
        s.commit()
    return {"deleted": had}
