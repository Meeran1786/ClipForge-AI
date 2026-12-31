"""Sending Shorts to the owner's linked accounts (accounts.py), now or at a chosen time.

* A post exists only because the owner confirmed it: this Short, this text, these accounts, this time. The rights
  and the Shorts checklist are checked when it is made and again right before anything is sent. A Short rendered
  again since then is not sent: that is not the video the owner agreed to.
* An additional YouTube channel gets the video straight away, private and with its publish time; YouTube makes it
  public then, even when this computer is off.
* Instagram, LinkedIn and X have no such thing for apps, and Facebook Pages are treated the same: ClipForge sends the
  video when the time comes, so it has to be running. A post more than LATE_HOURS late is marked missed and waits for the owner.
* Sending happens in small steps that are saved, in a thread of its own, so a long render does not delay a post
  and a restart carries on. The step that makes a post public is never repeated when its outcome is unknown.
"""

from __future__ import annotations

import logging
import re
import threading
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from sqlalchemy import and_, or_, select, update

from . import accounts as acc
from . import schedule
from . import youtube as yt
from .accounts import META_API, AccountError, Refused, SignInNeeded, linkedin_json, meta_json, x_json
from .models import Clip, Project, SocialAccount, SocialPost, iso, utcnow
from .rights import publish_status

log = logging.getLogger("clipforge.posting")

LINKEDIN_API = "https://api.linkedin.com/rest"
LINKEDIN_VERSION = "202611"

LATE_HOURS = 2
RETRY_MINUTES = (1, 2, 5, 10)  # after a dropped connection or a busy platform; then it is given up
# Instagram answers this, and calls it final, when it needs more than about 30 seconds for a file (measured 2026-12-31:
# 14 of 19 uploads). The same file goes through on another try, and some of these uploads finish after all.
IG_SLOW = "request processing failed"
IG_SLOW_SECONDS = 60  # how long such an upload may still finish before the file is sent again
IG_RETRY_MINUTES = (1, 1, 2, 3, 5, 5, 10, 10, 15, 15, 30, 30)  # so Instagram gets more tries: about two hours of them
PROCESSING_MINUTES = 30  # how long a platform may take over a video it has received
LIVE = ("scheduled", "sending", "set", "posted")  # a Short goes to an account once

# The platforms' limits for a video post, kept in one place because they change them.
LIMITS = {
    "instagram": {"text": 2200, "hashtags": 30, "mentions": 20, "seconds": (3, 15 * 60), "bytes": 300_000_000},
    # text: ClipForge's own limit; Facebook's is far higher
    "facebook": {"text": 5000, "seconds": (3, 20 * 60), "bytes": 1_000_000_000},
    "linkedin": {"text": 3000, "seconds": (3, 30 * 60), "bytes": 500_000_000},
    # an account without Premium; text is counted by x_length
    "x": {"text": 280, "seconds": (1, 20 * 60), "bytes": 8_000_000_000},
}
X_PRICE, X_PRICE_WITH_LINK = 0.015, 0.20  # US dollars a post (docs.x.com, checked 2026-12-30)
X_PART = 4 * 1024 * 1024  # X takes parts of up to 8 MB and advises 5 or less
REEL_SECONDS = 90  # the longest video Facebook's Reels API takes; a longer one goes up as a Page video
GRAPH_VIDEO = f"https://graph-video.facebook.com/{acc.META_VERSION}"  # Facebook's host for those uploads


# ---- what may be posted ------------------------------------------------------------------------------


def default_text(clip: Clip) -> str:
    """The Short's title and description as a caption, credit lines included, without #Shorts."""
    meta = clip.meta or {}
    text = "\n\n".join(x for x in ((meta.get("title") or "").strip(), (meta.get("description") or "").strip()) if x)
    return re.sub(r"[ \t]*#shorts\b", "", text, flags=re.I).strip()


# what X turns into a link: a web address, also without https://
_X_LINK = re.compile(r"https?://[^\s]+|(?<![\w@.-])(?:[a-z0-9-]+\.)+(?:com|net|org|info|me|in|io|co|ai|app|dev|tv|gg|uk|us|"
                     r"shop|store|online|site|live|care|education)(?![\w.-]*\w)(?:/[^\s]*)?", re.I)


