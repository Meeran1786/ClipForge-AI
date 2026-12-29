"""Agent Studio's Director API. A3: ask for a plan, read it, apply it; a plan is only a proposal, the clip changes when
the owner applies it, and undo takes it back. A5: a run takes one instruction to a new, finished and checked Short,
which waits for the owner's approval; no existing clip is changed."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from .. import director
from .. import timeline as tlm
from ..context import AppContext, get_ctx
from ..models import Clip, ClipRevision, Job, Moment, Project, TranscriptSegment, iso
from ..cleanup import original_needed
from ..rights import publish_refusal, publish_status
from .edits import _load
from .projects import _busy
from .timeline import OpsBody, _notes, apply_ops

router = APIRouter(prefix="/api/projects", tags=["director"])


class PlanRequest(BaseModel):
    instruction: str = Field(default="", max_length=director.INSTRUCTION_MAX)
    preset: str | None = None


class ApplyRequest(BaseModel):
    job_id: int  # the plan the owner read
    cut_anyway: bool = False


@router.get("/director/presets")
def presets() -> list[dict]:
    return [{"id": k, **v} for k, v in director.PRESETS.items()]


def _may_plan(s, project, body: PlanRequest) -> None:
    if body.preset is not None and body.preset not in director.PRESETS:
        raise HTTPException(422, f"Unknown style; the styles are {', '.join(director.PRESETS)}")
    if not body.instruction.strip() and body.preset is None:
        raise HTTPException(422, "Say what you want, or choose a style.")
    if (refusal := publish_refusal(publish_status(project))) is not None:
        raise HTTPException(403, refusal)
    if _busy(s, project.id):
        raise HTTPException(409, "This project is still processing. Wait for it to finish first.")
    if not any(s.scalars(select(t.id).where(t.project_id == project.id).limit(1)).first()
               for t in (TranscriptSegment, Moment)):
        raise HTTPException(409, "The Director needs the video's transcript or its moments. Analyse the video first.")


@router.post("/{project_id}/clips/{clip_id}/director/plan")
def make_plan(project_id: int, clip_id: int, body: PlanRequest, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Start one plan: one AI request. It changes nothing on the clip."""
    with ctx.session() as s:
        project, _clip = _load(s, project_id, clip_id)
        _may_plan(s, project, body)
    return ctx.worker.enqueue("director", project_id=project_id,
                              params={"clip_id": clip_id, "instruction": body.instruction, "preset": body.preset})


@router.post("/{project_id}/studio/run")
def start_run(project_id: int, body: PlanRequest, ctx: AppContext = Depends(get_ctx)) -> dict:
    """One instruction to a new, finished Short: plan, cut, frame, caption, text, final render and quality checks."""
    with ctx.session() as s:
        project = s.get(Project, project_id)
        if project is None:
            raise HTTPException(404, "Project not found")
        _may_plan(s, project, body)
        if (why := original_needed(project)) is not None:  # before the AI is asked, not after
            raise HTTPException(409, why)
        project.status, project.status_detail = "processing", None
        s.commit()
    job = ctx.worker.enqueue("agent_edit", project_id=project_id,
                             params={"instruction": body.instruction, "preset": body.preset})
    ctx.bus.publish({"type": "project", "id": project_id})
    return job


