"""The learning loop (Phase 12, Stages 6 and 7): reports, suggestions the owner applies, their history,
"Explain Performance" with consent, strategy and one experiment at a time. Nothing changes by itself."""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import learning as lr
from ..context import AppContext, get_ctx
from ..models import Setting, iso, utcnow
from ..pipelines import WEIGHTS_KEY, active_weights, explain_text, load_weights_for, weights_row_key
from ..schemas import ProjectOptions
from .system import _DEFAULTS_KEY, _rescore_all

router = APIRouter(prefix="/api/learning", tags=["learning"])

Window = Literal["d7", "d28"]
Metric = Literal["views", "averageViewPercentage", "retention3s"]


def _defaults(s) -> dict:
    row = s.get(Setting, _DEFAULTS_KEY)
    try:
        return ProjectOptions(**(row.value if row else {})).model_dump()
    except ValueError:
        return ProjectOptions().model_dump()


def _overview(s, window: str, metric: str) -> dict:
    model, weights = active_weights(s)
    return lr.overview(s, model=model, weights=weights, defaults=_defaults(s), window=window, metric=metric)


@router.get("")
def get_learning(window: Window = "d7", metric: Metric = "views", ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.session() as s:
        out = _overview(s, window, metric)
        s.commit()  # the v2 weights, if they were just made
        return out


class Apply(BaseModel):
    id: str = Field(min_length=6, max_length=40)
    window: Window = "d7"
    metric: Metric = "views"


def _set_weights(s, model: str, weights: dict, settings=None) -> list[int]:
    if model in ("v2", "v3"):
        load_weights_for(s, model)
        row = s.get(Setting, weights_row_key(model))
        row.value = {**row.value, "weights": weights, "edited_at": iso(utcnow())}
    else:
        row = s.get(Setting, WEIGHTS_KEY)
        if row is None:
            s.add(Setting(key=WEIGHTS_KEY, value=weights))
        else:
            row.value = weights
    return _rescore_all(s, model, weights, settings)


def _set_default(s, path: str, value) -> None:
    options = ProjectOptions(**lr.set_default(_defaults(s), path, value)).model_dump()  # validated
    row = s.get(Setting, _DEFAULTS_KEY)
    if row is None:
        s.add(Setting(key=_DEFAULTS_KEY, value=options))
    else:
        row.value = options


@router.post("/apply")
def apply_suggestion(body: Apply, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Apply one suggestion the owner chose. It is worked out again here from the current figures, so only
    a change the evidence still supports can be applied; it is kept in the history with that evidence."""
    changed: list[int] = []
    with ctx.session() as s:
        current = {x["id"]: x for x in _overview(s, body.window, body.metric)["suggestions"]}
        sug = current.get(body.id)
        if sug is None:
            raise HTTPException(409, "That suggestion is no longer supported by the figures. Refresh to see the "
                                     "current ones.")
        if sug["kind"] == "weight":
            changed = _set_weights(s, sug["model"], sug["after"], ctx.settings)
        else:
            _set_default(s, sug["key"], sug["after"])
        entry = lr.add_history(s, {"action": "applied", "suggestion": sug["id"], "kind": sug["kind"],
                                   "model": sug.get("model"), "key": sug["key"], "change": sug["change"],
                                   "before": sug["before"], "after": sug["after"], "evidence": sug["evidence"]})
        s.commit()
    for pid in changed:
        ctx.bus.publish({"type": "project", "id": pid})
    return {"applied": entry, "rescored_projects": len(changed)}


@router.post("/history/{n}/revert")
def revert(n: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Put back what an applied change replaced. The revert is kept in the history too."""
    changed: list[int] = []
    with ctx.session() as s:
        items = lr.history(s)
        entry = next((e for e in items if e.get("n") == n), None)
        if entry is None or entry.get("action") != "applied":
            raise HTTPException(404, "No applied change with that number.")
        if any(e.get("action") == "reverted" and e.get("reverts") == n for e in items):
            raise HTTPException(409, "That change was already reverted.")
        if entry["kind"] == "weight":
            changed = _set_weights(s, entry["model"], entry["before"], ctx.settings)
        else:
            _set_default(s, entry["key"], entry["before"])
        out = lr.add_history(s, {"action": "reverted", "reverts": n, "kind": entry["kind"],
                                 "model": entry.get("model"), "key": entry["key"],
                                 "change": f"Reverted: {entry['change']}", "before": entry["after"],
                                 "after": entry["before"], "evidence": entry["evidence"]})
        s.commit()
    for pid in changed:
        ctx.bus.publish({"type": "project", "id": pid})
    return {"reverted": out}


# ---- Explain Performance ------------------------------------------------------------------------------

@router.get("/explain/preview")
def explain_preview(window: Window = "d7", metric: Metric = "views", ctx: AppContext = Depends(get_ctx)) -> dict:
    """Exactly what "Explain Performance" would send, before anything is sent."""
    with ctx.session() as s:
        payload, text = explain_text(s, window, metric)
    return {"payload": payload, "text": text, "hash": lr.explain_hash(text), "shorts": len(payload["shorts"]),
            "not_sent": "No titles, video ids, project or creator names, links or account details."}


class Explain(BaseModel):
    consent: bool
    hash: str = Field(min_length=64, max_length=64)
    window: Window = "d7"
    metric: Metric = "views"


@router.post("/explain")
def explain(body: Explain, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Send the previewed figures to the AI, only with the owner's consent for this request, and only if
    they are still exactly what was shown."""
    if body.consent is not True:
        raise HTTPException(422, "Nothing is sent without your consent.")
    with ctx.session() as s:
        payload, text = explain_text(s, body.window, body.metric)
    if lr.explain_hash(text) != body.hash:
        raise HTTPException(409, "The figures changed since you saw them. Look at what would be sent again.")
    if not payload["shorts"]:
        raise HTTPException(409, "There are no figures to explain yet.")
    return ctx.worker.enqueue("explain", params={"hash": body.hash, "window": body.window, "metric": body.metric})


@router.delete("/explain")
def delete_explanation(ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.session() as s:
        row = s.get(Setting, lr.EXPLANATION_KEY)
        if row is not None:
            s.delete(row)
        s.commit()
    return {"deleted": row is not None}


# ---- experiments (Stage 7) ----------------------------------------------------------------------------

class Experiment(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    dimension: str
    a: str = Field(min_length=1, max_length=60)
    b: str = Field(min_length=1, max_length=60)
    days: int = Field(default=14, ge=lr.EXPERIMENT_DAYS[0], le=lr.EXPERIMENT_DAYS[1])
    note: str = Field(default="", max_length=500)


@router.post("/experiments")
def start_experiment(body: Experiment, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Record an experiment the owner runs by hand (for example a cold open on alternate Shorts). One at a
    time; ClipForge changes no setting for it."""
    if body.dimension not in lr.DIMENSIONS:
        raise HTTPException(422, f"Unknown choice: {body.dimension}")
    if body.a == body.b:
        raise HTTPException(422, "The two sides must differ.")
    with ctx.session() as s:
        items = lr.experiments(s)
        if lr.active_experiment(items):
            raise HTTPException(409, "One experiment at a time: end the running one first.")
        now = utcnow()
        e = {"id": max((x["id"] for x in items), default=0) + 1, "name": body.name, "dimension": body.dimension,
             "a": body.a, "b": body.b, "note": body.note, "status": "running", "started_at": iso(now),
             "ends_at": iso(now + timedelta(days=body.days)), "days": body.days}
        lr.save_experiments(s, [*items, e])
        s.commit()
    return e


@router.post("/experiments/{eid}/end")
def end_experiment(eid: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    """End it and keep its result as it stands (the Shorts published while it ran)."""
    with ctx.session() as s:
        items = lr.experiments(s)
        e = next((x for x in items if x["id"] == eid), None)
        if e is None:
            raise HTTPException(404, "No such experiment.")
        if e["status"] != "running":
            raise HTTPException(409, "That experiment has already ended.")
        model, _w = active_weights(s)
        ended = {**e, "status": "ended", "ended_at": iso(min(utcnow(), lr._parse(e["ends_at"])))}
        ended["result"] = lr.experiment_result(ended, lr.records(s, None, model))
        lr.save_experiments(s, [ended if x["id"] == eid else x for x in items])
        s.commit()
    return ended
