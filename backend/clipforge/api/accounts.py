"""Linked accounts (any number per platform) and posting Shorts to them, now or later."""

from __future__ import annotations

import secrets
import threading
import time
from datetime import timedelta
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update

from .. import accounts as acc
from .. import posting, schedule
from .. import youtube as yt
from ..context import AppContext, get_ctx
from ..models import Clip, Project, SocialAccount, SocialPost, utcnow
from .youtube import PENDING_SECONDS, _page

router = APIRouter(prefix="/api", tags=["accounts"])

Platform = Literal["youtube", "instagram", "facebook", "linkedin", "x"]
_PENDING: dict[str, tuple[str, str, str, float]] = {}  # state -> (platform, code verifier, redirect uri, when)
_LOCK = threading.Lock()


class Keys(BaseModel):
    client_id: str = Field(min_length=3, max_length=200, pattern=r"^\S+$")
    client_secret: str = Field(min_length=3, max_length=300, pattern=r"^\S+$")


class PostRequest(BaseModel):
    account_ids: list[int] = Field(min_length=1, max_length=100)
    when: Literal["now", "slot", "at"]
    at: str | None = None  # with "at": the chosen time (ISO)
    text: str = Field(default="", max_length=5000)  # for Instagram, Facebook and LinkedIn
    x_text: str | None = Field(default=None, max_length=5000)  # for X, whose limit is far lower; None: the same text
    title: str  # the title the owner saw; must still be the Short's
    confirm: bool = False  # the owner's yes: these accounts, this text, this time, for everyone to see
    override: bool = False  # although a quality check failed


def _port(request: Request, ctx: AppContext) -> int:
    return request.url.port or ctx.settings.port


def _overview(request: Request, ctx: AppContext) -> dict:
    token = yt.load_token(ctx.settings) or {}
    port = _port(request, ctx)
    with ctx.session() as s:
        rows = s.scalars(select(SocialAccount).order_by(SocialAccount.platform, SocialAccount.name)).all()
        linked = [acc.to_dict(ctx.settings, a) for a in rows]
    return {
        "main_channel": token.get("channel") if token.get("refresh_token") else None,
        "accounts": linked,
        "platforms": [{
            "id": p, "name": name, "redirect_uri": acc.redirect_uri(p, port),
            "ready": yt.client_file(ctx.settings).is_file() if p == "youtube"
            else acc.load_keys(ctx.settings, p) is not None,
        } for p, name in acc.PLATFORMS.items()],
    }


@router.get("/accounts")
def overview(request: Request, ctx: AppContext = Depends(get_ctx)) -> dict:
    return _overview(request, ctx)


@router.put("/accounts/keys/{platform}")
def set_keys(platform: Literal["instagram", "linkedin", "x"], body: Keys, request: Request,
             ctx: AppContext = Depends(get_ctx)) -> dict:
    """The ID and secret of the owner's own Meta, LinkedIn or X app. The secret is never sent back."""
    acc.save_keys(ctx.settings, platform, body.client_id, body.client_secret)
    return _overview(request, ctx)


@router.post("/accounts/connect/{platform}")
def connect(platform: Platform, request: Request, ctx: AppContext = Depends(get_ctx)) -> dict:
    """The address of the platform's own sign-in page, for the dashboard to open."""
    redirect = acc.redirect_uri(platform, _port(request, ctx))
    verifier, challenge = yt.pkce_pair()
    state = secrets.token_urlsafe(24)
    try:
        url = acc.sign_in_url(ctx.settings, platform, redirect, state, challenge)
    except (acc.Refused, yt.Refused) as exc:
        raise HTTPException(409, str(exc)) from exc
    with _LOCK:
        now = time.time()
        for k in [k for k, v in _PENDING.items() if now - v[3] > PENDING_SECONDS]:
            del _PENDING[k]
        _PENDING[state] = (platform, verifier, redirect, now)
    return {"url": url}