@router.get("/{project_id}/studio/run")
def latest_run(project_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    """The newest run: its Short, and what each step measured. A figure that was not measured is null."""
    with ctx.session() as s:
        if s.get(Project, project_id) is None:
            raise HTTPException(404, "Project not found")
        job = s.scalars(select(Job).where(Job.project_id == project_id, Job.kind == "agent_edit")
                        .order_by(Job.id.desc()).limit(1)).first()
        if job is None:
            return {"job_id": None}
        steps = []
        for st in job.stages:
            r = st.result or {}
            steps.append({"name": st.name, "label": st.label, "status": st.status, "attempts": st.attempts,
                          **{k: (r.get("measured") or {}).get(k) for k in ("seconds", "peak_mb")},
                          "ai": r.get("usage")})
        ai = [x["ai"] for x in steps if x["ai"]]
        clip = s.get(Clip, (job.params or {}).get("clip_id") or 0)
        plan = _plan_of(job)
        return {
            "job_id": job.id, "status": job.status, "error": job.error, "made_at": iso(job.created_at),
            "instruction": (job.params or {}).get("instruction"), "clip_id": clip.id if clip else None,
            "summary": plan["summary"] if plan else None, "not_possible": plan["not_possible"] if plan else [],
            "notes": plan["notes"] if plan else [], "refused": plan["refused"] if plan else [], "steps": steps,
            "totals": {
                "seconds": round(sum(x["seconds"] or 0 for x in steps), 1),
                "peak_mb": max((x["peak_mb"] for x in steps if x["peak_mb"]), default=None),
                "retries": sum(max((x["attempts"] or 0) - 1, 0) for x in steps),
                "requests": sum(u.get("requests") or 0 for u in ai),
                "input_tokens": sum(u.get("input_tokens") or 0 for u in ai),
                "output_tokens": sum(u.get("output_tokens") or 0 for u in ai)},
        }


def _jobs(s, project_id: int, clip_id: int) -> list[Job]:
    """The jobs that planned this clip: its plans, and the run that made it."""
    rows = s.scalars(select(Job).where(Job.project_id == project_id, Job.kind.in_(("director", "agent_edit")))
                     .order_by(Job.id.desc()))
    return [j for j in rows if (j.params or {}).get("clip_id") == clip_id]


def _doc(stored: dict) -> dict:
    """A stored timeline as it would be written today: one saved before a setting existed has that setting's default."""
    return tlm.Timeline(**stored).model_dump()


def _plan_of(job: Job) -> dict | None:
    return next((st.result for st in job.stages if st.name == "director" and st.result), None)


def _by_hand(s, clip) -> bool:
    """Whether the edit a plan would replace holds the owner's own changes."""
    st = tlm.state(clip.timeline)
    if not st["history"]:
        return bool(clip.edits)
    revs = [s.get(ClipRevision, i) for i in st["history"][: st["pos"] + 1]]
    return any(r is not None and (r.edits or {}).get("by") == "owner" for r in revs)


@router.get("/{project_id}/clips/{clip_id}/director")
def latest_plan(project_id: int, clip_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    """The newest plan for this clip, with whether it still fits the timeline, and what the plans have used."""
    with ctx.session() as s:
        _project, clip = _load(s, project_id, clip_id)
        jobs = _jobs(s, project_id, clip_id)
        plans = [p for j in jobs if (p := _plan_of(j))]
        used = [p.get("usage") or {} for p in plans]
        totals = {"plans": len(plans), "requests": sum(u.get("requests") or 0 for u in used),
                  "input_tokens": sum(u.get("input_tokens") or 0 for u in used),
                  "output_tokens": sum(u.get("output_tokens") or 0 for u in used)}
        if not jobs:
            return {"job_id": None, "status": None, "error": None, "plan": None, "used": totals}
        job, plan = jobs[0], _plan_of(jobs[0])
        planned = job.kind == "agent_edit" and plan is not None  # a run's later steps say nothing about its plan
        out = None
        if plan:
            now = tlm.current(clip.timeline, clip.segments, clip.edits).model_dump()
            out = {**{k: v for k, v in plan.items() if k not in ("base", "timeline")}, "stale": _doc(plan["base"]) != now,
                   "applied": plan["ok"] and _doc(plan["timeline"]) == now, "replaces_your_edits": _by_hand(s, clip)}
            if plan["ok"]:  # settings that would do nothing as the clip is framed now, told before applying
                out["notes"] = [*plan["notes"], *_notes(clip, tlm.Timeline(**plan["timeline"]))]
        return {"job_id": job.id, "status": "done" if planned else job.status, "error": None if planned else job.error, "made_at": iso(job.created_at),
                "plan": out, "used": totals}


@router.post("/{project_id}/clips/{clip_id}/director/apply")
def apply_plan(project_id: int, clip_id: int, body: ApplyRequest, ctx: AppContext = Depends(get_ctx)):
    """Apply the plan the owner read, through the same checks as any other batch. No AI."""
    with ctx.session() as s:
        _project, clip = _load(s, project_id, clip_id)
        job = next((j for j in _jobs(s, project_id, clip_id) if j.id == body.job_id), None)
        plan = _plan_of(job) if job is not None else None
        if not plan:
            raise HTTPException(404, "Plan not found")
        if not plan["ok"]:
            raise HTTPException(422, "This plan cannot be applied: " + "; ".join(r["reason"] for r in plan["refused"]))
        if _doc(plan["base"]) != tlm.current(clip.timeline, clip.segments, clip.edits).model_dump():
            raise HTTPException(409, "The clip has changed since this plan was made. Plan again, or undo that change first.")
        ops = plan["ops"]
    return apply_ops(project_id, clip_id, OpsBody(ops=ops, by="director", cut_anyway=body.cut_anyway), ctx)
