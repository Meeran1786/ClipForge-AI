"""Linking the owner's social accounts: any number of YouTube channels, Instagram accounts, Facebook Pages,
LinkedIn profiles and X accounts.

* Every sign-in happens on the platform's own page in the owner's browser. ClipForge never sees a password; it
  gets a one-time code at /api/accounts/callback and swaps it for a token kept in the data folder.
* The owner uses their own developer app for each platform: the Google Cloud client from Settings for YouTube,
  one Meta app for Instagram and Facebook Pages, a LinkedIn app for LinkedIn, an X app for X. No service in between, so no limit on accounts.
* The main YouTube channel (youtube.py, Settings) stays as it was. Channels linked here are additional ones.
* Instagram needs a business or creator account connected to a Facebook Page: only that sign-in lets a video be
  sent from this computer (the other one makes Instagram fetch it from a public web address). One sign-in links
  every Instagram account the owner ticks.
* Facebook Pages (never personal profiles: Meta has no way to post to those) are linked by a sign-in of their own,
  so that a Meta app without the Page permission can still connect Instagram.
* X charges the owner's X app for every post (credits bought in its developer console). Its sign-in lasts two hours
  and is renewed with a key that works once, so each new key is saved before anything else happens.
"""

from __future__ import annotations

import json
import os
import time
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select

from . import youtube as yt
from .models import SocialAccount, iso, utcnow

PLATFORMS = {"youtube": "YouTube", "instagram": "Instagram", "facebook": "Facebook Page", "linkedin": "LinkedIn",
             "x": "X"}

META_VERSION = "v27.0"
META_DIALOG = f"https://www.facebook.com/{META_VERSION}/dialog/oauth"
META_API = f"https://graph.facebook.com/{META_VERSION}"
# business_management: without it /me/accounts leaves out, silently, every Page that belongs to a business portfolio
# (Graph API v17 changelog, "User Accounts")
META_SCOPES = ["instagram_basic", "instagram_content_publish", "pages_show_list", "pages_read_engagement",
               "business_management"]
PAGE_SCOPES = ["pages_show_list", "pages_read_engagement", "pages_manage_posts", "business_management"]

LINKEDIN_AUTH = "https://www.linkedin.com/oauth/v2/authorization"
LINKEDIN_TOKEN = "https://www.linkedin.com/oauth/v2/accessToken"
LINKEDIN_USER = "https://api.linkedin.com/v2/userinfo"
LINKEDIN_SCOPES = ["openid", "profile", "w_member_social"]

X_AUTH = "https://x.com/i/oauth2/authorize"
X_API = "https://api.x.com/2"
X_SCOPES = ["tweet.read", "tweet.write", "users.read", "media.write", "offline.access"]


class AccountError(RuntimeError):
    """Something went wrong talking to a platform (worth trying again)."""


class Refused(AccountError):
    """Trying again cannot help until something changes."""


class SignInNeeded(Refused):
    """The platform no longer accepts this account's sign-in."""


def make_http() -> httpx.Client:
    """The HTTP client for Meta (Instagram and Facebook), LinkedIn and X. Tests replace this with a stand-in."""
    return httpx.Client(timeout=httpx.Timeout(120.0, connect=20.0), follow_redirects=False)


# ---- the owner's developer apps and the tokens (files in the data folder) -------------------------


@dataclass
class AppKeys:
    client_id: str
    client_secret: str


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    yt._write_private(path, json.dumps(data, indent=2))
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass  # a file system without permissions


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _keys_file(settings) -> Path:
    return settings.accounts_dir / "apps.json"


def load_keys(settings, platform: str) -> AppKeys | None:
    platform = "instagram" if platform == "facebook" else platform  # one Meta app for both
    row = _read(_keys_file(settings)).get(platform) or {}
    return AppKeys(row["client_id"], row["client_secret"]) if row.get("client_id") and row.get("client_secret") else None


def save_keys(settings, platform: str, client_id: str, client_secret: str) -> None:
    data = _read(_keys_file(settings))
    data[platform] = {"client_id": client_id, "client_secret": client_secret}
    _write(_keys_file(settings), data)