@router.get("/accounts/callback", response_class=HTMLResponse)
def callback(state: str = "", code: str = "", error: str = "", error_description: str = "",
             ctx: AppContext = Depends(get_ctx)) -> HTMLResponse:
    """Where a platform sends the owner back after they sign in."""
    with _LOCK:
        pending = _PENDING.pop(state, None)
    if pending is None or time.time() - pending[3] > PENDING_SECONDS:
        return _page("Not connected", "This sign-in link has expired or was not started here. Connect again.", False)
    platform, verifier, redirect, _ = pending
    name = acc.PLATFORMS[platform]
    if error or not code:
        return _page("Not connected", f"{name} reported: {error_description or error or 'no code was given'}.", False)
    try:
        found = acc.finish_sign_in(ctx.settings, platform, code, verifier, redirect)
    except (acc.AccountError, yt.YouTubeError) as exc:
        return _page("Not connected", str(exc), False)
    except httpx.HTTPError as exc:
        return _page("Not connected", f"{name} could not be reached ({exc}). Check the internet connection.", False)
    except KeyError:
        return _page("Not connected", f"{name} gave an answer ClipForge does not understand. Connect again.", False)
    with ctx.session() as s:
        names = [a.name for a in acc.save_found(ctx.settings, s, found)]
    ctx.bus.publish({"type": "posts"})
    return _page(f"{name} connected", f"Linked: {', '.join(names)}. Nothing is posted without your confirmation. "
                 "You can close this tab.", True)


