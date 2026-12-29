"""YouTube Analytics: the owner's consent, collection on/off, fetching, reading and deleting (Phase 12)."""

from __future__ import annotations

import secrets
import threading
import time

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from .. import analytics as an
from .. import youtube as yt
from ..context import AppContext, get_ctx
from ..jobs.engine import ACTIVE_JOB
from ..models import Job, iso, utcnow
from .youtube import _page

router = APIRouter(prefix="/api/analytics", tags=["analytics"])

_PENDING: dict[str, tuple[str, str, float]] = {}
_LOCK = threading.Lock()
PENDING_SECONDS = 15 * 60


class Collection(BaseModel):
    enabled: bool


class FetchRequest(BaseModel):
    refresh: bool = False


@router.get("/summary")
def get_summary(ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.session() as s:
        return an.summary(ctx.settings, s)


@router.put("/collection")
def set_collection(body: Collection, ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.session() as s:
        an.set_enabled(s, body.enabled)
        s.commit()
        return an.summary(ctx.settings, s)


@router.post("/connect")
def connect(request: Request, ctx: AppContext = Depends(get_ctx)) -> dict:
    """The address of Google's sign-in page, where the owner gives (or refuses) read access to Analytics."""
    try:
        info = an.client(ctx.settings)
    except an.Refused as exc:
        raise HTTPException(409, str(exc)) from exc
    port = request.url.port or ctx.settings.port
    redirect = f"http://127.0.0.1:{port}/api/analytics/callback"
    verifier, challenge = yt.pkce_pair()
    state = secrets.token_urlsafe(24)
    with _LOCK:
        now = time.time()
        for k in [k for k, v in _PENDING.items() if now - v[2] > PENDING_SECONDS]:
            del _PENDING[k]
        _PENDING[state] = (verifier, redirect, now)
    return {"url": an.auth_url(info, redirect, state, challenge)}


@router.get("/callback", response_class=HTMLResponse)
def callback(state: str = "", code: str = "", error: str = "", ctx: AppContext = Depends(get_ctx)) -> HTMLResponse:
    with _LOCK:
        pending = _PENDING.pop(state, None)
    if pending is None or time.time() - pending[2] > PENDING_SECONDS:
        return _page("Analytics not connected", "This sign-in link has expired or was not started here. Connect again.",
                     False)
    if error or not code:
        return _page("Analytics not connected", f"Google reported: {error or 'no code was given'}.", False)
    verifier, redirect, _ = pending
    http = an.make_http()
    try:
        token = an.exchange_code(http, an.client(ctx.settings), code, verifier, redirect)
        token["connected_at"] = iso(utcnow())
        an.save_token(ctx.settings, token)
    except an.AnalyticsError as exc:
        return _page("Analytics not connected", str(exc), False)
    except httpx.HTTPError as exc:
        return _page("Analytics not connected", f"Google could not be reached ({exc}).", False)
    finally:
        http.close()
    ctx.bus.publish({"type": "analytics"})
    return _page("Analytics connected", "ClipForge can now read your channel's YouTube Analytics. Figures are "
                 "fetched only while collection is on, and only when you ask.", True)


@router.post("/disconnect")
def disconnect(ctx: AppContext = Depends(get_ctx)) -> dict:
    http = an.make_http()
    try:
        an.revoke(ctx.settings, http)
    finally:
        http.close()
    with ctx.session() as s:
        return an.summary(ctx.settings, s)


@router.post("/fetch")
def fetch(body: FetchRequest | None = None, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Fetch figures now, as a job. Once a day at most: a second request the same day returns the stored
    figures, unless `refresh` is set (the owner pressed Refresh)."""
    refresh = bool(body and body.refresh)
    with ctx.session() as s:
        why = an.fetch_blocker(ctx.settings, s)
        if why:
            raise HTTPException(409, why)
        running = s.scalars(select(Job).where(Job.kind == "analytics", Job.status.in_(ACTIVE_JOB))).first()
        if running is not None:
            return {"cached": False, "job_id": running.id}
        if not refresh and an.fetched_today(s, utcnow().date()):
            return {"cached": True, "job_id": None}
    job = ctx.worker.enqueue("analytics")
    return {"cached": False, "job_id": job["id"]}


@router.delete("")
def delete_all(ctx: AppContext = Depends(get_ctx)) -> dict:
    """Delete every stored figure. Collection and the connection are left as they are."""
    with ctx.session() as s:
        removed = an.delete_all(s)
        s.commit()
        return {"deleted": removed, **an.summary(ctx.settings, s)}


@router.get("/performance")
def performance(ctx: AppContext = Depends(get_ctx)) -> dict:
    """Everything the Performance page shows, from stored figures only (no request to YouTube)."""
    from .. import performance as perf

    with ctx.session() as s:
        return perf.overview(ctx.settings, s)


# ---- monetization tracker -------------------------------------------------------------------------


class Path(BaseModel):
    metric: str
    target: float
    days: int


class Program(BaseModel):
    id: str
    group: str
    name: str
    subscribers: int | None = None
    uploads: dict | None = None
    paths: list[Path] = []
    source: str
    note: str | None = None
    model_config = ConfigDict(populate_by_name=True)
    # dates as YYYY-MM-DD; `from` is a Python keyword, so the field has another name
    starts: str | None = Field(default=None, alias="from")
    until: str | None = None


class Thresholds(BaseModel):
    last_checked: str
    programs: list[Program]


@router.get("/monetization")
def monetization(ctx: AppContext = Depends(get_ctx)) -> dict:
    from .. import monetization as mon

    with ctx.session() as s:
        return mon.tracker(s)


@router.get("/monetization/thresholds")
def get_thresholds(ctx: AppContext = Depends(get_ctx)) -> dict:
    from .. import monetization as mon

    with ctx.session() as s:
        return mon.load(s)


@router.put("/monetization/thresholds")
def put_thresholds(body: Thresholds, ctx: AppContext = Depends(get_ctx)) -> dict:
    """The owner corrects the thresholds after checking YouTube's pages (each needs its source link)."""
    from datetime import date

    from .. import monetization as mon

    try:
        date.fromisoformat(body.last_checked)
    except ValueError as exc:
        raise HTTPException(422, "last_checked must be a date (YYYY-MM-DD)") from exc
    programs = []
    for p in body.programs:
        if not p.source.startswith("https://"):
            raise HTTPException(422, f"{p.name}: give the https link of the page the figures come from")
        for path in p.paths:
            if path.metric not in mon.METRIC or path.target <= 0 or path.days <= 0:
                raise HTTPException(422, f"{p.name}: unknown figure or a target or period that is not positive")
        for d in (p.starts, p.until):
            if d:
                try:
                    date.fromisoformat(d)
                except ValueError as exc:
                    raise HTTPException(422, f"{p.name}: dates must be YYYY-MM-DD") from exc
        programs.append({**p.model_dump(exclude_none=True, by_alias=True),
                         "paths": [x.model_dump() for x in p.paths]})
    with ctx.session() as s:
        mon.save(s, {"last_checked": body.last_checked, "programs": programs})
        s.commit()
        return mon.tracker(s)


@router.delete("/monetization/thresholds")
def reset_thresholds(ctx: AppContext = Depends(get_ctx)) -> dict:
    """Back to the thresholds ClipForge shipped with (checked 2026-12-08)."""
    from .. import monetization as mon
    from ..models import Setting

    with ctx.session() as s:
        row = s.get(Setting, mon.KEY)
        if row is not None:
            s.delete(row)
        s.commit()
        return mon.tracker(s)


# ---- the daily view ---------------------------------------------------------------------------------


class DailyTarget(BaseModel):
    per_day: int = Field(ge=0, le=10)


@router.get("/daily")
def daily(ctx: AppContext = Depends(get_ctx)) -> dict:
    from .. import performance as perf

    with ctx.session() as s:
        return perf.daily(s)


@router.put("/daily/target")
def set_daily_target(body: DailyTarget, ctx: AppContext = Depends(get_ctx)) -> dict:
    from .. import performance as perf
    from ..models import Setting

    with ctx.session() as s:
        row = s.get(Setting, perf.DAILY_TARGET_KEY)
        if row is None:
            s.add(Setting(key=perf.DAILY_TARGET_KEY, value=body.per_day))
        else:
            row.value = body.per_day
        s.commit()
        return perf.daily(s)