def token_file(settings, account_id: int) -> Path:
    return settings.accounts_dir / f"{int(account_id)}.json"


def load_token(settings, account_id: int) -> dict[str, Any] | None:
    return _read(token_file(settings, account_id)) or None


def save_token(settings, account_id: int, token: dict[str, Any]) -> None:
    _write(token_file(settings, account_id), token)


class ChannelSettings:
    """Settings for one additional YouTube channel: youtube.py works on its token instead of the main one."""

    def __init__(self, settings, account_id: int) -> None:
        self.youtube_dir = settings.youtube_dir  # the same Google Cloud client
        self.youtube_token = token_file(settings, account_id)


# ---- signing in ------------------------------------------------------------------------------------


@dataclass
class Found:
    """An account a sign-in gave access to."""

    platform: str
    external_id: str
    name: str
    url: str | None
    token: dict[str, Any]
    expires_at: datetime | None = None


def redirect_uri(platform: str, port: int) -> str:
    # Google's desktop clients take any port on 127.0.0.1; the others are told this exact address (X refuses "localhost")
    host = "127.0.0.1" if platform in ("youtube", "x") else "localhost"
    return f"http://{host}:{port}/api/accounts/callback"


def sign_in_url(settings, platform: str, redirect: str, state: str, challenge: str) -> str:
    if platform == "youtube":
        client = yt.read_client(yt.client_file(settings))
        # let the owner choose which Google account and channel, instead of going on as the last one
        return yt.auth_url(client, redirect, state, challenge, prompt="select_account consent")
    keys = _keys(settings, platform)
    query = {"client_id": keys.client_id, "redirect_uri": redirect, "response_type": "code", "state": state}
    if platform in ("instagram", "facebook"):
        scopes = META_SCOPES if platform == "instagram" else PAGE_SCOPES
        return META_DIALOG + "?" + urllib.parse.urlencode({
            **query, "scope": ",".join(scopes), "auth_type": "rerequest"})  # ask again for what was declined
    if platform == "x":
        return X_AUTH + "?" + urllib.parse.urlencode({
            **query, "scope": " ".join(X_SCOPES), "code_challenge": challenge, "code_challenge_method": "S256"},
            quote_via=urllib.parse.quote)
    return LINKEDIN_AUTH + "?" + urllib.parse.urlencode({**query, "scope": " ".join(LINKEDIN_SCOPES)})


def _keys(settings, platform: str) -> AppKeys:
    keys = load_keys(settings, platform)
    if keys is None:
        app = {"linkedin": "LinkedIn", "x": "X"}.get(platform, "Meta")
        raise Refused(f"Add your {app} app's ID and secret first.")
    return keys


def finish_sign_in(settings, platform: str, code: str, verifier: str, redirect: str) -> list[Found]:
    """Swap the one-time code for lasting access, and say which accounts it covers."""
    http = yt.make_http() if platform == "youtube" else make_http()
    try:
        if platform == "youtube":
            return [_youtube(settings, http, code, verifier, redirect)]
        keys = _keys(settings, platform)
        if platform == "linkedin":
            return [_linkedin(http, keys, code, redirect)]
        if platform == "x":
            return [_x(http, keys, code, verifier, redirect)]
        return (_instagram if platform == "instagram" else _facebook)(http, keys, code, redirect)
    finally:
        http.close()


def _youtube(settings, http: httpx.Client, code: str, verifier: str, redirect: str) -> Found:
    client = yt.read_client(yt.client_file(settings))
    token = yt.exchange_code(http, client, code, verifier, redirect)
    channel = yt.fetch_channel(http, token["access_token"])
    main = (yt.load_token(settings) or {}).get("channel") or {}
    if main.get("id") == channel["id"]:
        raise Refused(f"“{channel['title']}” is already your main channel. To add another one, connect again and "
                      "choose a different Google account or channel.")
    return Found("youtube", channel["id"], channel["title"], channel["url"], {**token, "channel": channel})