def x_length(text: str) -> int:
    """The length as X counts it: a link is 23, an emoji or a CJK letter 2 (joined emoji come out a little high)."""
    text = unicodedata.normalize("NFC", text)
    rest = _X_LINK.sub("", text).replace("\ufe0f", "")
    return 23 * len(_X_LINK.findall(text)) + sum(
        1 if n <= 4351 or 8192 <= n <= 8205 or 8208 <= n <= 8223 or 8242 <= n <= 8247 else 2 for n in map(ord, rest))


def x_check(text: str) -> dict[str, Any]:
    links = len(_X_LINK.findall(text))
    return {"length": x_length(text), "limit": LIMITS["x"]["text"], "links": links,
            "price": X_PRICE_WITH_LINK if links else X_PRICE}


def x_text(clip: Clip) -> str:
    """A caption that fits X: title, credits, then the description and hashtags as far as there is room.
    Other links are left out, because X charges far more for a post with one; the owner can add one."""
    blocks = [b.strip() for b in default_text(clip).split("\n\n") if b.strip()]
    title, credits, others = "\n".join(blocks[:1]), [], []
    for block in blocks[1:]:
        lines = block.split("\n")
        credits += [x for x in lines if x.startswith(("Credit: ", "Original video: ", "Music: "))]
        rest = [x for x in lines if not x.startswith(("Credit: ", "Original video: ", "Music: "))
                and not re.match(r".+'s channel: https?://", x)]
        # a sentence that leads to a link makes no sense without it
        rest = [x for line in rest for x in re.split(r"(?<=[.!?])\s+", line) if not _X_LINK.search(x)]
        if rest:
            others.append("\n".join(rest) if rest[0].startswith("#") else " ".join(rest))
    text = "\n\n".join(x for x in (title, "\n".join(credits)) if x)
    for block in sorted(others, key=lambda b: not b.startswith("#")):  # hashtags are the shorter part
        if x_length(f"{text}\n\n{block}") <= LIMITS["x"]["text"]:
            text = f"{text}\n\n{block}" if block.startswith("#") or "\n\n#" not in text \
                else text.replace("\n\n#", f"\n\n{block}\n\n#", 1)
    return text


def text_problem(platform: str, text: str) -> str | None:
    limits = LIMITS.get(platform)
    if not limits:
        return None  # YouTube takes the Short's own title and description, which its checklist checks
    name = acc.PLATFORMS[platform]
    length = x_length(text) if platform == "x" else len(text)
    if length > limits["text"]:
        return f"The text is {length} characters; {name} allows {limits['text']}."
    tags = len(re.findall(r"(?<![\w&])#\w+", text))
    if tags > limits.get("hashtags", tags):
        return f"The text has {tags} hashtags; {name} allows {limits['hashtags']}."
    names = len(re.findall(r"(?<!\w)@\w+", text))
    if names > limits.get("mentions", names):
        return f"The text mentions {names} accounts; {name} allows {limits['mentions']}."
    return None


def file_problem(platform: str, final: dict[str, Any]) -> str | None:
    limits = LIMITS.get(platform)
    if not limits:
        return None
    name, seconds, (low, high) = acc.PLATFORMS[platform], float(final.get("duration") or 0), limits["seconds"]
    if not low <= seconds <= high:
        return f"The Short is {seconds:.0f} s; {name} takes videos of {low} s to {high // 60} minutes."
    if Path(final["file"]).stat().st_size > limits["bytes"]:
        return f"The file is over {name}'s limit of {limits['bytes'] // 1_000_000} MB."
    return None


def blocker(s, project: Project, clip: Clip, platform: str, override: bool) -> str | None:
    """Why this Short may not go to this platform: the same rights, approval and quality rules as YouTube's."""
    from .pipelines import youtube_defaults

    return (yt.publish_blocker(publish_status(project), clip, override, youtube_defaults(s))
            or file_problem(platform, clip.final))


def next_free(s, cfg: dict[str, Any], account_id: int, now: datetime) -> datetime | None:
    """The next of the owner's posting times that this account has nothing at."""
    taken = set(s.scalars(select(SocialPost.due_at).where(SocialPost.account_id == account_id,
                                                          SocialPost.state.in_(LIVE))).all())
    return next((at for at in schedule.slots(cfg, now) if at not in taken), None)


def to_dict(post: SocialPost) -> dict[str, Any]:
    return {"id": post.id, "clip_id": post.clip_id, "project_id": post.project_id, "account_id": post.account_id,
            "platform": post.platform, "platform_name": acc.PLATFORMS.get(post.platform, post.platform),
            "account_name": post.account_name, "state": post.state, "due_at": iso(post.due_at),
            "at_once": bool(post.at_once), "title": post.title, "url": post.url, "note": post.note,
            "posted_at": iso(post.posted_at)}


