"""Reading how the owner's uploaded Shorts perform, from YouTube Analytics (Phase 12, Stage 2).

* **Separate consent.** It asks for `yt-analytics.readonly` and nothing else, with its own sign-in
  and its own token in the data folder (like Gmail). The owner signs in on Google's page; ClipForge
  never sees the password. The YouTube Analytics API must be on in the owner's Google Cloud project.
* **Off by default.** Nothing is fetched unless the owner has turned collection on
  (`analytics_enabled`) *and* connected. Turning it off stops fetching; "Delete all" removes every
  stored figure. No figure is ever sent to an AI provider from here.
* **Only on request, at most once a day.** A fetch happens when the owner asks; a second request on
  the same day returns the stored figures unless the owner presses Refresh. It runs as a job, so an
  interrupted fetch resumes.
* **Never made up.** Each figure is stored with its source: `actual` (YouTube's number), `estimated`
  (worked out or rounded by YouTube, and labelled so) or `unavailable` (no number was given). A
  missing figure is never stored as zero. "Viewed vs swiped away" is a YouTube Studio figure the API
  does not give: it is always `unavailable`.
"""

from __future__ import annotations

import json
import time
import urllib.parse
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import youtube as yt
from .models import ChannelStat, Clip, Setting, VideoStat, iso, utcnow

SCOPES = ["https://www.googleapis.com/auth/yt-analytics.readonly"]
REPORTS = "https://youtubeanalytics.googleapis.com/v2/reports"
ENABLED_KEY = "analytics_enabled"
STATE_KEY = "analytics_state"

# per video; the optional ones are dropped (and marked unavailable) if YouTube refuses the query with them
VIDEO_METRICS = ["views", "engagedViews", "estimatedMinutesWatched", "averageViewDuration",
                 "averageViewPercentage", "likes", "comments", "shares", "subscribersGained", "subscribersLost"]
DAILY_METRICS = ["views", "engagedViews", "estimatedMinutesWatched", "subscribersGained", "subscribersLost"]
OPTIONAL = {"engagedViews", "shares"}
# figures people ask for that the API does not give; always shown as unavailable, never estimated silently
NOT_IN_API = {"swipedAway": "Viewed vs swiped away is shown only in YouTube Studio; the API does not give it."}
BATCH = 200  # videos per query (the API's limit for the video dimension)
SERIES_DAYS = 90
TOO_NEW_DAYS = 7
RETENTION_SECONDS = 3.0  # "still watching at 3 s": how well the opening holds viewers  # Analytics arrives a day or two late; a younger Short is too new to judge


class AnalyticsError(RuntimeError):
    """Something went wrong talking to YouTube Analytics (worth trying again later)."""


class Refused(AnalyticsError):
    """Will not work until the owner does something."""


class NotConnected(Refused):
    pass


class QuotaReached(AnalyticsError):
    pass


def make_http() -> httpx.Client:
    """The HTTP client for Google. Tests replace this with a stand-in."""
    return httpx.Client(timeout=httpx.Timeout(60.0, connect=20.0), follow_redirects=False)


# ---- the owner's choices -------------------------------------------------------------------------


def is_enabled(s: Session) -> bool:
    row = s.get(Setting, ENABLED_KEY)
    return bool(row and row.value is True)


def set_enabled(s: Session, on: bool) -> None:
    row = s.get(Setting, ENABLED_KEY)
    if row is None:
        s.add(Setting(key=ENABLED_KEY, value=bool(on)))
    else:
        row.value = bool(on)


def load_state(s: Session) -> dict[str, Any]:
    row = s.get(Setting, STATE_KEY)
    return dict(row.value) if row and isinstance(row.value, dict) else {}


def save_state(s: Session, **changes: Any) -> None:
    row = s.get(Setting, STATE_KEY)
    value = {**(row.value if row and isinstance(row.value, dict) else {}), **changes}
    if row is None:
        s.add(Setting(key=STATE_KEY, value=value))
    else:
        row.value = value


# ---- sign-in (own token; the owner's OAuth client from Settings → YouTube channel) ---------------


def token_file(settings) -> Path:
    return settings.data_dir / "analytics" / "token.json"


def load_token(settings) -> dict[str, Any] | None:
    path = token_file(settings)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None


