"""The monetization tracker (Phase 12, Stage 4): how far the channel is from YouTube Partner Program
thresholds, from the figures `analytics.py` stored.

The thresholds are a setting, never hard-wired into the arithmetic: each programme has its source page
and the date it was last checked, and the owner can correct them when YouTube changes them. The
tracker reminds the owner to check them again after `STALE_DAYS`. Figures are YouTube Analytics
estimates of YouTube's own "qualified" counts, and are labelled so. Reaching a threshold does not
mean acceptance: YouTube reviews every channel.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import ChannelStat, Clip, Setting, utcnow

KEY = "ypp_thresholds"
STALE_DAYS = 60
YPP = "https://support.google.com/youtube/answer/72851"
EXPANDED = "https://support.google.com/youtube/answer/13429240"
CHANGES = "https://support.google.com/youtube/answer/12843009"

# Checked on YouTube Help on 2026-12-08 (pages above).
DEFAULTS: dict[str, Any] = {
    "last_checked": "2026-12-08",
    "programs": [
        {"id": "ypp", "group": "entry", "name": "YouTube Partner Program: ad revenue (applying now)",
         "until": "2027-01-31", "subscribers": 1000,
         "paths": [{"metric": "longform_hours", "target": 4000, "days": 365},
                   {"metric": "shorts_views", "target": 10_000_000, "days": 90}],
         "source": YPP},
        {"id": "ypp_2027", "group": "entry", "name": "YouTube Partner Program: new applicants from 1 Feb 2027",
         "from": "2027-02-01", "subscribers": 1000,
         "paths": [{"metric": "longform_hours", "target": 8000, "days": 365},
                   {"metric": "shorts_views", "target": 20_000_000, "days": 90}],
         "source": CHANGES},
        {"id": "expanded", "group": "entry", "name": "Expanded YPP: fan funding and Shopping (eligible countries)",
         "subscribers": 500, "uploads": {"target": 3, "days": 90},
         "paths": [{"metric": "longform_hours", "target": 3000, "days": 365},
                   {"metric": "shorts_views", "target": 3_000_000, "days": 90}],
         "source": EXPANDED},
        {"id": "shorts_pool", "group": "ongoing",
         "name": "Shorts Creator Pool earnings, for channels already in YPP (from 1 Feb 2027)",
         "from": "2027-02-01",
         "paths": [{"metric": "shorts_views", "target": 10_000_000, "days": 90}],
         "note": "Missing it does not remove the channel from YPP or affect other YPP earnings (YouTube Help).",
         "source": CHANGES},
    ],
}

METRIC = {
    "longform_hours": ("longformWatchHours_365d", "Long-form watch hours (Shorts hours do not count)"),
    "shorts_views": ("shortsEngagedViews_90d", "Shorts views, estimated from engaged views"),
}
DISCLAIMER = ("These are estimates from your YouTube Analytics. YouTube counts “qualified” views and hours its own "
              "way, so its figures can differ. Reaching a threshold does not mean acceptance: YouTube reviews every "
              "channel, and other requirements apply (no active strikes, 2-Step Verification, an AdSense account).")


def load(s: Session) -> dict[str, Any]:
    row = s.get(Setting, KEY)
    return dict(row.value) if row and isinstance(row.value, dict) and row.value.get("programs") else dict(DEFAULTS)


def save(s: Session, value: dict[str, Any]) -> None:
    row = s.get(Setting, KEY)
    if row is None:
        s.add(Setting(key=KEY, value=value))
    else:
        row.value = value


def _date(v: str | None) -> date | None:
    try:
        return date.fromisoformat(v) if v else None
    except ValueError:
        return None


def _applies(p: dict[str, Any], today: date) -> str:
    start, end = _date(p.get("from")), _date(p.get("until"))
    if start and today < start:
        return "upcoming"
    if end and today > end:
        return "ended"
    return "current"


def path_progress(current: float | None, source: str, target: float, days: int, label: str) -> dict[str, Any]:
    out: dict[str, Any] = {"label": label, "target": target, "days": days, "current": current, "source": source,
                           "needed_per_day": round(target / days, 1)}
    if current is None:
        out.update(source="unavailable", percent=None, remaining=None, per_day_now=None)
        return out
    out.update(percent=round(min(100.0, 100.0 * current / target), 1) if target else None,
               remaining=max(0, round(target - current, 1)),
               per_day_now=round(current / days, 1), met=current >= target)
    return out


def recent_uploads(s: Session, now: datetime, days: int) -> int:
    n = 0
    for clip in s.scalars(select(Clip).where(Clip.youtube.is_not(None))):
        y = clip.youtube or {}
        at = y.get("published_at") or y.get("publish_at")
        if not y.get("video_id") or not at:
            continue
        try:
            when = datetime.fromisoformat(at.replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError:
            continue
        if now - timedelta(days=days) <= when <= now:
            n += 1
    return n


def tracker(s: Session, now: datetime | None = None) -> dict[str, Any]:
    now = now or utcnow()
    today = now.date()
    cfg = load(s)
    totals = s.scalars(select(ChannelStat).where(ChannelStat.kind == "totals").order_by(ChannelStat.day.desc())).first()
    m = totals.metrics if totals else {}
    src = totals.sources if totals else {}
    subs = m.get("subscriberCount")
    programs = []
    for p in cfg["programs"]:
        item: dict[str, Any] = {k: p.get(k) for k in ("id", "group", "name", "from", "until", "source", "note")}
        item["applies"] = _applies(p, today)
        if p.get("subscribers"):
            item["subscribers"] = path_progress(subs, src.get("subscriberCount", "unavailable"), p["subscribers"], 1,
                                                "Subscribers (YouTube rounds the total)")
            item["subscribers"].pop("needed_per_day")
            item["subscribers"].pop("per_day_now", None)
        if p.get("uploads"):
            u = p["uploads"]
            item["uploads"] = path_progress(float(recent_uploads(s, now, u["days"])), "estimated", u["target"], u["days"],
                                            f"Public uploads in {u['days']} days (only those made through ClipForge)")
            item["uploads"].pop("needed_per_day")
            item["uploads"].pop("per_day_now", None)
        item["paths"] = []
        for path in p.get("paths") or []:
            key, label = METRIC[path["metric"]]
            item["paths"].append(path_progress(m.get(key), src.get(key, "unavailable"), path["target"], path["days"],
                                               f"{label}, last {path['days']} days"))
        programs.append(item)
    checked = _date(cfg.get("last_checked"))
    return {
        "as_of": totals.day if totals else None,
        "last_checked": cfg.get("last_checked"),
        "check_again": checked is None or (today - checked).days > STALE_DAYS,
        "stale_days": STALE_DAYS,
        "sources": sorted({p.get("source") for p in cfg["programs"] if p.get("source")}),
        "programs": programs,
        "disclaimer": DISCLAIMER,
    }
