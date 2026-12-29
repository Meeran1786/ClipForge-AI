"""The Performance page's figures (Phase 12, Stage 3), worked out from what is already stored.

Nothing here asks YouTube or an AI: it reads the clips and the figures `analytics.py` stored. Every
number goes out with a source tag: `actual` (YouTube's figure, or a sum or average of YouTube's
figures, with how many Shorts it covers), `estimated` (worked out or rounded, and labelled so) or
`unavailable` (no figure). A Short younger than `analytics.TOO_NEW_DAYS` is marked "too new" and left
out of best and worst.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import analytics as an
from .models import Clip, Project, VideoStat, utcnow


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def public_since(y: dict[str, Any], now: datetime) -> datetime | None:
    """When the Short became public, as far as ClipForge knows; None while it is private or scheduled."""
    if y.get("privacy") == "public" or y.get("published_at"):
        return _parse(y.get("published_at")) or _parse(y.get("publish_at")) or _parse(y.get("uploaded_at"))
    at = _parse(y.get("publish_at"))
    if at and at <= now and y.get("state") != "removed":
        return at  # YouTube made it public at the scheduled time
    return None


def figure(value: Any, source: str, n: int | None = None, of: int | None = None, note: str | None = None) -> dict:
    out = {"value": value, "source": source if value is not None else "unavailable"}
    if n is not None:
        out["n"], out["of"] = n, of
    if note:
        out["note"] = note
    return out


def _sum(rows: list[dict], key: str) -> dict:
    vals = [r["metrics"].get(key) for r in rows if r["sources"].get(key) == "actual"]
    return figure(sum(vals) if vals else None, "actual", len(vals), len(rows))


def _mean(rows: list[dict], key: str, note: str | None = None) -> dict:
    vals = [r["metrics"].get(key) for r in rows if r["sources"].get(key) == "actual"]
    return figure(round(sum(vals) / len(vals), 2) if vals else None, "actual", len(vals), len(rows), note)


def _percent(f: dict) -> dict:
    if f.get("value") is not None:
        f["value"] = round(f["value"] * 100, 1)
    return f


def latest_stats(s: Session) -> dict[str, VideoStat]:
    latest: dict[str, VideoStat] = {}
    for row in s.scalars(select(VideoStat).order_by(VideoStat.day)):
        latest[row.video_id] = row
    return latest


def shorts(s: Session, now: datetime | None = None) -> list[dict[str, Any]]:
    """Every Short on the channel with its latest figures (if any)."""
    now = now or utcnow()
    stats = latest_stats(s)
    out = []
    for clip, project in s.execute(select(Clip, Project).join(Project, Project.id == Clip.project_id)
                                   .where(Clip.youtube.is_not(None))).all():
        y = clip.youtube or {}
        vid = y.get("video_id")
        if not vid:
            continue
        since = public_since(y, now)
        uploaded = _parse(y.get("uploaded_at"))
        age_from = since or uploaded
        age = (now - age_from).total_seconds() / 86400 if age_from else None
        row = stats.get(vid)
        metrics = dict(row.metrics) if row else {}
        sources = dict(row.sources) if row else {}
        views = metrics.get("views") if sources.get("views") == "actual" else None
        per_day = None
        if views is not None and since is not None:
            per_day = figure(round(views / max(1.0, (now - since).total_seconds() / 86400), 1), "actual",
                             note="Views ÷ days since it went public")
        out.append({
            "clip_id": clip.id, "project_id": project.id, "project": project.title,
            "title": (clip.meta or {}).get("title") or y.get("title") or f"Short {clip.id}",
            "video_id": vid, "url": y.get("url"), "category": clip.category, "score": clip.score,
            "status": "public" if since else ("scheduled" if y.get("publish_at") else (y.get("privacy") or "private")),
            "public_since": since.isoformat() if since else None,
            "age_days": round(age, 1) if age is not None else None,
            "too_new": age is not None and age < an.TOO_NEW_DAYS,
            "fetched": row.day if row else None,
            "metrics": metrics, "sources": sources,
            "views_per_day": per_day or figure(None, "unavailable"),
        })
    return out


def overview(settings, s: Session, now: datetime | None = None) -> dict[str, Any]:
    now = now or utcnow()
    clips = s.scalars(select(Clip)).all()
    items = shorts(s, now)
    with_data = [i for i in items if i["fetched"]]
    counts = {
        "generated": len(clips),
        "approved": sum(1 for c in clips if c.review == "approved"),
        "uploaded": len(items),
        "scheduled": sum(1 for i in items if i["status"] == "scheduled"),
        "public": sum(1 for i in items if i["status"] == "public"),
    }
    cards = {
        "views": _sum(with_data, "views"),
        "engagedViews": _sum(with_data, "engagedViews"),
        "subscribersGained": _sum(with_data, "subscribersGained"),
        "likes": _sum(with_data, "likes"),
        "comments": _sum(with_data, "comments"),
        "averageViews": _mean(with_data, "views", "Average views per Short"),
        "averageViewPercentage": _mean(with_data, "averageViewPercentage", "Average of each Short's figure"),
        "averageViewDuration": _mean(with_data, "averageViewDuration", "Seconds; average of each Short's figure"),
        "retention3s": _percent(_mean(with_data, "retention3s", "Share of viewers still watching 3 seconds in, "
                                       "average of each Short's figure; above 100% means the opening was replayed")),
        "swipedAway": figure(None, "unavailable", note=an.NOT_IN_API["swipedAway"]),
    }
    ranked = [i for i in items if not i["too_new"] and i["views_per_day"]["value"] is not None]
    ranked.sort(key=lambda i: i["views_per_day"]["value"], reverse=True)
    summary = an.summary(settings, s)
    return {
        "analytics": {k: summary[k] for k in ("enabled", "connected", "state")},
        "counts": counts,
        "cards": cards,
        "shorts": items,
        "best": ranked[:5],
        "worst": list(reversed(ranked[-5:])) if len(ranked) > 5 else [],
        "ranked": len(ranked),
        "series": summary["series"],
        "totals": summary["totals"],
        "too_new_days": an.TOO_NEW_DAYS,
        "has_data": bool(with_data or summary["series"]),
    }


# ---- the daily view (Phase 12, Stage 4) ------------------------------------------------------------

DAILY_TARGET_KEY = "daily_target"
DEFAULT_DAILY_TARGET = 3  # a target the owner sets, never a quota: nothing is made or posted to meet it


def daily_target(s: Session) -> int:
    from .models import Setting

    row = s.get(Setting, DAILY_TARGET_KEY)
    try:
        return max(0, min(10, int(row.value))) if row is not None else DEFAULT_DAILY_TARGET
    except (TypeError, ValueError):
        return DEFAULT_DAILY_TARGET


def daily(s: Session, now: datetime | None = None, *, limit: int = 8) -> dict[str, Any]:
    """What to look at today: unused candidates, clips waiting for review, Shorts ready to upload,
    what is scheduled, and recent results. It only lists; it starts nothing."""
    from datetime import timedelta

    from pathlib import Path

    from . import schedule as schedule_mod
    from .models import Moment, iso

    now = now or utcnow()
    used = {m for (m,) in s.execute(select(Clip.moment_id).where(Clip.moment_id.is_not(None)))}
    candidates = []
    for m, p in s.execute(select(Moment, Project).join(Project, Project.id == Moment.project_id)
                          .order_by(Moment.score.desc(), Moment.id)).all():
        if m.id in used:
            continue
        candidates.append({"moment_id": m.id, "project_id": p.id, "project": p.title, "score": m.score,
                           "category": m.category, "start": m.start, "end": m.end, "reason": m.reason,
                           "excerpt": (m.excerpt or "")[:160]})
        if len(candidates) >= limit:
            break

    review, ready = [], []
    for c, p in s.execute(select(Clip, Project).join(Project, Project.id == Clip.project_id)
                          .order_by(Clip.score.desc().nullslast(), Clip.id)).all():
        row = {"clip_id": c.id, "project_id": p.id, "project": p.title, "score": c.score, "category": c.category,
               "title": (c.meta or {}).get("title"), "duration": c.duration}
        on_channel = bool((c.youtube or {}).get("video_id"))
        if c.review == "pending" and not on_channel:
            review.append(row)
        elif c.review == "approved" and not on_channel and (c.final or {}).get("file") \
                and Path(c.final["file"]).is_file():
            ready.append({**row, "quality": ((c.final or {}).get("qc") or {}).get("score")})

    scheduled = [r for r in schedule_mod.upcoming(s, now) if not r["past"]]
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    posted_today = 0
    for c in s.scalars(select(Clip).where(Clip.youtube.is_not(None))):
        y = c.youtube or {}
        at = _parse(y.get("published_at")) or _parse(y.get("publish_at")) or _parse(y.get("uploaded_at"))
        if y.get("video_id") and at and today_start <= at < today_start + timedelta(days=1):
            posted_today += 1
    recent = [x for x in shorts(s, now) if x["public_since"] and x["age_days"] is not None and x["age_days"] <= 14]
    recent.sort(key=lambda x: x["public_since"], reverse=True)
    target = daily_target(s)
    return {
        "date": now.date().isoformat(),
        "target": {"per_day": target, "today": posted_today,  # Shorts going public today (published, or scheduled for today)
                   "note": "A target you set, not a quota: ClipForge never makes or posts anything to meet it."},
        "candidates": candidates,
        "review": review[:limit], "review_total": len(review),
        "ready": ready[:limit], "ready_total": len(ready),
        "scheduled": scheduled[:limit],
        "recent": recent[:limit],
        "generated_at": iso(now),
    }