def save_token(settings, token: dict[str, Any]) -> None:
    token_file(settings).parent.mkdir(parents=True, exist_ok=True)
    yt._write_private(token_file(settings), json.dumps(token, indent=2))


def client(settings) -> yt.ClientInfo:
    path = yt.client_file(settings)
    if not path.is_file():
        raise Refused("Add the Google Cloud client file first (Settings → YouTube channel); Analytics uses the same one.")
    try:
        return yt.read_client(path)
    except yt.Refused as exc:
        raise Refused(str(exc)) from exc


def auth_url(info: yt.ClientInfo, redirect_uri: str, state: str, challenge: str) -> str:
    query = {
        "client_id": info.client_id, "redirect_uri": redirect_uri, "response_type": "code",
        "scope": " ".join(SCOPES), "state": state, "access_type": "offline", "prompt": "consent",
        "code_challenge": challenge, "code_challenge_method": "S256",
    }
    return yt.AUTH_URL + "?" + urllib.parse.urlencode(query)


def exchange_code(http: httpx.Client, info: yt.ClientInfo, code: str, verifier: str, redirect_uri: str) -> dict:
    resp = http.post(yt.TOKEN_URL, data={
        "code": code, "client_id": info.client_id, "client_secret": info.client_secret,
        "redirect_uri": redirect_uri, "grant_type": "authorization_code", "code_verifier": verifier,
    })
    if resp.status_code != 200:
        raise Refused(f"Google did not accept the sign-in: {yt._google_error(resp)}")
    data = resp.json()
    if not data.get("refresh_token"):
        raise Refused("Google gave no lasting access. Remove ClipForge's access in your Google account and connect again.")
    if not set(SCOPES) <= set((data.get("scope") or "").split()):
        raise Refused("Access to view your YouTube Analytics was not granted. Connect again and allow it.")
    return {"refresh_token": data["refresh_token"], "access_token": data["access_token"],
            "expires_at": time.time() + float(data.get("expires_in", 3600)), "scope": data.get("scope")}


def access_token(settings, http: httpx.Client) -> str:
    token = load_token(settings)
    if not token or not token.get("refresh_token"):
        raise NotConnected("YouTube Analytics is not connected.")
    if token.get("access_token") and float(token.get("expires_at", 0)) > time.time() + 60:
        return token["access_token"]
    info = client(settings)
    resp = http.post(yt.TOKEN_URL, data={"client_id": info.client_id, "client_secret": info.client_secret,
                                         "refresh_token": token["refresh_token"], "grant_type": "refresh_token"})
    if resp.status_code in (400, 401) and "invalid_grant" in resp.text:
        raise NotConnected("Access to YouTube Analytics was withdrawn or has expired. Connect it again. "
                           "(While the Google Cloud app is in Testing, Google ends access after 7 days.)")
    if resp.status_code != 200:
        raise AnalyticsError(f"Could not renew access to YouTube Analytics: {yt._google_error(resp)}")
    data = resp.json()
    token.update(access_token=data["access_token"], expires_at=time.time() + float(data.get("expires_in", 3600)))
    save_token(settings, token)
    return token["access_token"]


def revoke(settings, http: httpx.Client) -> None:
    token = load_token(settings)
    if token and token.get("refresh_token"):
        try:
            http.post(yt.REVOKE_URL, data={"token": token["refresh_token"]})
        except httpx.HTTPError:
            pass  # forgetting it here is what matters; the owner can also remove access in their Google account
    token_file(settings).unlink(missing_ok=True)


# ---- reading reports -------------------------------------------------------------------------------


def _report(http: httpx.Client, token: str, params: dict[str, str]) -> dict:
    resp = http.get(REPORTS, params={"ids": "channel==MINE", **params}, headers={"Authorization": f"Bearer {token}"})
    if resp.status_code == 200:
        return resp.json()
    reasons = yt._reasons(resp)
    if resp.status_code in (403, 429) and reasons & {"quotaExceeded", "rateLimitExceeded", "userRateLimitExceeded"}:
        raise QuotaReached("YouTube Analytics' daily limit is reached. Try again tomorrow; stored figures are kept.")
    if resp.status_code == 403 and ("has not been used" in resp.text or "SERVICE_DISABLED" in resp.text
                                    or "accessNotConfigured" in reasons):
        raise Refused("The YouTube Analytics API is not on in your Google Cloud project. Turn it on, then try again.")
    if resp.status_code == 401:
        raise NotConnected("YouTube Analytics refused the sign-in. Connect it again.")
    if resp.status_code == 400:
        raise ValueError(yt._google_error(resp))  # a query YouTube will not answer as asked
    raise AnalyticsError(f"YouTube Analytics did not answer: {yt._google_error(resp)}")