# ---- sending, one step at a time -----------------------------------------------------------------------


class Unknown(Exception):
    """The request that makes a post public got no clear answer: it may or may not be out."""


class _Send:
    """One post on its way. Each `step` does one piece of work and says whether it is finished."""

    def __init__(self, settings, s, post: SocialPost, account: SocialAccount, clip: Clip, project: Project) -> None:
        self.settings, self.s, self.post, self.account = settings, s, post, account
        self.clip, self.project = clip, project
        self.file = Path(clip.final["file"])
        self.done = dict(post.progress or {})

    def keep(self, **changes: Any) -> None:
        self.done = {**self.done, **changes}
        self.post.progress = self.done
        self.s.commit()

    def token(self) -> str:
        return (acc.load_token(self.settings, self.account.id) or {}).get("access_token") or ""

    def step(self) -> bool:
        http = yt.make_http() if self.post.platform == "youtube" else acc.make_http()
        try:
            return getattr(self, self.post.platform)(http)
        finally:
            http.close()

    def _waited_too_long(self) -> bool:
        return datetime.fromisoformat(self.done["sent"]) < utcnow() - timedelta(minutes=PROCESSING_MINUTES)

    # YouTube: private with a publish time; or private, then public when the owner said "now"

    def youtube(self, http: httpx.Client) -> bool:
        from .pipelines import youtube_defaults

        post, channel = self.post, acc.ChannelSettings(self.settings, self.account.id)
        if not post.external_id:
            if not post.at_once and post.due_at <= utcnow() + timedelta(minutes=5):
                raise Refused("Its publish time passed before it could be uploaded. Post it now or choose a new time.")
            defaults = youtube_defaults(self.s)
            language = (((self.project.analysis or {}).get("transcript") or {}).get("language") or "").split("-")[0]
            body = yt.video_body(self.clip.meta, defaults["category_id"], defaults["made_for_kids"],
                                 None if post.at_once else schedule.to_api(post.due_at), language=language or None)
            self.s.commit()
            video = yt.upload(channel, http, self.file, body, session=self.done.get("session"),
                              on_session=lambda url: self.keep(session=url))
            post.external_id, post.url = video["id"], yt.shorts_url(video["id"])
            self.keep(session=None, kept=(video.get("status") or {}).get("publishAt"))
        unaudited = ("YouTube kept this video private (a Google Cloud project it has not audited). "
                     "Publish it in YouTube Studio.")
        if post.at_once:
            status = yt.set_privacy(channel, http, post.external_id, "public")
            post.state = "posted"
            post.note = None if status.get("privacyStatus") == "public" else unaudited
        else:
            post.state = "set"
            post.note = None if self.done.get("kept") else unaudited
        return True

    # Instagram: a container, the file, Instagram's processing, then publishing the container

    def instagram(self, http: httpx.Client) -> bool:
        auth = {"Authorization": f"Bearer {self.token()}"}
        account = f"{META_API}/{self.account.external_id}"
        if not self.done.get("container"):
            made = meta_json(http.post(f"{account}/media", headers=auth, data={
                "media_type": "REELS", "upload_type": "resumable", "caption": self.post.text,
                "share_to_feed": "true"}))
            self.keep(container=made["id"], upload_to=made.get("uri"))
        container = self.done["container"]
        if not self.done.get("sent"):
            url = self.done.get("upload_to") or f"https://rupload.facebook.com/ig-api-upload/{acc.META_VERSION}/{container}"
            if httpx.URL(url).host != "rupload.facebook.com":
                raise Refused("Instagram gave an upload address that is not its own; nothing was sent.")
            with self.file.open("rb") as fh:
                resp = http.post(url, content=fh, headers={
                    "Authorization": f"OAuth {self.token()}", "offset": "0",
                    "file_size": str(self.file.stat().st_size)})
            answer = acc._json(resp)
            if not answer.get("success"):
                debug = answer.get("debug_info") or {}
                text = debug.get("message") or f"HTTP {resp.status_code}"
                slow = IG_SLOW in text.lower()
                if not slow:
                    self.keep(container=None)  # start again with a new one
                    if debug and not debug.get("retriable"):
                        raise Refused(f"Instagram did not take the video: {text}")
                    raise AccountError(f"Instagram did not take the video: {text}")
                self.keep(slow=True)
            self.keep(sent=utcnow().isoformat())
        state = meta_json(http.get(f"{META_API}/{container}", params={"fields": "status_code,status"}, headers=auth))
        code = state.get("status_code")
        if self.done.get("slow") and code not in ("FINISHED", "PUBLISHED"):
            if code == "IN_PROGRESS" and utcnow() < datetime.fromisoformat(self.done["sent"]) + timedelta(seconds=IG_SLOW_SECONDS):
                return False
            self.keep(container=None, sent=None, slow=None)  # never published, so a new one cannot make a second post
            raise AccountError("Instagram took too long over the video.")
        if code in ("ERROR", "EXPIRED"):
            raise Refused(f"Instagram could not use the video: {state.get('status') or code}")
        if code not in ("FINISHED", "PUBLISHED"):
            if self._waited_too_long():
                raise Refused(f"Instagram was still working on the video after {PROCESSING_MINUTES} minutes.")
            return False
        if self.done.get("slow"):
            self.keep(slow=None)  # it finished: from here on it is never replaced
        if code == "FINISHED":  # a container can be published once, so asking again after a dropped answer is safe
            media = meta_json(http.post(f"{account}/media_publish", headers=auth, data={"creation_id": container}))
            self.post.external_id = media["id"]
        self.post.state = "posted"
        self.s.commit()  # it is out: nothing below may make it look unsent
        if self.post.external_id:
            try:
                self.post.url = meta_json(http.get(f"{META_API}/{self.post.external_id}", headers=auth,
                                                   params={"fields": "permalink"})).get("permalink")
            except (AccountError, httpx.HTTPError):
                pass  # only the link is missing
        return True

    # Facebook Page: the file, publishing it, then Facebook's processing

    def facebook(self, http: httpx.Client) -> bool:
        auth = {"Authorization": f"Bearer {self.token()}"}
        page = self.account.external_id
        if not self.done.get("video"):
            # a dropped upload starts again with a new video; the old one was never published
            if float(self.clip.final.get("duration") or 0) <= REEL_SECONDS:
                self.keep(video=self._facebook_reel(http, auth, page), sent=utcnow().isoformat())
            else:
                video, session = self._facebook_long(http, auth, page)
                self.keep(video=video, session=session, sent=utcnow().isoformat())
        video = self.done["video"]
        if not self.done.get("posting"):
            self.keep(posting=True)  # from here on it is never asked for a second time, only looked at
            words = {"upload_phase": "finish", "title": self.post.title[:255], "description": self.post.text}
            try:
                if self.done.get("session"):
                    resp = http.post(f"{GRAPH_VIDEO}/{page}/videos", headers=auth, data={
                        **words, "upload_session_id": self.done["session"], "published": "true"})
                else:
                    resp = http.post(f"{META_API}/{page}/video_reels", headers=auth, data={
                        **words, "video_id": video, "video_state": "PUBLISHED"})
            except (httpx.ConnectError, httpx.ConnectTimeout):
                self.keep(posting=False)  # it never left this computer
                raise
            except httpx.HTTPError:
                return False  # the answer was lost: the video's status says whether it is out
            if resp.status_code < 500:
                try:
                    meta_json(resp, "Facebook")
                except AccountError:
                    self.keep(posting=False)
                    raise
        data = meta_json(http.get(f"{META_API}/{video}", params={"fields": "status,permalink_url"}, headers=auth),
                         "Facebook")
        state = data.get("status") or {}
        phases = [state.get(f"{p}_phase") or {} for p in ("uploading", "processing", "publishing")]
        if state.get("video_status") in ("error", "expired") or any(p.get("status") == "error" for p in phases):
            raise Refused(f"Facebook could not use the video: {_facebook_error(phases)}")
        if phases[2].get("status") != "complete":
            problem = _facebook_error(phases, "")
            if problem:
                raise Refused(f"Facebook could not use the video: {problem}")
            if self._waited_too_long():
                raise Unknown
            return False
        self.post.external_id, self.post.state = video, "posted"
        link = data.get("permalink_url") or ""
        self.post.url = f"https://www.facebook.com{link}" if link.startswith("/") else link or None
        return True

    def _facebook_reel(self, http: httpx.Client, auth: dict[str, str], page: str) -> str:
        made = meta_json(http.post(f"{META_API}/{page}/video_reels", headers=auth, data={"upload_phase": "start"}),
                         "Facebook")
        url = made.get("upload_url") or f"https://rupload.facebook.com/video-upload/{acc.META_VERSION}/{made['video_id']}"
        if httpx.URL(url).host != "rupload.facebook.com" or httpx.URL(url).scheme != "https":
            raise Refused("Facebook gave an upload address that is not its own; nothing was sent.")
        with self.file.open("rb") as fh:
            resp = http.post(url, content=fh, headers={
                "Authorization": f"OAuth {self.token()}", "offset": "0", "file_size": str(self.file.stat().st_size),
                "Content-Type": "application/octet-stream"})
        answer = acc._json(resp)
        if not answer.get("success"):
            debug = answer.get("debug_info") or {}
            text = f"Facebook did not take the video: {debug.get('message') or f'HTTP {resp.status_code}'}"
            raise Refused(text) if debug and not debug.get("retriable") else AccountError(text)
        return str(made["video_id"])

    def _facebook_long(self, http: httpx.Client, auth: dict[str, str], page: str) -> tuple[str, str]:
        """A video over REEL_SECONDS, sent in the parts Facebook asks for."""
        url = f"{GRAPH_VIDEO}/{page}/videos"
        made = meta_json(http.post(url, headers=auth, data={
            "upload_phase": "start", "file_size": str(self.file.stat().st_size)}), "Facebook")
        session, start, end = str(made["upload_session_id"]), int(made["start_offset"]), int(made["end_offset"])
        with self.file.open("rb") as fh:
            while start < end:
                fh.seek(start)
                part = meta_json(http.post(url, headers=auth, data={
                    "upload_phase": "transfer", "upload_session_id": session, "start_offset": str(start)},
                    files={"video_file_chunk": ("video.mp4", fh.read(end - start), "application/octet-stream")}),
                    "Facebook")
                after = int(part["start_offset"])
                if after <= start:
                    raise AccountError("Facebook did not take a part of the video.")
                start, end = after, int(part["end_offset"])
        return str(made["video_id"]), session

    # LinkedIn: the file in parts, LinkedIn's processing, then the post

    def linkedin(self, http: httpx.Client) -> bool:
        if self.done.get("posting"):
            raise Unknown  # the app stopped while the post was being made
        head = {"Authorization": f"Bearer {self.token()}", "Linkedin-Version": LINKEDIN_VERSION,
                "X-Restli-Protocol-Version": "2.0.0"}
        owner = f"urn:li:person:{self.account.external_id}"
        if not self.done.get("video"):
            start = linkedin_json(http.post(f"{LINKEDIN_API}/videos", params={"action": "initializeUpload"},
                                            headers=head, json={"initializeUploadRequest": {
                                                "owner": owner, "fileSizeBytes": self.file.stat().st_size,
                                                "uploadCaptions": False, "uploadThumbnail": False}}))["value"]
            parts = []
            with self.file.open("rb") as fh:
                for part in start["uploadInstructions"]:
                    fh.seek(part["firstByte"])
                    resp = http.put(part["uploadUrl"], content=fh.read(part["lastByte"] - part["firstByte"] + 1),
                                    headers={"Content-Type": "application/octet-stream"})
                    if resp.status_code >= 400 or not resp.headers.get("etag"):
                        raise AccountError(f"LinkedIn did not take the video (HTTP {resp.status_code}).")
                    parts.append(resp.headers["etag"].strip('"'))
            linkedin_json(http.post(f"{LINKEDIN_API}/videos", params={"action": "finalizeUpload"}, headers=head,
                                    json={"finalizeUploadRequest": {
                                        "video": start["video"], "uploadToken": start.get("uploadToken") or "",
                                        "uploadedPartIds": parts}}))
            self.keep(video=start["video"], sent=utcnow().isoformat())
        video = self.done["video"]
        state = linkedin_json(http.get(f"{LINKEDIN_API}/videos/{quote(video, safe='')}", headers=head)).get("status")
        if state == "PROCESSING_FAILED":
            raise Refused("LinkedIn could not process the video.")
        if state != "AVAILABLE":
            if self._waited_too_long():
                raise Refused(f"LinkedIn was still working on the video after {PROCESSING_MINUTES} minutes.")
            return False
        self.keep(posting=True)
        try:
            resp = http.post(f"{LINKEDIN_API}/posts", headers=head, json={
                "author": owner, "commentary": linkedin_text(self.post.text), "visibility": "PUBLIC",
                "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [],
                                 "thirdPartyDistributionChannels": []},
                "content": {"media": {"title": self.post.title, "id": video}},
                "lifecycleState": "PUBLISHED", "isReshareDisabledByAuthor": False})
        except (httpx.ConnectError, httpx.ConnectTimeout):
            self.keep(posting=False)  # it never left this computer
            raise
        except httpx.HTTPError as exc:
            raise Unknown from exc
        if resp.status_code >= 500:
            raise Unknown
        if resp.status_code >= 400:
            self.keep(posting=False)
        linkedin_json(resp)
        self.post.external_id = resp.headers.get("x-restli-id")
        if self.post.external_id:
            self.post.url = f"https://www.linkedin.com/feed/update/{self.post.external_id}/"
        self.post.state = "posted"
        return True


    # X: the file in parts, X's processing, then the post (which X charges for)

    def x(self, http: httpx.Client) -> bool:
        if self.done.get("posting"):
            raise Unknown  # the app stopped while the post was being made
        head = {"Authorization": f"Bearer {acc.x_access(self.settings, http, self.account.id)}"}
        upload = f"{acc.X_API}/media/upload"
        if not self.done.get("media"):
            media = x_json(http.post(f"{upload}/initialize", headers=head, json={
                "media_type": "video/mp4", "media_category": "tweet_video",
                "total_bytes": self.file.stat().st_size}))["data"]["id"]
            with self.file.open("rb") as fh:
                for n, part in enumerate(iter(lambda: fh.read(X_PART), b"")):
                    x_json(http.post(f"{upload}/{media}/append", headers=head, data={"segment_index": str(n)},
                                     files={"media": ("video.mp4", part, "application/octet-stream")}))
            state = x_json(http.post(f"{upload}/{media}/finalize", headers=head)).get("data") or {}
            self.keep(media=str(media), sent=utcnow().isoformat())
        else:
            state = x_json(http.get(upload, headers=head, params={
                "command": "STATUS", "media_id": self.done["media"]})).get("data") or {}
        work = state.get("processing_info") or {}  # none: nothing left to do
        if work.get("state") == "failed":
            error = work.get("error") or {}
            raise Refused(f"X could not use the video: {error.get('message') or error.get('name') or 'it gave no reason'}")
        if work and work.get("state") != "succeeded":
            if self._waited_too_long():
                raise Refused(f"X was still working on the video after {PROCESSING_MINUTES} minutes.")
            return False
        self.keep(posting=True)
        try:
            resp = http.post(f"{acc.X_API}/tweets", headers=head, json={
                "text": self.post.text, "media": {"media_ids": [self.done["media"]]}})
        except (httpx.ConnectError, httpx.ConnectTimeout):
            self.keep(posting=False)  # it never left this computer
            raise
        except httpx.HTTPError as exc:
            raise Unknown from exc
        if resp.status_code >= 500:
            raise Unknown
        if resp.status_code >= 400:
            self.keep(posting=False)
        made = x_json(resp).get("data") or {}
        if not made.get("id"):
            raise Unknown
        self.post.external_id, self.post.state = str(made["id"]), "posted"
        self.post.url = f"{self.account.url}/status/{made['id']}"
        return True


