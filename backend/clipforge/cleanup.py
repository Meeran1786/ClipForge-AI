"""Freeing disk space: a project's original video, and the finished file of a Short that has been posted.

* The owner can delete either by hand. Deleting them automatically is off until the owner turns it on (Settings).
* Automatic: an original goes 24 hours after its project's Shorts are finished, and a Short's file 24 hours after
  the Short is live everywhere it was sent. The hours are counted from when ClipForge, running, sees that state,
  so the dashboard has always shown the deletion time, with a download button, for a day before anything goes.
* Only files ClipForge made or downloaded are touched: a video the owner added from their own disk, and exported
  copies, are never deleted. What was posted, its text, checks and figures stay in the database.
* A Short is never rendered from the small preview copy because its original was deleted: `original_needed`.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import func, select

from . import youtube as yt
from .jobs.engine import ACTIVE_JOB
from .models import Clip, Job, Project, Setting, SocialPost, iso, utcnow

log = logging.getLogger("clipforge.cleanup")

KEY = "cleanup"
HOURS = 24
DEFAULTS = {"originals": False, "shorts": False}
ASK_EVERY = timedelta(hours=1)  # how often YouTube is asked about a video that is not known to be public yet

_asked: dict[tuple[str, str], datetime] = {}  # (question, video id) -> when YouTube was last asked


class Blocked(Exception):
    """This file must not be deleted now; the message says why."""


# ---- the setting ---------------------------------------------------------------------------------------


def load(s) -> dict[str, bool]:
    row = s.get(Setting, KEY)
    stored = row.value if row and isinstance(row.value, dict) else {}
    return {k: bool(stored.get(k, v)) for k, v in DEFAULTS.items()}


def save(s, values: dict[str, bool]) -> dict[str, bool]:
    cfg = {**load(s), **{k: bool(v) for k, v in values.items() if k in DEFAULTS}}
    row = s.get(Setting, KEY)
    if row is None:
        s.add(Setting(key=KEY, value=cfg))
    else:
        row.value = cfg
    if not cfg["originals"]:
        for project in s.scalars(select(Project).where(Project.original.is_not(None))):
            _unmark_original(project)
    if not cfg["shorts"]:
        for clip in s.scalars(select(Clip).where(Clip.cleanup.is_not(None))):
            _unmark_short(clip)
    s.commit()
    return cfg


def _remove_at(mark: dict[str, Any] | None) -> str | None:
    since = (mark or {}).get("since")
    return iso(_time(since) + timedelta(hours=HOURS)) if since else None


def _time(value: str) -> datetime:
    from .schedule import _parse

    return _parse(value)


def _busy(s, project_id: int) -> bool:
    return bool(s.scalar(select(func.count(Job.id)).where(Job.project_id == project_id, Job.status.in_(ACTIVE_JOB))))


# ---- original videos -----------------------------------------------------------------------------------


def original_file(settings, project: Project) -> Path | None:
    """The original, when it is there and is ClipForge's own download."""
    if not project.source_path:
        return None
    path = Path(project.source_path)
    if path.is_file() and path.resolve().is_relative_to(settings.project_dir(project.id).resolve()):
        return path
    return None


def original_needed(project: Project) -> str | None:
    """Why a finished Short cannot be rendered: the original was deleted, and the preview copy is too soft."""
    if (project.original or {}).get("removed_at") and not Path(project.source_path or "").is_file():
        return ("The original video was deleted to save space, and a finished Short needs it. "
                "Open the project and choose “Download original again” first.")
    return None


def _unmark_original(project: Project) -> None:
    if (project.original or {}).get("since"):
        project.original = None


def _unfinished(clips: list[Clip]) -> str | None:
    """Work on a project's approved Shorts that still needs the original."""
    waiting = changed = 0
    for c in clips:
        if c.review != "approved":
            continue
        final = c.final or {}
        if not final or not (Path(final.get("file") or "").is_file() or short_removed(c)):
            waiting += 1
        elif any(((x or {}).get("updated_at") or "") > (final.get("rendered_at") or "")
                 for x in (c.story, c.title_overlay)):
            changed += 1
    if waiting:
        return f"{waiting} approved Short(s) are not rendered yet. Render them, or take back the approval."
    if changed:
        return f"{changed} approved Short(s) changed since they were rendered. Render them again first."
    return None


def original_blocker(s, project: Project) -> str | None:
    if _busy(s, project.id):
        return "This project is still processing. Wait for it to finish first."
    return _unfinished(list(s.scalars(select(Clip).where(Clip.project_id == project.id))))