def _rows(data: dict) -> list[dict[str, Any]]:
    names = [h.get("name") for h in data.get("columnHeaders") or []]
    return [dict(zip(names, row)) for row in data.get("rows") or []]


def _query(http, token, params: dict[str, str], metrics: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
    """Ask with all metrics; if YouTube refuses the query, ask once more without the optional ones.
    Returns the rows and the metrics that were actually asked for."""
    try:
        return _rows(_report(http, token, {**params, "metrics": ",".join(metrics)})), metrics
    except ValueError:
        fewer = [m for m in metrics if m not in OPTIONAL]
        if fewer == metrics:
            raise AnalyticsError("YouTube Analytics refused the query.") from None
        try:
            return _rows(_report(http, token, {**params, "metrics": ",".join(fewer)})), fewer
        except ValueError as exc:
            raise AnalyticsError(f"YouTube Analytics refused the query: {exc}") from None


def tag(row: dict[str, Any] | None, wanted: list[str], asked: list[str]) -> tuple[dict, dict]:
    """The figures and, for each, where it came from. Absent figures are None and `unavailable`."""
    metrics: dict[str, Any] = {}
    sources: dict[str, str] = {}
    for m in wanted:
        v = (row or {}).get(m) if m in asked else None
        metrics[m] = v
        sources[m] = "actual" if v is not None else "unavailable"
    for m in NOT_IN_API:
        metrics[m], sources[m] = None, "unavailable"
    return metrics, sources


def uploaded_videos(s: Session) -> list[tuple[int, str, str | None]]:
    """(clip id, video id, uploaded at) for every Short ClipForge put on the channel."""
    out = []
    for clip in s.scalars(select(Clip).where(Clip.youtube.is_not(None))):
        y = clip.youtube or {}
        if y.get("video_id"):
            out.append((clip.id, y["video_id"], y.get("uploaded_at")))
    return out


def retention_point(duration: float | None) -> float | None:
    """The elapsedVideoTimeRatio (0.01 to 1.00, in hundredths) at RETENTION_SECONDS into a Short."""
    if not duration or duration <= RETENTION_SECONDS:
        return None
    return round(min(1.0, max(0.01, round(RETENTION_SECONDS / duration, 2))), 2)


def fetch_retention(http, token: str, video_id: str, start: str, today: date, duration: float | None
                    ) -> float | None:
    """The audienceWatchRatio at 3 seconds: the share of the video's views still watching then. It can be
    above 1 for a Short that people replay. One query per video (YouTube allows one video per retention
    query). None when YouTube has no curve for it; quota and sign-in errors are raised as usual."""
    point = retention_point(duration)
    if point is None:
        return None
    try:
        rows = _rows(_report(http, token, {
            "startDate": start, "endDate": today.isoformat(), "dimensions": "elapsedVideoTimeRatio",
            "metrics": "audienceWatchRatio", "filters": f"video=={video_id}"}))
    except (ValueError, Refused, AnalyticsError) as exc:
        if isinstance(exc, (NotConnected, QuotaReached)):
            raise
        return None  # no curve for this video (or the query was refused): the figure stays unavailable
    curve = sorted((float(r["elapsedVideoTimeRatio"]), r.get("audienceWatchRatio")) for r in rows
                   if r.get("elapsedVideoTimeRatio") is not None and isinstance(r.get("audienceWatchRatio"), (int, float)))
    at = [v for x, v in curve if x >= point - 1e-9]
    return round(float(at[0]), 4) if at else None


def fetch_videos(settings, http: httpx.Client, videos: list[tuple[int, str, str | None]], today: date,
                 durations: dict[int, float] | None = None) -> list[dict[str, Any]]:
    """Lifetime figures for each video, a batch at a time. Videos with no data yet are kept, all unavailable.
    With durations, each video that has views also gets its 3-second retention (`retention3s`)."""
    token = access_token(settings, http)
    out = []
    for i in range(0, len(videos), BATCH):
        batch = videos[i:i + BATCH]
        starts = [d[:10] for _c, _v, d in batch if d]
        start = min(starts) if starts else "2005-01-01"
        rows, asked = _query(http, token, {
            "startDate": start, "endDate": today.isoformat(), "dimensions": "video",
            "filters": "video==" + ",".join(v for _c, v, _d in batch),
            "maxResults": str(BATCH), "sort": "-views"}, VIDEO_METRICS)
        by_id = {r.get("video"): r for r in rows}
        for clip_id, video_id, uploaded_at in batch:
            metrics, sources = tag(by_id.get(video_id), VIDEO_METRICS, asked)
            metrics["retention3s"], sources["retention3s"] = None, "unavailable"
            if durations is not None and metrics.get("views"):
                r = fetch_retention(http, token, video_id, (uploaded_at or start)[:10], today,
                                    durations.get(clip_id))
                if r is not None:
                    metrics["retention3s"], sources["retention3s"] = r, "actual"
            out.append({"clip_id": clip_id, "video_id": video_id, "uploaded_at": uploaded_at,
                        "metrics": metrics, "sources": sources})
    return out


def fetch_channel(settings, http: httpx.Client, today: date) -> dict[str, Any]:
    """The daily series for the last 90 days, and channel totals."""
    token = access_token(settings, http)
    start = (today - timedelta(days=SERIES_DAYS)).isoformat()
    rows, asked = _query(http, token, {"startDate": start, "endDate": today.isoformat(), "dimensions": "day",
                                       "sort": "day"}, DAILY_METRICS)
    days = []
    for r in rows:
        metrics, sources = tag(r, DAILY_METRICS, asked)
        for m in NOT_IN_API:
            metrics.pop(m), sources.pop(m)
        days.append({"day": r.get("day"), "metrics": metrics, "sources": sources})
    totals, tsrc = _channel_totals(settings, http, today)
    return {"days": days, "totals": totals, "totals_sources": tsrc}


def _channel_totals(settings, http, today: date) -> tuple[dict, dict]:
    """Subscribers from the YouTube connection (rounded by YouTube, so `estimated`); exact gains and
    losses over 28 days from Analytics. Without the YouTube connection the total is unavailable."""
    token = access_token(settings, http)
    rows, asked = _query(http, token, {"startDate": (today - timedelta(days=28)).isoformat(),
                                       "endDate": today.isoformat()},
                         ["subscribersGained", "subscribersLost", "views", "estimatedMinutesWatched"])
    metrics, sources = tag(rows[0] if rows else None,
                           ["subscribersGained", "subscribersLost", "views", "estimatedMinutesWatched"], asked)
    for m in NOT_IN_API:
        metrics.pop(m), sources.pop(m)
    metrics = {f"{k}_28d": v for k, v in metrics.items()}
    sources = {f"{k}_28d": v for k, v in sources.items()}
    metrics["subscriberCount"], sources["subscriberCount"] = None, "unavailable"
    by_type = _by_content_type(http, token, today)
    metrics.update(by_type[0])
    sources.update(by_type[1])
    metrics["subscriberCount_why"] = subscriber_total(settings, http, metrics, sources)
    return metrics, sources


def subscriber_total(settings, http, metrics: dict, sources: dict) -> str | None:
    """Fill in the subscriber total from the YouTube (upload) connection, or say why it is missing."""
    try:
        yt_token = yt.access_token(settings, http)
    except yt.YouTubeError:
        return ("The subscriber total comes through your YouTube channel connection, which is not connected or "
                "has expired. Connect it again in Settings → YouTube channel.")
    except httpx.HTTPError:
        return "Google did not answer when asked for the subscriber total. Try Refresh later."
    try:
        resp = http.get(f"{yt.API}/channels", params={"part": "statistics", "mine": "true"},
                        headers={"Authorization": f"Bearer {yt_token}"})
        items = resp.json().get("items") if resp.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return "Google did not answer when asked for the subscriber total. Try Refresh later."
    if resp.status_code != 200:
        return f"YouTube refused the subscriber total: {yt._google_error(resp)}"
    if not items:
        return "The signed-in Google account has no YouTube channel."
    stats = items[0].get("statistics") or {}
    if stats.get("hiddenSubscriberCount") or stats.get("subscriberCount") is None:
        return "Your channel hides its subscriber count, so YouTube does not give it out."
    metrics["subscriberCount"] = int(stats["subscriberCount"])
    sources["subscriberCount"] = "estimated"  # YouTube rounds it to three significant figures
    return None


def _by_content_type(http, token: str, today: date) -> tuple[dict, dict]:
    """The figures the Partner Program counts, split by YouTube's `creatorContentType`:
    * long-form watch hours over 365 days (Shorts hours do not count towards YPP);
    * Shorts views and engaged views over 90 days.
    YouTube's "qualified" views and hours are its own count, which the API does not give: these are
    labelled `estimated`. If YouTube will not split the figures, they are `unavailable`."""
    names = ["longformWatchHours_365d", "shortsViews_90d", "shortsEngagedViews_90d"]
    metrics: dict[str, Any] = {k: None for k in names}
    sources: dict[str, str] = {k: "unavailable" for k in names}
    try:
        year, asked_y = _query(http, token, {"startDate": (today - timedelta(days=365)).isoformat(),
                                             "endDate": today.isoformat(), "dimensions": "creatorContentType"},
                               ["estimatedMinutesWatched"])
        quarter, asked_q = _query(http, token, {"startDate": (today - timedelta(days=90)).isoformat(),
                                                "endDate": today.isoformat(), "dimensions": "creatorContentType"},
                                  ["views", "engagedViews"])
    except AnalyticsError:
        return metrics, sources
    long_minutes = [r.get("estimatedMinutesWatched") for r in year
                    if str(r.get("creatorContentType", "")).upper() not in ("SHORTS", "")]
    if year:
        metrics["longformWatchHours_365d"] = round(sum(m or 0 for m in long_minutes) / 60, 1)
        sources["longformWatchHours_365d"] = "estimated"
    shorts = next((r for r in quarter if str(r.get("creatorContentType", "")).upper() == "SHORTS"), None)
    if quarter:
        for key, m in (("shortsViews_90d", "views"), ("shortsEngagedViews_90d", "engagedViews")):
            if m in asked_q:
                # rows for other types but none for Shorts: YouTube counted no Shorts views (a real 0)
                metrics[key] = shorts.get(m) if shorts else 0
                sources[key] = "estimated"
    return metrics, sources


# ---- storing ---------------------------------------------------------------------------------------


def store_videos(s: Session, items: list[dict[str, Any]], day: str) -> int:
    for it in items:
        row = s.scalars(select(VideoStat).where(VideoStat.video_id == it["video_id"], VideoStat.day == day)).first()
        if row is None:
            row = VideoStat(video_id=it["video_id"], day=day)
            s.add(row)
        row.clip_id, row.metrics, row.sources, row.fetched_at = it["clip_id"], it["metrics"], it["sources"], utcnow()
    return len(items)


def store_channel(s: Session, data: dict[str, Any], day: str) -> int:
    for d in data["days"]:
        row = s.scalars(select(ChannelStat).where(ChannelStat.kind == "day", ChannelStat.day == d["day"])).first()
        if row is None:
            row = ChannelStat(kind="day", day=d["day"])
            s.add(row)
        row.metrics, row.sources, row.fetched_at = d["metrics"], d["sources"], utcnow()
    row = s.scalars(select(ChannelStat).where(ChannelStat.kind == "totals", ChannelStat.day == day)).first()
    if row is None:
        row = ChannelStat(kind="totals", day=day)
        s.add(row)
    row.metrics, row.sources, row.fetched_at = data["totals"], data["totals_sources"], utcnow()
    return len(data["days"])


def delete_all(s: Session) -> dict[str, int]:
    """Remove every stored figure and the fetch record. The consent (token) is left to Disconnect."""
    v = s.execute(delete(VideoStat)).rowcount
    c = s.execute(delete(ChannelStat)).rowcount
    row = s.get(Setting, STATE_KEY)
    if row is not None:
        s.delete(row)
    return {"video_stats": v or 0, "channel_stats": c or 0}


# ---- why a fetch may not run -------------------------------------------------------------------------


def fetch_blocker(settings, s: Session) -> str | None:
    if not is_enabled(s):
        return "Analytics collection is off. Turn it on first; nothing is fetched while it is off."
    if not (load_token(settings) or {}).get("refresh_token"):
        return "YouTube Analytics is not connected. Connect it first (you sign in on Google's own page)."
    return None


def fetched_today(s: Session, today: date) -> bool:
    last = load_state(s).get("last_fetch")
    return bool(last) and last[:10] == today.isoformat()


# ---- what the dashboard reads ---------------------------------------------------------------------------


def _age_days(uploaded_at: str | None, now: datetime) -> float | None:
    if not uploaded_at:
        return None
    try:
        at = datetime.fromisoformat(uploaded_at.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None
    return (now - at).total_seconds() / 86400


def summary(settings, s: Session) -> dict[str, Any]:
    now = utcnow()
    uploads = {vid: (cid, up) for cid, vid, up in uploaded_videos(s)}
    latest: dict[str, VideoStat] = {}
    for row in s.scalars(select(VideoStat).order_by(VideoStat.day)):
        latest[row.video_id] = row
    videos = []
    for vid, row in latest.items():
        uploaded_at = uploads.get(vid, (None, None))[1]
        age = _age_days(uploaded_at, now)
        videos.append({"clip_id": row.clip_id, "video_id": vid, "day": row.day, "fetched_at": iso(row.fetched_at),
                       "metrics": row.metrics, "sources": row.sources, "uploaded_at": uploaded_at,
                       "too_new": age is not None and age < TOO_NEW_DAYS})
    series = [{"day": r.day, "metrics": r.metrics, "sources": r.sources}
              for r in s.scalars(select(ChannelStat).where(ChannelStat.kind == "day").order_by(ChannelStat.day))]
    totals = s.scalars(select(ChannelStat).where(ChannelStat.kind == "totals").order_by(ChannelStat.day.desc())).first()
    token = load_token(settings) or {}
    return {
        "enabled": is_enabled(s),
        "connected": bool(token.get("refresh_token")),
        "connected_at": token.get("connected_at"),
        "state": load_state(s),
        "uploaded": len(uploads),
        "videos": videos,
        "series": series,
        "totals": ({"day": totals.day, "metrics": totals.metrics, "sources": totals.sources} if totals else None),
        "not_in_api": NOT_IN_API,
        "too_new_days": TOO_NEW_DAYS,
    }


# ---- the "analytics" job: two stages, so an interrupted fetch resumes where it stopped ----------------


def _check_allowed(ctx) -> None:
    with ctx.session() as s:
        why = fetch_blocker(ctx.settings, s)
    if why:
        raise Refused(why)


def stage_videos(ctx) -> dict:
    _check_allowed(ctx)
    today = utcnow().date()
    with ctx.session() as s:
        videos = uploaded_videos(s)
        durations = {}
        for clip in s.scalars(select(Clip).where(Clip.id.in_([c for c, _v, _d in videos]))):
            d = (clip.final or {}).get("duration") or clip.duration
            if d:
                durations[clip.id] = float(d)
    if not videos:
        ctx.report(1.0, "No Shorts uploaded by ClipForge yet")
        return {"videos": 0}
    http = make_http()
    try:
        items = fetch_videos(ctx.settings, http, videos, today, durations)
    finally:
        http.close()
    with ctx.session() as s:
        _check_allowed(ctx)  # turned off while fetching: keep nothing
        n = store_videos(s, items, today.isoformat())
        s.commit()
    ctx.report(1.0, f"Figures for {n} Short(s)")
    return {"videos": n}


def stage_channel(ctx) -> dict:
    _check_allowed(ctx)
    today = utcnow().date()
    http = make_http()
    try:
        data = fetch_channel(ctx.settings, http, today)
    finally:
        http.close()
    with ctx.session() as s:
        _check_allowed(ctx)
        n = store_channel(s, data, today.isoformat())
        save_state(s, last_fetch=iso(utcnow()), last_error=None)
        s.commit()
    ctx.report(1.0, f"{n} day(s) of channel figures")
    return {"days": n}


def job_finished(s: Session, job) -> None:
    if job.status == "failed":
        save_state(s, last_error=job.error or "The fetch failed.", last_error_at=iso(utcnow()))