def _facebook_error(phases: list[dict[str, Any]], otherwise: str = "it gave no reason") -> str:
    for phase in phases:
        errors = phase.get("errors") or phase.get("error") or []
        for err in errors if isinstance(errors, list) else [errors]:
            if isinstance(err, dict) and err.get("message"):
                return str(err["message"])
    return otherwise


def linkedin_text(text: str) -> str:
    """LinkedIn's "little text": reserved characters escaped (an unescaped one cuts the post short), hashtags kept."""
    def escape(t: str) -> str:
        return re.sub(r"([\\|{}@\[\]()<>#*_~])", r"\\\1", t)

    out, at = [], 0
    for m in re.finditer(r"(?<![\w&])#(\w+)", text):
        out += [escape(text[at:m.start()]), "{hashtag|\\#|" + escape(m.group(1)) + "}"]
        at = m.end()
    return "".join([*out, escape(text[at:])])


# ---- the rounds ------------------------------------------------------------------------------------------


def _fail(post: SocialPost, why: str, state: str = "failed") -> None:
    post.state, post.note, post.try_after = state, why[:500], None


def _send(settings, s, post: SocialPost, now: datetime) -> None:
    account = s.get(SocialAccount, post.account_id)
    clip, project = s.get(Clip, post.clip_id), s.get(Project, post.project_id)
    if account is None:
        return _fail(post, "This account is no longer linked.")
    # clip ids can be used again after a re-cut, so the render is what says it is still the same Short
    if clip is None or project is None or clip.project_id != post.project_id or not clip.final \
            or clip.final.get("rendered_at") != post.render:
        return _fail(post, "The Short was cut or rendered again after you scheduled it, so it was not sent. "
                           "Check the new version and schedule it again.")
    why = blocker(s, project, clip, post.platform, bool(post.override)) or acc.why_not_usable(settings, account)
    if why:
        return _fail(post, f"Not sent. {why}")
    post.state, post.note = "sending", None
    s.commit()
    try:
        if _Send(settings, s, post, account, clip, project).step():
            post.posted_at, post.try_after = utcnow(), None
            log.info("Post %d: %s on %s", post.id, post.state, post.platform)
        else:
            post.try_after = None  # looked at again next round
    except Unknown:
        _fail(post, f"{acc.PLATFORMS[post.platform]} did not say whether the post went out. Look at your profile "
                    "before you try again, or it may appear twice.")
    except (SignInNeeded, yt.NotConnected) as exc:
        account.problem = str(exc) if isinstance(exc, SignInNeeded) else "Access has ended. Connect this channel again."
        _fail(post, account.problem)
    except (Refused, yt.Refused) as exc:
        _fail(post, str(exc))
    except (AccountError, yt.YouTubeError, httpx.HTTPError) as exc:
        post.attempts = (post.attempts or 0) + 1
        waits = IG_RETRY_MINUTES if post.platform == "instagram" else RETRY_MINUTES
        if post.attempts > len(waits):
            _fail(post, f"Given up after {post.attempts} tries: {exc}")
        else:
            post.note = f"Trying again: {exc}"[:500]
            post.try_after = now + timedelta(minutes=waits[post.attempts - 1])