def _meta_pages(http: httpx.Client, keys: AppKeys, code: str, redirect: str,
                fields: str) -> tuple[str, list[dict[str, Any]]]:
    """The lasting sign-in and every Page the owner ticked, each with its own token."""
    app = {"client_id": keys.client_id, "client_secret": keys.client_secret}
    short = meta_json(http.get(f"{META_API}/oauth/access_token",
                               params={**app, "redirect_uri": redirect, "code": code}))
    long = meta_json(http.get(f"{META_API}/oauth/access_token", params={
        **app, "grant_type": "fb_exchange_token", "fb_exchange_token": short["access_token"]}))
    pages, after = [], None
    for _ in range(20):  # pages of 100
        params = {"fields": f"id,name,access_token,{fields}", "limit": 100}
        if after:
            params["after"] = after
        data = meta_json(http.get(f"{META_API}/me/accounts", params=params,
                                  headers={"Authorization": f"Bearer {long['access_token']}"}))
        pages += data.get("data") or []
        paging = data.get("paging") or {}
        after = (paging.get("cursors") or {}).get("after") if paging.get("next") else None
        if not after:
            break
    return long["access_token"], pages


def _instagram(http: httpx.Client, keys: AppKeys, code: str, redirect: str) -> list[Found]:
    token, pages = _meta_pages(http, keys, code, redirect, "instagram_business_account{id,username}")
    found, bare = [], []  # bare: Pages that came without an Instagram account
    for page in pages:
        ig = page.get("instagram_business_account") or {}
        if ig.get("id") and page.get("access_token"):
            name = ig.get("username") or page.get("name") or ig["id"]
            # a Page token made from a long-lived sign-in has no end date
            found.append(Found("instagram", str(ig["id"]), name,
                               f"https://www.instagram.com/{ig['username']}/" if ig.get("username") else None,
                               {"access_token": page["access_token"], "page_id": page.get("id")}))
        else:
            bare.append(str(page.get("name") or page.get("id")))
    if not found:
        raise Refused(_why_none(http, token, bare))
    return found


def _facebook(http: httpx.Client, keys: AppKeys, code: str, redirect: str) -> list[Found]:
    token, pages = _meta_pages(http, keys, code, redirect, "tasks")
    missing = _not_granted(http, token, PAGE_SCOPES)
    if "pages_manage_posts" in missing or (missing and not pages):
        raise Refused(_ask_again(missing))
    # "tasks" is what the owner may do on the Page; a Page where they may not create posts would refuse every one
    found = [Found("facebook", str(p["id"]), p.get("name") or str(p["id"]), f"https://www.facebook.com/{p['id']}",
                   {"access_token": p["access_token"]})
             for p in pages if p.get("access_token") and "CREATE_CONTENT" in (p.get("tasks") or ["CREATE_CONTENT"])]
    if found:
        return found
    if pages:
        raise Refused("Facebook shared your Pages, but you may not create posts on any of them. Ask for full access "
                      "to the Page, then connect again.")
    raise Refused("Facebook shared no Page with ClipForge. Connect again and tick your Pages and, if Facebook lists "
                  "one, the business portfolio that owns them. Personal profiles cannot be posted to.")


def _not_granted(http: httpx.Client, token: str, scopes: list[str]) -> list[str]:
    try:
        data = meta_json(http.get(f"{META_API}/me/permissions", headers={"Authorization": f"Bearer {token}"}))
    except (AccountError, httpx.HTTPError):
        return []  # only the explanation gets shorter
    granted = {p.get("permission") for p in data.get("data") or [] if p.get("status") == "granted"}
    return [s for s in scopes if s not in granted]


def _ask_again(missing: list[str]) -> str:
    return (f"Facebook did not give ClipForge these permissions: {', '.join(missing)}. Check that your Meta app has "
            "them, then connect again and allow everything Facebook asks for.")