@router.delete("/accounts/{account_id}")
def unlink(account_id: int, request: Request, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Forget an account and its token, and cancel what was waiting for it. What is already out stays out."""
    with ctx.session() as s:
        account = s.get(SocialAccount, account_id)
        if account is None:
            raise HTTPException(404, "Account not found")
        if s.scalar(select(SocialPost.id).where(SocialPost.account_id == account_id, SocialPost.state == "sending")):
            raise HTTPException(409, "A Short is being sent to this account right now. Try again in a few minutes.")
        s.execute(update(SocialPost).where(SocialPost.account_id == account_id, SocialPost.state == "scheduled")
                  .values(state="cancelled", note="The account was unlinked."))
        s.delete(account)
        s.commit()
    # the platform is not asked to withdraw access: Google would withdraw it from the main channel too
    acc.token_file(ctx.settings, account_id).unlink(missing_ok=True)
    ctx.bus.publish({"type": "posts"})
    return _overview(request, ctx)


# ---- posts -----------------------------------------------------------------------------------------------


@router.get("/posts")
def list_posts(ctx: AppContext = Depends(get_ctx)) -> list[dict]:
    """Every post that is waiting, went out or went wrong; the ones still to come first."""
    with ctx.session() as s:
        rows = s.scalars(select(SocialPost).where(SocialPost.state != "cancelled")
                         .order_by(SocialPost.due_at.desc()).limit(300)).all()
        made = dict(s.execute(select(Clip.id, Clip.created_at)).all())
        out = []
        for p in rows:
            row = posting.to_dict(p)
            if p.clip_id not in made or made[p.clip_id] > p.created_at:
                row["clip_id"] = None  # the clip was cut again; its number may now be another Short's
            out.append(row)
    return out


@router.get("/projects/{project_id}/clips/{clip_id}/post-text")
def post_text(project_id: int, clip_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.session() as s:
        _project, clip = _find(s, project_id, clip_id)
        return {"text": posting.default_text(clip), "x_text": posting.x_text(clip), "title": (clip.meta or {}).get("title") or ""}


class XText(BaseModel):
    text: str = Field(max_length=5000)


@router.post("/posts/x-check")
def x_check(body: XText) -> dict:
    """How long X counts this text and what X charges for posting it."""
    return posting.x_check(body.text)


def _find(s, project_id: int, clip_id: int) -> tuple[Project, Clip]:
    project, clip = s.get(Project, project_id), s.get(Clip, clip_id)
    if project is None or clip is None or clip.project_id != project_id:
        raise HTTPException(404, "Clip not found")
    return project, clip


@router.post("/projects/{project_id}/clips/{clip_id}/posts")
def make_posts(project_id: int, clip_id: int, body: PostRequest, ctx: AppContext = Depends(get_ctx)) -> list[dict]:
    """Post this Short to the chosen accounts, now or later. Everything is checked first: all of them or none."""
    if not body.confirm:
        raise HTTPException(409, "Posting needs your explicit confirmation for this Short.")
    now = utcnow()
    chosen = None
    if body.when == "at":
        try:
            chosen = schedule._parse(body.at)
        except ValueError:
            chosen = None
        if chosen is None:
            raise HTTPException(422, "That is not a date and time.")
        if chosen < now + timedelta(minutes=schedule.LEAD_MINUTES):
            raise HTTPException(422, f"Choose a time at least {schedule.LEAD_MINUTES} minutes from now, or post now.")
    with ctx.session() as s:
        project, clip = _find(s, project_id, clip_id)
        title = ((clip.meta or {}).get("title") or "").strip()
        if body.title.strip() != title:
            raise HTTPException(409, "The Short's title changed. Reload and confirm again.")
        cfg = schedule.load(s)
        new = []
        for account_id in dict.fromkeys(body.account_ids):
            account = s.get(SocialAccount, account_id)
            if account is None:
                raise HTTPException(404, "Account not found")
            who = f"{acc.PLATFORMS[account.platform]} · {account.name}"
            text = body.x_text if account.platform == "x" and body.x_text is not None else body.text
            why = posting.blocker(s, project, clip, account.platform, body.override) or posting.text_problem(
                account.platform, text)
            if why:
                raise HTTPException(409, f"Not posted to {who}. {why}")
            earlier = s.scalars(select(SocialPost).where(
                SocialPost.clip_id == clip_id, SocialPost.project_id == project_id,
                SocialPost.account_id == account_id, SocialPost.created_at >= clip.created_at,
                SocialPost.state != "cancelled")).all()
            if any(p.state in posting.LIVE for p in earlier):
                raise HTTPException(409, f"This Short is already posted to or waiting for {who}.")
            if any(p.external_id for p in earlier):
                raise HTTPException(409, f"This Short is already on {who} but not public yet. Use “Try again” on it.")
            # X's automation rules: no same or similar post on several accounts of one owner; it suspends for that
            if account.platform == "x" and (any(p.platform == "x" for p in new) or s.scalar(select(SocialPost.id).where(
                    SocialPost.clip_id == clip_id, SocialPost.project_id == project_id, SocialPost.platform == "x",
                    SocialPost.account_id != account_id, SocialPost.created_at >= clip.created_at,
                    SocialPost.state.in_(posting.LIVE)))):
                raise HTTPException(409, f"Not posted to {who}. X does not allow the same video on several of your "
                                         "accounts and may suspend them. Choose one X account for this Short.")
            due = now if body.when == "now" else chosen or posting.next_free(s, cfg, account_id, now)
            if due is None:
                raise HTTPException(409, "No free posting time in the next 30 days. Add posting times.")
            why = acc.why_not_usable(ctx.settings, account, due)
            if why:
                raise HTTPException(409, f"{who}: {why}")
            for p in earlier:
                p.state = "cancelled"  # replaced by this one
            new.append(SocialPost(
                clip_id=clip_id, project_id=project_id, account_id=account_id, platform=account.platform,
                account_name=account.name, due_at=due, at_once=body.when == "now", title=title, text=text,
                render=clip.final.get("rendered_at"), override=body.override, created_at=now))
        s.add_all(new)
        s.commit()
        out = [posting.to_dict(p) for p in new]
    _changed(ctx)
    return out


def _changed(ctx: AppContext) -> None:
    if ctx.posting is not None:
        ctx.posting.wake()
    ctx.bus.publish({"type": "posts"})


@router.post("/posts/{post_id}/retry")
def retry(post_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Send a failed or missed post now (or, for YouTube with its time still ahead, upload it for that time)."""
    now = utcnow()
    with ctx.session() as s:
        post = s.get(SocialPost, post_id)
        if post is None:
            raise HTTPException(404, "Post not found")
        if post.state not in ("failed", "missed"):
            raise HTTPException(409, "This post is not waiting to be tried again.")
        if post.platform != "youtube":
            post.progress = None
        if post.platform != "youtube" or post.due_at < now + timedelta(minutes=schedule.LEAD_MINUTES):
            post.due_at, post.at_once = now, True
        post.state, post.note, post.attempts, post.try_after = "scheduled", None, 0, None
        s.commit()
        out = posting.to_dict(post)
    _changed(ctx)
    return out


@router.delete("/posts/{post_id}")
def cancel(post_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Take a post off the schedule. A video YouTube already holds stays on the channel as private."""
    with ctx.session() as s:
        post = s.get(SocialPost, post_id)
        if post is None:
            raise HTTPException(404, "Post not found")
        if post.state == "set":
            if post.due_at <= utcnow():
                raise HTTPException(409, "Its publish time has passed. Change it in YouTube Studio.")
            http = yt.make_http()
            try:
                yt.set_publish_at(acc.ChannelSettings(ctx.settings, post.account_id), http, post.external_id, None)
            except yt.YouTubeError as exc:
                raise HTTPException(409 if isinstance(exc, yt.Refused) else 502, str(exc)) from exc
            except httpx.HTTPError as exc:
                raise HTTPException(502, f"YouTube could not be reached ({exc}).") from exc
            finally:
                http.close()
        done = s.execute(update(SocialPost).where(
            SocialPost.id == post_id, SocialPost.state.in_(("scheduled", "set", "failed", "missed")))
            .values(state="cancelled")).rowcount
        s.commit()
        if not done:
            raise HTTPException(409, "This post is being sent or is already out.")
        s.refresh(post)
        out = posting.to_dict(post)
    _changed(ctx)
    return out