def tick(settings, session_factory, bus=None, now: datetime | None = None) -> int:
    """Send what is due. Returns how many posts were worked on."""
    now = now or utcnow()
    due = or_(SocialPost.platform == "youtube", SocialPost.due_at <= now)  # YouTube holds it until its time
    with session_factory() as s:
        ids = s.scalars(select(SocialPost.id).where(
            or_(SocialPost.state == "sending", and_(SocialPost.state == "scheduled", due)),
            or_(SocialPost.try_after.is_(None), SocialPost.try_after <= now)).order_by(SocialPost.due_at)).all()
    for pid in ids:
        with session_factory() as s:
            # taken in one statement, so a post the owner cancels at this moment is either cancelled or sent
            taken = s.execute(update(SocialPost).where(SocialPost.id == pid, SocialPost.state.in_(("scheduled", "sending")))
                              .values(state="sending")).rowcount
            s.commit()
            if not taken:
                continue
            post = s.get(SocialPost, pid)
            try:
                if (post.platform != "youtube" and not post.progress and not post.attempts
                        and now > post.due_at + timedelta(hours=LATE_HOURS)):
                    _fail(post, "ClipForge was not running at the posting time. Post it now or choose a new time.",
                          "missed")
                else:
                    _send(settings, s, post, now)
            except Exception as exc:  # noqa: BLE001 - one bad post must not stop the others
                log.exception("Post %d failed", pid)
                s.rollback()
                post = s.get(SocialPost, pid)
                if post.state == "sending":
                    _fail(post, f"Something went wrong ({type(exc).__name__}). Look at the account before you try "
                                "again: the post may already be there.")
            s.commit()
    if ids and bus:
        bus.publish({"type": "posts"})
    return len(ids)


class PostingWorker:
    """Runs `tick` every few seconds while the app is open."""

    def __init__(self, settings, session_factory, bus, interval: float) -> None:
        self.settings, self.session_factory, self.bus, self.interval = settings, session_factory, bus, interval
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self.interval <= 0 or self._thread:
            return
        self._thread = threading.Thread(target=self._run, name="posting", daemon=True)
        self._thread.start()

    def wake(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=10)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                tick(self.settings, self.session_factory, self.bus)
            except Exception:  # noqa: BLE001 - keep going; the error is logged
                log.exception("Posting round failed")
            self._wake.wait(self.interval)
            self._wake.clear()