def _why_none(http: httpx.Client, token: str, bare: list[str]) -> str:
    """What to change when a sign-in brought no Instagram account."""
    missing = _not_granted(http, token, META_SCOPES)
    if missing:
        return _ask_again(missing)
    if bare:
        names = ", ".join(f"“{n}”" for n in bare[:5]) + (f" and {len(bare) - 5} more" if len(bare) > 5 else "")
        return (f"Facebook shared {names}, but no Instagram account connected to it. The Instagram account has to be a "
                "business or creator account, connected to the Facebook Page itself (not only to your personal "
                "profile), and ticked on Facebook's page when you connect.")
    return ("Facebook shared no Page with ClipForge. Instagram has to be connected to a Facebook Page you manage, not "
            "only to your personal profile. Connect again and tick the Page, the Instagram account and, if Facebook "
            "lists one, the business portfolio that owns the Page.")


def _linkedin(http: httpx.Client, keys: AppKeys, code: str, redirect: str) -> Found:
    token = linkedin_json(http.post(LINKEDIN_TOKEN, data={
        "grant_type": "authorization_code", "code": code, "client_id": keys.client_id,
        "client_secret": keys.client_secret, "redirect_uri": redirect}))
    granted = set((token.get("scope") or "").replace(",", " ").split())
    if granted and "w_member_social" not in granted:
        raise Refused("LinkedIn did not allow posting. Add the “Share on LinkedIn” product to your LinkedIn app, "
                      "then connect again.")
    me = linkedin_json(http.get(LINKEDIN_USER, headers={"Authorization": f"Bearer {token['access_token']}"}))
    seconds = float(token.get("expires_in") or 0)
    return Found("linkedin", str(me["sub"]), me.get("name") or "LinkedIn profile", None,
                 {"access_token": token["access_token"], "expires_at": time.time() + seconds},
                 utcnow() + timedelta(seconds=seconds) if seconds else None)