def _finished(s, project: Project) -> bool:
    """Automatic deletion waits for at least one finished Short, and for everything approved to be finished."""
    clips = list(s.scalars(select(Clip).where(Clip.project_id == project.id)))
    return (project.status == "ready" and any(c.review == "approved" and c.final for c in clips)
            and not _busy(s, project.id) and _unfinished(clips) is None)


def original_status(settings, s, project: Project) -> dict[str, Any]:
    path = original_file(settings, project)
    mark = project.original or {}
    removed = bool(mark.get("removed_at")) and path is None
    return {"project_id": project.id, "title": project.title, "bytes": path.stat().st_size if path else 0,
            "exists": path is not None, "removed_at": mark.get("removed_at") if removed else None,
            "freed": mark.get("bytes") if removed else None, "remove_at": _remove_at(mark) if path else None,
            "blocker": original_blocker(s, project) if path else None}


def remove_original(settings, s, project: Project, by: str) -> int:
    """Delete the original. Returns the bytes freed; raises Blocked with the reason when it must stay."""
    path = original_file(settings, project)
    if path is None:
        raise Blocked("There is no downloaded original to delete. A video you added from your own disk is never deleted.")
    size = path.stat().st_size
    project.original = {"removed_at": iso(utcnow()), "bytes": size, "by": by}
    s.flush()  # holds the database's write lock, so no job can be queued between the check and the deletion
    why = original_blocker(s, project)
    if why:
        s.rollback()
        raise Blocked(why)
    _delete(s, path)
    log.info("Original of project %d deleted (%s): %.1f GB", project.id, by, size / 1024**3)
    return size


def _delete(s, path: Path) -> None:
    try:
        path.unlink()
    except OSError as exc:
        s.rollback()
        raise Blocked(f"The file could not be deleted ({exc.strerror or exc}).") from exc
    s.commit()


# ---- posted Shorts ---------------------------------------------------------------------------------------


def _mark(clip: Clip) -> dict[str, Any]:
    """The clip's clean-up record, when it is about the render it has now."""
    mark = clip.cleanup or {}
    return mark if clip.final and mark.get("render") == clip.final.get("rendered_at") else {}


def short_removed(clip: Clip) -> bool:
    return bool(_mark(clip).get("removed_at"))


def short_view(clip: Clip) -> dict[str, Any] | None:
    mark = _mark(clip)
    if not mark:
        return None
    return {"remove_at": _remove_at(mark), "removed_at": mark.get("removed_at")}


def _unmark_short(clip: Clip) -> None:
    if (clip.cleanup or {}).get("since"):
        clip.cleanup = None


def _posts(s, clip: Clip) -> list[SocialPost]:
    return list(s.scalars(select(SocialPost).where(
        SocialPost.clip_id == clip.id, SocialPost.project_id == clip.project_id,
        SocialPost.created_at >= clip.created_at, SocialPost.state != "cancelled")))


def short_blocker(s, clip: Clip) -> str | None:
    """Why a Short's file may not be deleted by hand: something still has to be sent from it."""
    if _busy(s, clip.project_id):
        return "This project is still processing. Wait for it to finish first."
    video = clip.youtube or {}
    if not video.get("video_id") and (video.get("publish_at") or video.get("state") in ("scheduled", "uploading")):
        return "This Short is waiting to be uploaded to YouTube. Take it off the schedule first."
    if any(p.state in ("scheduled", "sending", "failed", "missed") for p in _posts(s, clip)):
        return "This Short still has to go to a linked account, or a post of it failed. Send or cancel that post first."
    return None


def _to_confirm(settings, s, clip: Clip, now: datetime) -> list[tuple[Any, str, datetime | None]] | None:
    """The YouTube videos that must be public for this Short to count as posted, each with whose channel it is on
    and when it was due. None: it is not posted everywhere yet, or was not posted at all."""
    from . import schedule
    from .accounts import ChannelSettings

    if clip.review != "approved" or short_blocker(s, clip):
        return None
    video, posts, out = clip.youtube or {}, _posts(s, clip), []
    if video.get("video_id"):
        due = _time(video["publish_at"]) if video.get("publish_at") else None
        if due and due > now:
            return None
        out.append((settings, video["video_id"], due))
    else:
        cfg = schedule.load(s)
        if cfg["enabled"] and cfg["auto"] and not video.get("unscheduled"):
            return None  # the automatic schedule may still pick it for the main channel
    for p in posts:
        if p.state == "set" and p.due_at <= now or p.state == "posted" and p.platform == "youtube":
            out.append((ChannelSettings(settings, p.account_id), p.external_id, p.due_at))
        elif p.state != "posted":
            return None  # YouTube is still holding it for its time
    return out if out or posts else None