def _x(http: httpx.Client, keys: AppKeys, code: str, verifier: str, redirect: str) -> Found:
    data = x_json(http.post(f"{X_API}/oauth2/token", auth=(keys.client_id, keys.client_secret), data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": redirect, "code_verifier": verifier}))
    granted = set((data.get("scope") or "").split())
    if granted and ("tweet.write" not in granted or not granted & {"media.write", "media"}):
        raise Refused("X did not allow posting videos. Set your X app's permissions to “Read and write”, then connect again.")
    if not data.get("refresh_token"):
        raise Refused("X gave no lasting access. Connect again and allow everything X asks for.")
    me = x_json(http.get(f"{X_API}/users/me", headers={"Authorization": f"Bearer {data['access_token']}"}))["data"]
    return Found("x", str(me["id"]), f"@{me['username']}", f"https://x.com/{me['username']}", _x_token(data))


def _x_token(data: dict[str, Any]) -> dict[str, Any]:
    return {"access_token": data["access_token"], "refresh_token": data["refresh_token"],
            "expires_at": time.time() + float(data.get("expires_in") or 7200)}


def x_access(settings, http: httpx.Client, account_id: int) -> str:
    """A working access token for an X account. Renewing gives a new refresh token too; the old one is spent."""
    token = load_token(settings, account_id) or {}
    if token.get("access_token") and float(token.get("expires_at") or 0) > time.time() + 900:  # enough for an upload
        return token["access_token"]
    if not token.get("refresh_token"):
        raise SignInNeeded("Connect this X account again.")
    keys = _keys(settings, "x")
    resp = http.post(f"{X_API}/oauth2/token", auth=(keys.client_id, keys.client_secret), data={
        "grant_type": "refresh_token", "refresh_token": token["refresh_token"]})
    if resp.status_code in (400, 401):
        if _json(resp).get("error") in ("invalid_client", "unauthorized_client"):
            raise Refused("X does not accept your app's Client ID and secret. Check them on the Accounts page.")
        raise SignInNeeded("X no longer accepts this sign-in. Connect the account again.")
    token = _x_token(x_json(resp))
    save_token(settings, account_id, token)
    return token["access_token"]


# ---- reading the platforms' answers -----------------------------------------------------------------


def _json(resp: httpx.Response) -> dict[str, Any]:
    try:
        data = resp.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def meta_json(resp: httpx.Response, name: str = "Instagram") -> dict[str, Any]:
    data = _json(resp)
    err = data.get("error")
    if resp.status_code < 400 and not err:
        return data
    err = err if isinstance(err, dict) else {}
    text = err.get("error_user_msg") or err.get("message") or f"HTTP {resp.status_code}"
    if err.get("code") == 190:
        raise SignInNeeded(f"{name} no longer accepts this sign-in ({text}). Connect the account again.")
    if resp.status_code >= 500 or resp.status_code == 429 or err.get("is_transient") or err.get("code") in (1, 2, 4, 17, 32, 613):
        raise AccountError(f"{name} did not answer as expected: {text}")
    raise Refused(f"{name} refused: {text}")


def linkedin_json(resp: httpx.Response) -> dict[str, Any]:
    data = _json(resp)
    if resp.status_code < 400:
        return data
    text = data.get("message") or data.get("error_description") or f"HTTP {resp.status_code}"
    if resp.status_code == 401:
        raise SignInNeeded(f"LinkedIn no longer accepts this sign-in ({text}). Connect the profile again.")
    if resp.status_code >= 500 or resp.status_code == 429:
        raise AccountError(f"LinkedIn did not answer as expected: {text}")
    raise Refused(f"LinkedIn refused: {text}")


def x_json(resp: httpx.Response) -> dict[str, Any]:
    data = _json(resp)
    if resp.status_code < 400:
        return data
    errors = data.get("errors") or [{}]
    first = errors[0] if isinstance(errors, list) and isinstance(errors[0], dict) else {}
    text = (data.get("detail") or data.get("error_description") or first.get("message") or first.get("detail")
            or data.get("title") or f"HTTP {resp.status_code}")
    if resp.status_code == 401:
        raise SignInNeeded(f"X no longer accepts this sign-in ({text}). Connect the account again.")
    if resp.status_code == 402:
        raise Refused(f"X wants credits before it does this ({text}). Add some in X's developer console, then try again.")
    if resp.status_code >= 500 or resp.status_code == 429:
        raise AccountError(f"X did not answer as expected: {text}")
    raise Refused(f"X refused: {text}")


# ---- the linked accounts -----------------------------------------------------------------------------


def save_found(settings, s, found: list[Found]) -> list[SocialAccount]:
    """Keep what a sign-in gave; an account linked before is renewed, not doubled."""
    rows = []
    for f in found:
        row = s.scalar(select(SocialAccount).where(SocialAccount.platform == f.platform,
                                                   SocialAccount.external_id == f.external_id))
        if row is None:
            row = SocialAccount(platform=f.platform, external_id=f.external_id, name=f.name[:200])
            s.add(row)
        row.name, row.url, row.expires_at = f.name[:200], f.url, f.expires_at
        row.problem, row.connected_at = None, utcnow()
        s.flush()
        save_token(settings, row.id, f.token)
        rows.append(row)
    s.commit()
    return rows


def why_not_usable(settings, account: SocialAccount, at: datetime | None = None) -> str | None:
    """Why nothing can be posted to this account (at a given time), or None."""
    if account.problem:
        return account.problem
    if load_token(settings, account.id) is None:
        return "Connect this account again."
    if account.expires_at and account.expires_at <= (at or utcnow()):
        if account.expires_at <= utcnow():
            return "The sign-in has run out. Connect this account again."
        return (f"The sign-in runs out on {account.expires_at:%d %B}, before that time. Connect the account again "
                "first; that renews it.")
    return None


def to_dict(settings, account: SocialAccount) -> dict[str, Any]:
    return {"id": account.id, "platform": account.platform, "platform_name": PLATFORMS[account.platform],
            "name": account.name, "url": account.url, "connected_at": iso(account.connected_at),
            "expires_at": iso(account.expires_at), "problem": why_not_usable(settings, account)}