def _public(question: str, videos: list[tuple[Any, str, datetime | None]], now: datetime) -> bool | None:
    """Whether YouTube says every one of these is public. None: not known now, ask again later."""
    for channel, video_id, due in videos:
        key = (question, video_id)
        last = _asked.get(key)
        if last and now - last < ASK_EVERY and not (due and last < due):
            return None
        _asked[key] = now
        http = yt.make_http()
        try:
            item = yt.video_status(channel, http, video_id)
        except (yt.YouTubeError, httpx.HTTPError) as exc:
            log.info("Could not ask YouTube about %s: %s", video_id, exc)
            return None
        finally:
            http.close()
        if ((item or {}).get("status") or {}).get("privacyStatus") != "public":
            return False
    return True


def remove_short(s, clip: Clip, by: str) -> int:
    """Delete a Short's finished file. Its small preview, text, checks and figures stay."""
    path = Path((clip.final or {}).get("file") or "")
    if not path.is_file():
        raise Blocked("This Short has no finished file to delete.")
    size = path.stat().st_size
    clip.cleanup = {"render": clip.final.get("rendered_at"), "removed_at": iso(utcnow()), "bytes": size, "by": by}
    s.flush()  # as in remove_original
    why = short_blocker(s, clip)
    if why:
        s.rollback()
        raise Blocked(why)
    _delete(s, path)
    log.info("Finished file of Short %d deleted (%s)", clip.id, by)
    return size


# ---- the rounds --------------------------------------------------------------------------------------------


def _round_original(settings, s, project: Project, now: datetime) -> bool:
    if original_file(settings, project) is None or not _finished(s, project):
        changed = bool((project.original or {}).get("since"))
        _unmark_original(project)
        s.commit()
        return changed
    since = (project.original or {}).get("since")
    last_job = s.scalar(select(func.max(Job.updated_at)).where(Job.project_id == project.id))
    if not since or (last_job and last_job > _time(since)):  # worked on since: the day starts again
        project.original = {"since": iso(now)}
        s.commit()
        return True
    if now < _time(since) + timedelta(hours=HOURS):
        return False
    remove_original(settings, s, project, "auto")
    return True


def _round_short(settings, session_factory, clip_id: int, now: datetime) -> bool:
    with session_factory() as s:
        clip = s.get(Clip, clip_id)
        if clip is None or not Path((clip.final or {}).get("file") or "").is_file():
            return False
        since = _mark(clip).get("since")
        due = bool(since) and now >= _time(since) + timedelta(hours=HOURS)
        videos = _to_confirm(settings, s, clip, now)
        if videos is None:
            _unmark_short(clip)
            s.commit()
            return bool(since)
        if since and not due:
            return False
    # no session is open while YouTube is asked
    public = _public("delete" if due else "posted", videos, now)
    if public is None or (public is False and not since):
        return False
    with session_factory() as s:
        clip = s.get(Clip, clip_id)
        if clip is None or not clip.final:
            return False
        if public is False:
            _unmark_short(clip)  # taken down or made private since
        elif not due:
            clip.cleanup = {"render": clip.final.get("rendered_at"), "since": iso(now)}
        elif _mark(clip).get("since") == since:
            remove_short(s, clip, "auto")
        s.commit()
    return True


def tick(settings, session_factory, bus=None, now: datetime | None = None) -> int:
    """One automatic round. Returns how many projects changed."""
    now = now or utcnow()
    with session_factory() as s:
        cfg = load(s)
        projects = s.scalars(select(Project.id).where(Project.source_path.is_not(None))).all() if cfg["originals"] else []
        clips = s.execute(select(Clip.id, Clip.project_id).where(Clip.final.is_not(None))).all() if cfg["shorts"] else []
    changed = set()
    for pid in projects:
        with session_factory() as s:
            project = s.get(Project, pid)
            try:
                if project is not None and _round_original(settings, s, project, now):
                    changed.add(pid)
            except Blocked as exc:
                log.warning("Original of project %d kept: %s", pid, exc)
    for clip_id, pid in clips:
        try:
            if _round_short(settings, session_factory, clip_id, now):
                changed.add(pid)
        except Blocked as exc:
            log.warning("Finished file of Short %d kept: %s", clip_id, exc)
    if bus:
        for pid in changed:
            bus.publish({"type": "project", "id": pid})
    return len(changed)
