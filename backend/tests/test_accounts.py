"""Linked accounts: any number per platform, and posting Shorts to them. Every platform is a stand-in."""

from __future__ import annotations

import json
import urllib.parse
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from clipforge import accounts as acc
from clipforge import posting
from clipforge.app import create_app
from clipforge.models import Clip, Project, SocialPost, utcnow

from .test_qc_export import finished_project
from .test_youtube import client_file, connect as connect_main  # noqa: F401 (fixture)

RENDERED = "2026-12-29T10:00:00+00:00"


class FakePlatforms:
    """Stands in for Meta's, LinkedIn's and X's sign-in and posting. Nothing leaves this computer."""

    def __init__(self) -> None:
        self.instagrams = [("ig1", "peak.moments"), ("ig2", "second.page")]
        self.bare_pages = ["No Instagram"]
        self.declined: list[str] = []
        self.permissions_fail = False
        self.person = ("p1", "Owner One")
        self.requests: list[tuple[str, str]] = []
        self.containers: list[dict] = []
        self.ig_file = b""
        self.ig_status = "FINISHED"
        self.published: list[str] = []
        self.publish_drops = False  # the answer to publishing is lost, though it worked
        self.li_parts: dict[int, bytes] = {}
        self.li_final: dict = {}
        self.li_status = "AVAILABLE"
        self.li_posts: list[dict] = []
        self.li_drops = False
        self.busy = 0  # this many requests answer 503 first
        self.ig_upload_errors: list[str] = []  # Instagram's answers to the next uploads, all marked final
        self.expired = False
        self.tasks: list[str] | None = None  # what the owner may do on each Page
        self.fb_starts: list[str] = []
        self.fb_file = b""
        self.fb_finished: list[dict] = []
        self.fb_drops = False  # the answer to publishing is lost
        self.fb_refuses = False
        self.fb_status: dict = {"video_status": "ready", "publishing_phase": {"status": "complete"}}
        self.fb_upload = "https://rupload.facebook.com/video-upload/v27.0/v1"

        self.x_user = ("77", "letsconvert")
        self.x_refresh = "r0"  # the one refresh token that still works
        self.x_scope = "tweet.write media.write users.read tweet.read offline.access"
        self.x_parts: list[bytes] = []
        self.x_state: dict | None = {"state": "succeeded"}
        self.x_posts: list[dict] = []
        self.x_drops = False
        self.x_error: tuple[int, dict] | None = None  # the answer to posting

    def x(self, request: httpx.Request, path: str, q: dict) -> httpx.Response:
        if path == "/2/oauth2/token":
            assert request.headers["Authorization"].startswith("Basic ")
            body = dict(urllib.parse.parse_qsl(request.content.decode()))
            if body["grant_type"] == "authorization_code":
                assert body["code_verifier"] and body["redirect_uri"].startswith("http://127.0.0.1:")
            elif body["refresh_token"] != self.x_refresh:
                return httpx.Response(400, json={"error": "invalid_request"})
            self.x_refresh = f"r{int(self.x_refresh[1:]) + 1}"
            return httpx.Response(200, json={"access_token": f"x-{self.x_refresh}", "refresh_token": self.x_refresh,
                                             "expires_in": 7200, "scope": self.x_scope})
        assert request.headers["Authorization"].startswith("Bearer x-r")
        if path == "/2/users/me":
            return httpx.Response(200, json={"data": {"id": self.x_user[0], "username": self.x_user[1], "name": "N"}})
        if path == "/2/media/upload/initialize":
            self.x_size = json.loads(request.content)["total_bytes"]
            return httpx.Response(200, json={"data": {"id": "555"}})
        if path == "/2/media/upload/555/append":
            body = request.read()
            assert f'name="segment_index"\r\n\r\n{len(self.x_parts)}\r\n'.encode() in body
            self.x_parts.append(body.split(b"application/octet-stream\r\n\r\n")[1].rsplit(b"\r\n--", 1)[0])
            return httpx.Response(200, json={"data": {}})
        if path == "/2/media/upload/555/finalize" or (path == "/2/media/upload" and q["command"] == "STATUS"):
            assert sum(map(len, self.x_parts)) == self.x_size
            return httpx.Response(200, json={"data": {"id": "555", **({"processing_info": self.x_state} if self.x_state else {})}})
        assert path == "/2/tweets"
        self.x_posts.append(json.loads(request.content))
        if self.x_drops:
            raise httpx.ReadTimeout("no answer", request=request)
        if self.x_error:
            return httpx.Response(self.x_error[0], json=self.x_error[1])
        return httpx.Response(201, json={"data": {"id": "999", "text": "t"}})

    def http(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))

    def handler(self, request: httpx.Request) -> httpx.Response:
        path, host = request.url.path, request.url.host
        q = dict(request.url.params)
        self.requests.append((request.method, f"{host}{path}"))
        if self.busy:
            self.busy -= 1
            return httpx.Response(503)
        if self.expired:
            return httpx.Response(401, json={"message": "expired", "error": {"code": 190, "message": "expired"}})
        if host == "api.x.com":
            return self.x(request, path, q)
        if host == "graph.facebook.com":
            if path.endswith("/oauth/access_token"):
                assert q["client_secret"] == "meta-secret"
                return httpx.Response(200, json={"access_token": "long" if "fb_exchange_token" in q else "short"})
            if path.endswith("/me/accounts"):
                assert request.headers["Authorization"] == "Bearer long"
                n = int(q.get("after", 0))  # one Page per answer, to try the paging
                pages = [{"id": f"page{i}", "name": f"Page {i}", "access_token": f"page-token-{ig}",
                          "instagram_business_account": {"id": ig, "username": name}}
                         for i, (ig, name) in enumerate(self.instagrams)] + [{"id": "x", "name": name, "access_token": "t"}
                                                                   for name in self.bare_pages]
                if self.tasks is not None:
                    pages = [{**p, "tasks": self.tasks} for p in pages]
                more = {"paging": {"next": "more", "cursors": {"after": str(n + 1)}}} if n + 1 < len(pages) else {}
                return httpx.Response(200, json={"data": pages[n:n + 1], **more})
            if path.endswith("/me/permissions"):
                if self.permissions_fail:
                    return httpx.Response(500)
                return httpx.Response(200, json={"data": [
                    {"permission": p, "status": "declined" if p in self.declined else "granted"} for p in {*acc.META_SCOPES, *acc.PAGE_SCOPES}]})
            if path.endswith("/video_reels"):
                body = dict(urllib.parse.parse_qsl(request.content.decode()))
                if body["upload_phase"] == "start":
                    self.fb_starts.append(path)
                    return httpx.Response(200, json={"video_id": "v1", "upload_url": self.fb_upload})
                return self.finish(request, {**body, "auth": request.headers["Authorization"]})
            if q.get("fields") == "status,permalink_url":
                return httpx.Response(200, json={"status": self.fb_status, "permalink_url": "/reel/v1/"})
            if path.endswith("/media"):
                self.containers.append({**dict(urllib.parse.parse_qsl(request.content.decode())), "to": path,
                                        "auth": request.headers["Authorization"]})
                n = len(self.containers)
                return httpx.Response(200, json={"id": f"c{n}", "uri": f"https://rupload.facebook.com/ig-api-upload/v27.0/c{n}"})
            if path.endswith("/media_publish"):
                self.published.append(dict(urllib.parse.parse_qsl(request.content.decode()))["creation_id"])
                if self.publish_drops:
                    raise httpx.ReadTimeout("no answer", request=request)
                return httpx.Response(200, json={"id": "m1"})
            if q.get("fields") == "permalink":
                return httpx.Response(200, json={"permalink": "https://www.instagram.com/reel/abc/"})
            return httpx.Response(200, json={
                "status_code": "PUBLISHED" if path.split("/")[-1] in self.published else self.ig_status})
        if host == "graph-video.facebook.com":
            if b'name="upload_phase"' in request.content:  # a part of the file
                self.fb_file += request.content.split(b"application/octet-stream\r\n\r\n")[1].rsplit(b"\r\n--", 1)[0]
                at = len(self.fb_file)
                return httpx.Response(200, json={"start_offset": str(at), "end_offset": str(min(at + 60000, self.fb_size))})
            body = dict(urllib.parse.parse_qsl(request.content.decode()))
            if body["upload_phase"] == "start":
                self.fb_size = int(body["file_size"])
                return httpx.Response(200, json={"upload_session_id": "s1", "video_id": "v9", "start_offset": "0",
                                                 "end_offset": "60000"})
            return self.finish(request, body)
        if path.startswith("/video-upload/"):
            assert int(request.headers["file_size"]) == len(request.read())
            self.fb_file = request.content
            return httpx.Response(200, json={"success": True})
        if host == "rupload.facebook.com":
            self.ig_file = request.read()
            assert request.headers["offset"] == "0" and int(request.headers["file_size"]) == len(self.ig_file)
            if self.ig_upload_errors:
                return httpx.Response(400, json={"debug_info": {
                    "retriable": False, "type": "ProcessingFailedError", "message": self.ig_upload_errors.pop(0)}})
            return httpx.Response(200, json={"success": True})
        if path == "/oauth/v2/accessToken":
            return httpx.Response(200, json={"access_token": f"li-{self.person[0]}", "expires_in": 5184000,
                                             "scope": "openid,profile,w_member_social"})
        if path == "/v2/userinfo":
            return httpx.Response(200, json={"sub": self.person[0], "name": self.person[1]})
        if path == "/rest/videos" and q["action"] == "initializeUpload":
            size = json.loads(request.content)["initializeUploadRequest"]["fileSizeBytes"]
            half = size // 2
            return httpx.Response(200, json={"value": {"video": "urn:li:video:V1", "uploadToken": "", "uploadInstructions": [
                {"uploadUrl": "https://www.linkedin.com/dms-uploads/0", "firstByte": 0, "lastByte": half - 1},
                {"uploadUrl": "https://www.linkedin.com/dms-uploads/1", "firstByte": half, "lastByte": size - 1}]}})
        if path.startswith("/dms-uploads/"):
            assert "Authorization" not in request.headers
            n = int(path[-1])
            self.li_parts[n] = request.content
            return httpx.Response(200, headers={"etag": f"part-{n}"})
        if path == "/rest/videos":
            self.li_final = json.loads(request.content)["finalizeUploadRequest"]
            return httpx.Response(200)
        if path.startswith("/rest/videos/"):
            return httpx.Response(200, json={"status": self.li_status})
        if path == "/rest/posts":
            self.li_posts.append(json.loads(request.content))
            if self.li_drops:
                raise httpx.ReadTimeout("no answer", request=request)
            return httpx.Response(201, headers={"x-restli-id": "urn:li:share:9"})
        raise AssertionError(f"unexpected request to {request.url}")

    def finish(self, request, body: dict) -> httpx.Response:
        self.fb_finished.append(body)
        if self.fb_drops:
            raise httpx.ReadTimeout("no answer", request=request)
        if self.fb_refuses:
            return httpx.Response(400, json={"error": {"code": 100, "message": "bad video"}})
        return httpx.Response(200, json={"success": True})


@pytest.fixture
def web(monkeypatch) -> FakePlatforms:
    fake = FakePlatforms()
    monkeypatch.setattr(acc, "make_http", fake.http)
    return fake


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings, configure_logging=False)) as c:
        yield c


def link(client, platform: str) -> str:
    if platform != "youtube":
        r = client.put(f"/api/accounts/keys/{'instagram' if platform == 'facebook' else platform}", json={
            "client_id": "app-id", "client_secret": "meta-secret" if platform in ("instagram", "facebook") else "li-secret"})
        assert r.status_code == 200 and "secret" not in r.text
    r = client.post(f"/api/accounts/connect/{platform}")
    assert r.status_code == 200, r.text
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r.json()["url"]).query))
    page = client.get(f"/api/accounts/callback?state={q['state']}&code=one-time-code")
    assert page.status_code == 200, page.text
    return r.json()["url"]


def ids(client, platform: str) -> list[int]:
    return [a["id"] for a in client.get("/api/accounts").json()["accounts"] if a["platform"] == platform]


@pytest.fixture
def short(client, tmp_path):
    """An approved, rendered Short, written straight into the database: rendering is tested elsewhere."""
    file = tmp_path / "short.mp4"
    file.write_bytes(bytes(range(256)) * 400)
    with client.app.state.ctx.session() as s:
        p = Project(title="Stream", source_kind="local", rights_status="own", status="ready")
        s.add(p)
        s.flush()
        c = Clip(project_id=p.id, review="approved", rank=1, status="rendered", final={
            "file": str(file), "name": file.name, "width": 1080, "height": 1920, "duration": 20.0,
            "video_codec": "h264", "audio_codec": "aac", "rendered_at": RENDERED,
            "loudness": {"lufs": -14.0, "true_peak": -1.5}, "qc": {"passed": True, "score": 95, "checks": []}},
            meta={"title": "Chat says hello", "description": "A warm (big) hello.\n\n#hello #Shorts",
                  "hashtags": ["#hello", "#Shorts"]})
        s.add(c)
        s.commit()
        return {"url": f"/api/projects/{p.id}/clips/{c.id}", "clip": c.id, "project": p.id, "file": file}


def ask(client, short, accounts, when="now", **more):
    return client.post(short["url"] + "/posts", json={
        "account_ids": accounts, "when": when, "text": "Hello (big) #hello", "title": "Chat says hello",
        "confirm": True, **more})


def tick(client, **later):
    ctx = client.app.state.ctx
    return posting.tick(ctx.settings, ctx.session, now=utcnow() + timedelta(**later))


def posts(client) -> list[dict]:
    return client.get("/api/posts").json()


# ---- linking ---------------------------------------------------------------------------------------------


def test_one_instagram_sign_in_links_every_account_and_linkedin_adds_one_each_time(client, web, settings):
    url = link(client, "instagram")
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert url.startswith("https://www.facebook.com/") and "instagram_content_publish" in q["scope"]
    assert "business_management" in q["scope"], "or Pages owned by a business portfolio are left out"
    assert q["redirect_uri"].startswith("http://localhost:") and q["redirect_uri"].endswith("/api/accounts/callback")
    link(client, "linkedin")
    web.person = ("p2", "Owner Two")
    link(client, "linkedin")
    data = client.get("/api/accounts")
    assert [(a["platform"], a["name"]) for a in data.json()["accounts"]] == [
        ("instagram", "peak.moments"), ("instagram", "second.page"), ("linkedin", "Owner One"), ("linkedin", "Owner Two")]
    assert "token" not in data.text.lower(), "tokens stay in the data folder"
    assert acc.load_token(settings, ids(client, "instagram")[1])["access_token"] == "page-token-ig2"

    web.instagrams = [("ig1", "renamed")]
    link(client, "instagram")  # again: renewed, not doubled, and the other one is kept
    assert [a["name"] for a in client.get("/api/accounts").json()["accounts"]][:2] == ["renamed", "second.page"]


def test_there_is_no_limit_on_the_number_of_accounts(client, web):
    web.instagrams = [(f"ig{n}", f"page{n}") for n in range(15)]
    link(client, "instagram")
    assert len(ids(client, "instagram")) == 15


def test_more_youtube_channels_beside_the_main_one(client, client_file, fake_google, settings, monkeypatch):  # noqa: F811
    connect_main(client, client_file, fake_google)
    r = client.post("/api/accounts/connect/youtube").json()["url"]
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r).query))
    assert "select_account" in q["prompt"], "Google asks which account"
    page = client.get(f"/api/accounts/callback?state={q['state']}&code=x")
    assert page.status_code == 400 and "already your main channel" in page.text

    from clipforge import youtube as yt

    for n in (2, 3):
        monkeypatch.setattr(yt, "fetch_channel", lambda *_a, n=n: {"id": f"UC{n}", "title": f"Channel {n}", "url": "u"})
        link(client, "youtube")
    data = client.get("/api/accounts").json()
    assert data["main_channel"]["title"] == "Test Channel"
    assert [a["name"] for a in data["accounts"]] == ["Channel 2", "Channel 3"]
    assert yt.load_token(settings)["channel"]["id"] == "UC123", "the main channel's token is untouched"
    client.post("/api/youtube/client", json={"path": str(client_file)})  # a new client ends the old tokens
    assert all("Connect this channel again" in a["problem"] for a in client.get("/api/accounts").json()["accounts"])


def test_sign_ins_that_do_not_work_say_why(client, web):
    r = client.post("/api/accounts/connect/linkedin")
    assert r.status_code == 409 and "ID and secret" in r.json()["error"]
    assert client.get("/api/accounts/callback?state=made-up&code=x").status_code == 400 and web.requests == []
    web.instagrams = []
    client.put("/api/accounts/keys/instagram", json={"client_id": "app-id", "client_secret": "meta-secret"})

    def try_instagram():
        url = client.post("/api/accounts/connect/instagram").json()["url"]
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        page = client.get(f"/api/accounts/callback?state={q['state']}&code=x")
        assert page.status_code == 400
        return q, page.text

    assert "“No Instagram”, but no Instagram account" in try_instagram()[1]
    web.bare_pages = ["<b>Mine</b>"]
    assert "<b>Mine" not in try_instagram()[1], "a Page's name is shown as text"
    web.bare_pages = []
    assert "shared no Page" in try_instagram()[1]
    web.permissions_fail = True
    assert "shared no Page" in try_instagram()[1]
    web.permissions_fail, web.declined = False, ["business_management"]
    q, text = try_instagram()
    assert "did not give ClipForge these permissions: business_management." in text
    page = client.get(f"/api/accounts/callback?state={q['state']}&code=x")
    assert "expired or was not started here" in page.text, "a state is used once"


# ---- what may be posted --------------------------------------------------------------------------------------


def test_nothing_is_posted_without_confirmation_rights_and_approval(client, web, short):
    link(client, "instagram")
    a = ids(client, "instagram")[:1]
    assert ask(client, short, a, confirm=False).status_code == 409
    assert "title changed" in ask(client, short, a, title="Another").json()["error"]
    assert ask(client, short, a, text="x" * 2201).status_code == 409
    assert ask(client, short, a, text=" ".join(f"#t{n}" for n in range(31))).status_code == 409
    assert ask(client, short, a, when="at", at="soon").status_code == 422
    assert ask(client, short, a, when="at", at=utcnow().isoformat() + "Z").status_code == 422
    client.patch(f"/api/projects/{short['project']}/rights", json={"rights_status": "unverified"})
    assert "rights" in ask(client, short, a).json()["error"].lower()
    client.patch(f"/api/projects/{short['project']}/rights", json={"rights_status": "own"})
    client.patch(short["url"], json={"review": "rejected"})
    assert "Approve" in ask(client, short, a).json()["error"]
    assert posts(client) == [] and web.containers == []


def test_rights_are_checked_again_when_the_time_comes(client, web, short):
    link(client, "instagram")
    assert ask(client, short, ids(client, "instagram")[:1]).status_code == 200
    client.patch(f"/api/projects/{short['project']}/rights", json={"rights_status": "unverified"})
    tick(client)
    [p] = posts(client)
    assert p["state"] == "failed" and "rights" in p["note"].lower() and web.containers == []


def test_a_short_rendered_again_since_is_not_sent(client, web, short):
    link(client, "instagram")
    ask(client, short, ids(client, "instagram")[:1])
    with client.app.state.ctx.session() as s:
        c = s.get(Clip, short["clip"])
        c.final = {**c.final, "rendered_at": "2026-12-29T11:00:00+00:00"}
        s.commit()
    tick(client)
    assert posts(client)[0]["state"] == "failed" and "rendered again" in posts(client)[0]["note"]
    assert web.containers == []
    assert ask(client, short, ids(client, "instagram")[:1]).status_code == 200, "scheduled again: replaces the failed one"
    assert [p["state"] for p in posts(client)] == ["scheduled"]


# ---- sending ---------------------------------------------------------------------------------------------------


def test_one_short_goes_to_several_accounts_at_its_time(client, web, short):
    link(client, "instagram")
    link(client, "linkedin")
    everyone = ids(client, "instagram") + ids(client, "linkedin")
    at = (utcnow() + timedelta(hours=5)).replace(microsecond=0)
    assert ask(client, short, everyone, when="at", at=at.isoformat() + "Z").status_code == 200
    assert tick(client) == 0 and web.containers == [], "not before its time"
    assert ask(client, short, everyone[:1]).status_code == 409, "a Short goes to an account once"

    assert tick(client, hours=5, minutes=1) == 3
    assert {p["state"] for p in posts(client)} == {"posted"}
    assert [(c["to"].split("/")[2], c["auth"]) for c in web.containers] == [
        ("ig1", "Bearer page-token-ig1"), ("ig2", "Bearer page-token-ig2")]
    assert web.containers[0]["caption"] == "Hello (big) #hello" and web.containers[0]["media_type"] == "REELS"
    assert web.ig_file == short["file"].read_bytes() and web.published == ["c1", "c2"]
    [sent] = web.li_posts
    assert sent["author"] == "urn:li:person:p1" and sent["commentary"] == "Hello \\(big\\) {hashtag|\\#|hello}"
    assert web.li_parts[0] + web.li_parts[1] == short["file"].read_bytes()
    assert web.li_final["uploadedPartIds"] == ["part-0", "part-1"]
    assert {p["url"] for p in posts(client)} == {"https://www.instagram.com/reel/abc/",
                                                "https://www.linkedin.com/feed/update/urn:li:share:9/"}
    assert tick(client, hours=6) == 0 and len(web.li_posts) == 1, "sent once"


def test_the_next_free_posting_time_is_found_per_account(client, web, short):
    link(client, "instagram")
    client.put("/api/schedule", json={"times": ["12:00"], "timezone": "UTC"})
    one, two = ids(client, "instagram")
    with client.app.state.ctx.session() as s:
        first = posting.next_free(s, posting.schedule.load(s), one, utcnow())
        s.add(SocialPost(clip_id=999, project_id=999, account_id=one, platform="instagram", account_name="x", due_at=first))
        s.commit()
    a, b = ask(client, short, [one, two], when="slot").json()
    assert b["due_at"][:19] == first.isoformat() and a["due_at"][:19] == (first + timedelta(days=1)).isoformat()


def test_processing_is_waited_for_without_sending_the_video_again(client, web, short):
    link(client, "instagram")
    ask(client, short, ids(client, "instagram")[:1])
    web.ig_status = "IN_PROGRESS"
    tick(client)
    tick(client)
    assert posts(client)[0]["state"] == "sending" and len(web.containers) == 1 and web.published == []
    web.ig_status = "FINISHED"
    tick(client)
    assert posts(client)[0]["state"] == "posted" and len(web.containers) == 1


def test_a_lost_answer_never_makes_a_second_post(client, web, short):
    link(client, "instagram")
    link(client, "linkedin")
    web.publish_drops = web.li_drops = True
    ask(client, short, ids(client, "instagram")[:1] + ids(client, "linkedin"))
    tick(client)
    tick(client, minutes=5)
    by = {p["platform"]: p for p in posts(client)}
    assert by["instagram"]["state"] == "posted" and web.published == ["c1"], "Instagram says it is out"
    assert by["linkedin"]["state"] == "failed" and "may appear twice" in by["linkedin"]["note"]
    tick(client, minutes=60)
    assert len(web.li_posts) == 1, "not repeated by itself"


def test_a_busy_platform_is_tried_again_and_then_given_up(client, web, short):
    link(client, "linkedin")
    ask(client, short, ids(client, "linkedin"))
    web.busy = 1
    tick(client)
    assert posts(client)[0]["state"] == "sending" and "Trying again" in posts(client)[0]["note"]
    assert tick(client) == 0, "not straight away"
    tick(client, minutes=2)
    assert posts(client)[0]["state"] == "posted" and posts(client)[0]["note"] is None


SLOW = "Request processing failed"


def test_an_upload_instagram_was_too_slow_for_is_sent_again_in_a_new_container(client, web, short, monkeypatch):
    monkeypatch.setattr(posting, "IG_SLOW_SECONDS", 0)
    link(client, "instagram")
    ask(client, short, ids(client, "instagram")[:1])
    web.ig_upload_errors, web.ig_status = [SLOW] * 2, "IN_PROGRESS"
    tick(client)
    assert posts(client)[0]["state"] == "sending" and "Trying again" in posts(client)[0]["note"]
    assert tick(client) == 0, "not straight away"
    tick(client, minutes=2)
    web.ig_status = "FINISHED"
    assert posts(client)[0]["state"] == "sending" and web.published == []
    tick(client, minutes=5)
    assert posts(client)[0]["state"] == "posted" and posts(client)[0]["note"] is None
    assert len(web.containers) == 3 and web.published == ["c3"], "only the container that got the file is published, once"


def test_a_slow_upload_that_finishes_after_all_is_published_and_not_sent_again(client, web, short):
    link(client, "instagram")
    ask(client, short, ids(client, "instagram")[:1])
    web.ig_upload_errors, web.ig_status = [SLOW], "IN_PROGRESS"
    tick(client)
    assert posts(client)[0]["state"] == "sending" and web.published == []
    web.ig_status = "FINISHED"
    tick(client)
    assert posts(client)[0]["state"] == "posted" and len(web.containers) == 1 and web.published == ["c1"]


def test_a_slow_upload_whose_publishing_answer_was_lost_is_not_posted_twice(client, web, short, monkeypatch):
    monkeypatch.setattr(posting, "IG_SLOW_SECONDS", 0)
    link(client, "instagram")
    ask(client, short, ids(client, "instagram")[:1])
    web.ig_upload_errors, web.publish_drops = [SLOW], True
    tick(client)
    web.publish_drops = False
    tick(client, minutes=5)
    assert posts(client)[0]["state"] == "posted" and len(web.containers) == 1 and web.published == ["c1"]


def test_an_upload_that_stays_too_slow_is_given_up_in_the_end(client, web, short, monkeypatch):
    monkeypatch.setattr(posting, "IG_SLOW_SECONDS", 0)
    link(client, "instagram")
    ask(client, short, ids(client, "instagram")[:1])
    tries = len(posting.IG_RETRY_MINUTES) + 1
    web.ig_upload_errors, web.ig_status = [SLOW] * (tries + 5), "IN_PROGRESS"
    for n in range(tries + 3):
        tick(client, hours=n)
    [p] = posts(client)
    assert p["state"] == "failed" and f"Given up after {tries} tries" in p["note"]
    assert len(web.containers) == tries and web.published == []


def test_an_upload_instagram_really_refuses_is_not_tried_again(client, web, short):
    link(client, "instagram")
    ask(client, short, ids(client, "instagram")[:1])
    web.ig_upload_errors = ["Unsupported video"]
    tick(client)
    assert posts(client)[0]["state"] == "failed" and "Unsupported video" in posts(client)[0]["note"]
    assert tick(client, hours=1) == 0 and len(web.containers) == 1


def test_an_ended_sign_in_is_said_on_the_account_and_connecting_again_repairs_it(client, web, short):
    link(client, "linkedin")
    ask(client, short, ids(client, "linkedin"))
    web.expired = True
    tick(client)
    [p] = posts(client)
    assert p["state"] == "failed" and "again" in client.get("/api/accounts").json()["accounts"][0]["problem"]
    web.expired = False
    link(client, "linkedin")
    assert client.post(f"/api/posts/{p['id']}/retry").status_code == 200
    tick(client)
    assert posts(client)[0]["state"] == "posted"


def test_a_time_after_the_sign_in_runs_out_is_refused(client, web, short):
    link(client, "linkedin")
    at = (utcnow() + timedelta(days=61)).isoformat() + "Z"
    r = ask(client, short, ids(client, "linkedin"), when="at", at=at)
    assert r.status_code == 409 and "runs out" in r.json()["error"]


def test_a_post_whose_time_passed_while_the_app_was_closed_waits_for_the_owner(client, web, short):
    link(client, "instagram")
    at = (utcnow() + timedelta(hours=1)).isoformat() + "Z"
    ask(client, short, ids(client, "instagram")[:1], when="at", at=at)
    tick(client, hours=4)
    [p] = posts(client)
    assert p["state"] == "missed" and web.containers == []
    client.post(f"/api/posts/{p['id']}/retry")
    tick(client)
    assert posts(client)[0]["state"] == "posted"


def test_cancelling_and_unlinking_stop_what_is_waiting(client, web, short, settings):
    link(client, "instagram")
    one, two = ids(client, "instagram")
    at = (utcnow() + timedelta(hours=1)).isoformat() + "Z"
    a, _b = ask(client, short, [one, two], when="at", at=at).json()
    assert client.delete(f"/api/posts/{a['id']}").json()["state"] == "cancelled"
    assert client.delete(f"/api/posts/{a['id']}").status_code == 409
    assert len(client.delete(f"/api/accounts/{two}").json()["accounts"]) == 1
    assert not acc.token_file(settings, two).exists()
    assert tick(client, hours=1, minutes=5) == 0 and web.containers == [] and posts(client) == []


# ---- Facebook Pages ------------------------------------------------------------------------------------------------


def test_facebook_pages_use_the_instagram_app_and_leave_instagram_alone(client, web, settings):
    assert client.post("/api/accounts/connect/facebook").status_code == 409, "no Meta app yet"
    url = link(client, "instagram")
    assert "pages_manage_posts" not in url, "an app without it must still connect Instagram"
    before = {i: acc.load_token(settings, i) for i in ids(client, "instagram")}
    url = link(client, "facebook")
    assert "pages_manage_posts" in url and "business_management" in url
    data = client.get("/api/accounts").json()
    assert [a["name"] for a in data["accounts"] if a["platform"] == "facebook"] == ["No Instagram", "Page 0", "Page 1"]
    assert next(p for p in data["platforms"] if p["id"] == "facebook")["ready"]
    assert {i: acc.load_token(settings, i) for i in ids(client, "instagram")} == before


def test_facebook_sign_ins_that_do_not_work_say_why(client, web):
    client.put("/api/accounts/keys/instagram", json={"client_id": "app-id", "client_secret": "meta-secret"})

    def refusal() -> str:
        url = client.post("/api/accounts/connect/facebook").json()["url"]
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        page = client.get(f"/api/accounts/callback?state={q['state']}&code=x")
        assert page.status_code == 400
        return page.text

    web.declined = ["pages_manage_posts"]
    assert "these permissions: pages_manage_posts." in refusal()
    web.declined, web.tasks = [], ["ANALYZE"]
    assert "may not create posts" in refusal()
    web.instagrams, web.bare_pages = [], []
    assert "shared no Page" in refusal()
    assert ids(client, "facebook") == []


def test_a_short_goes_to_a_page_as_a_reel(client, web, short):
    link(client, "facebook")
    page = ids(client, "facebook")[1]
    ask(client, short, [page])
    web.fb_status = {"video_status": "processing", "publishing_phase": {"status": "not_started"}}
    tick(client)
    tick(client)
    assert posts(client)[0]["state"] == "sending"
    web.fb_status = {"video_status": "ready", "publishing_phase": {"status": "complete"}}
    tick(client)
    [p] = posts(client)
    assert p["state"] == "posted" and p["url"] == "https://www.facebook.com/reel/v1/"
    assert web.fb_starts == ["/v27.0/page0/video_reels"] and web.fb_file == short["file"].read_bytes()
    [done] = web.fb_finished
    assert done["video_state"] == "PUBLISHED" and done["video_id"] == "v1" and done["auth"] == "Bearer page-token-ig1"
    assert done["description"] == "Hello (big) #hello" and done["title"] == "Chat says hello"


def test_a_short_over_90_seconds_goes_up_as_a_page_video_in_parts(client, web, short):
    link(client, "facebook")
    with client.app.state.ctx.session() as s:
        c = s.get(Clip, short["clip"])
        c.final = {**c.final, "duration": 142.4}
        s.commit()
    ask(client, short, ids(client, "facebook")[:1])
    tick(client)
    assert posts(client)[0]["state"] == "posted" and web.fb_starts == []
    assert web.fb_file == short["file"].read_bytes() and len(web.fb_file) > 60000
    assert web.fb_finished[0]["upload_session_id"] == "s1" and web.fb_finished[0]["description"] == "Hello (big) #hello"


def test_facebook_publishing_is_asked_for_once_when_the_answer_is_lost(client, web, short):
    link(client, "facebook")
    ask(client, short, ids(client, "facebook")[:1])
    web.fb_drops = True
    web.fb_status = {"video_status": "processing", "publishing_phase": {"status": "not_started"}}
    tick(client)
    tick(client)
    assert posts(client)[0]["state"] == "sending" and len(web.fb_finished) == 1
    with client.app.state.ctx.session() as s:
        post = s.query(SocialPost).one()
        post.progress = {**post.progress, "sent": (utcnow() - timedelta(minutes=31)).isoformat()}
        s.commit()
    tick(client)
    assert posts(client)[0]["state"] == "failed" and "may appear twice" in posts(client)[0]["note"]
    assert len(web.fb_finished) == 1


def test_facebook_refusals_are_shown(client, web, short):
    link(client, "facebook")
    a, b, c = ids(client, "facebook")
    ask(client, short, [a])
    web.fb_refuses = True
    tick(client)
    assert posts(client)[0]["note"] == "Facebook refused: bad video"
    web.fb_refuses = False
    web.fb_status = {"video_status": "processing", "processing_phase": {
        "status": "not_started", "error": {"message": "Resolution too low."}}}
    ask(client, short, [b])
    tick(client)
    assert "Resolution too low." in posts(client)[0]["note"]
    web.fb_upload, web.fb_file = "https://example.com/x", b""
    ask(client, short, [c])
    tick(client)
    assert "not its own" in posts(client)[0]["note"] and web.fb_file == b""


# ---- X ---------------------------------------------------------------------------------------------------------------


def test_several_x_accounts_through_one_app(client, web, settings):
    url = link(client, "x")
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert url.startswith("https://x.com/i/oauth2/authorize?") and q["code_challenge_method"] == "S256"
    assert q["redirect_uri"].startswith("http://127.0.0.1:"), "X refuses localhost"
    assert {"tweet.write", "media.write", "offline.access"} <= set(q["scope"].split())
    web.x_user = ("78", "shoutout")
    link(client, "x")
    assert [a["name"] for a in client.get("/api/accounts").json()["accounts"]] == ["@letsconvert", "@shoutout"]
    web.x_scope = "tweet.read users.read"
    url = client.post("/api/accounts/connect/x").json()["url"]
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    page = client.get(f"/api/accounts/callback?state={q['state']}&code=x")
    assert page.status_code == 400 and "Read and write" in page.text


def test_a_short_goes_to_one_x_account_with_a_text_of_its_own(client, web, short, monkeypatch):
    monkeypatch.setattr(posting, "X_PART", 60000)
    link(client, "x")
    web.x_user = ("78", "shoutout")
    link(client, "x")
    link(client, "linkedin")
    one, two = ids(client, "x")
    assert "same video on several" in ask(client, short, [one, two]).json()["error"] and posts(client) == []
    assert "allows 280" in ask(client, short, [one], x_text="y" * 281).json()["error"]
    web.x_state = {"state": "pending", "check_after_secs": 1}
    assert ask(client, short, [one, *ids(client, "linkedin")], x_text="For X").status_code == 200
    assert "same video on several" in ask(client, short, [two]).json()["error"]
    tick(client)
    assert web.x_posts == []
    web.x_state = {"state": "succeeded"}
    tick(client)
    assert web.x_posts == [{"text": "For X", "media": {"media_ids": ["555"]}}]
    assert len(web.x_parts) == 2 and b"".join(web.x_parts) == short["file"].read_bytes()
    assert web.li_posts[0]["commentary"].startswith("Hello")
    assert "https://x.com/letsconvert/status/999" in {p["url"] for p in posts(client)}


def test_x_access_is_renewed_and_the_new_key_is_kept(client, web, short, settings):
    link(client, "x")
    [a] = ids(client, "x")
    token = acc.load_token(settings, a)
    acc.save_token(settings, a, {**token, "expires_at": 0})
    ask(client, short, [a])
    tick(client)
    assert posts(client)[0]["state"] == "posted" and acc.load_token(settings, a)["refresh_token"] == web.x_refresh == "r2"
    acc.save_token(settings, a, {**token, "expires_at": 0})  # a spent one
    with acc.make_http() as http, pytest.raises(acc.SignInNeeded):
        acc.x_access(settings, http, a)


@pytest.mark.parametrize("error, says", [
    ((402, {"title": "CreditsDepleted", "detail": "no credits"}), "Add some in X's developer console"),
    ((403, {"detail": "You are not allowed to create a Post with duplicate content."}), "duplicate content"),
    ((503, {}), "may appear twice")])
def test_x_refusals_say_what_to_do_and_a_post_is_never_paid_for_twice(client, web, short, error, says):
    link(client, "x")
    ask(client, short, ids(client, "x"))
    web.x_error = error
    tick(client)
    tick(client, minutes=60)
    assert posts(client)[0]["state"] == "failed" and says in posts(client)[0]["note"]
    assert len(web.x_posts) == 1


def test_a_lost_answer_from_x_is_not_repeated(client, web, short):
    link(client, "x")
    ask(client, short, ids(client, "x"))
    web.x_drops = True
    tick(client)
    tick(client, minutes=60)
    assert "may appear twice" in posts(client)[0]["note"] and len(web.x_posts) == 1


def test_a_video_x_cannot_use_costs_nothing(client, web, short):
    link(client, "x")
    ask(client, short, ids(client, "x"))
    web.x_state = {"state": "failed", "error": {"message": "Unsupported dimensions"}}
    tick(client)
    assert "Unsupported dimensions" in posts(client)[0]["note"] and web.x_posts == []


def test_text_for_x_is_counted_and_shortened_as_x_does(client):
    assert posting.x_length("abc") == 3 and posting.x_length("నమస్తే") == 6 and posting.x_length("日本") == 4
    assert posting.x_length("a https://example.com/" + "x" * 90) == 25 and posting.x_length("❤️") == 2
    for text, links in (("see letsconvertpdf.com now", 1), ("Free: https://shout-out.me", 1), ("me@example.com", 0),
                        ("One app. In short, 4.5 stars", 0), ("https://a.com/b.", 1)):
        assert posting.x_check(text)["links"] == links, text
    r = client.post("/api/posts/x-check", json={"text": "at shout-out.me"}).json()
    assert r == {"length": 18 + 8, "limit": 280, "links": 1, "price": 0.2} and posting.x_check("hi")["price"] == 0.015

    def text(title, description):
        return posting.x_text(Clip(meta={"title": title, "description": description}))

    assert text("About to pay?", "Photos lie. Ask people.\n\nSearch at https://kiraayasense.com\n\n#PG #Rent #Shorts") \
        == "About to pay?\n\nPhotos lie. Ask people.\n\n#PG #Rent"
    credited = text("Win", "Credit: Ann on Twitch\nOriginal video: https://twitch.tv/v/1\nAnn's channel: https://twitch.tv/ann\n\n"
                    + "Long words. " * 40 + "\n\nMusic: Song by Bo\n\n#a")
    assert credited == "Win\n\nCredit: Ann on Twitch\nOriginal video: https://twitch.tv/v/1\nMusic: Song by Bo\n\n#a"


# ---- additional YouTube channels --------------------------------------------------------------------------------


@pytest.fixture
def second_channel(client, client_file, fake_google, monkeypatch) -> int:  # noqa: F811
    from clipforge import youtube as yt

    connect_main(client, client_file, fake_google)
    monkeypatch.setattr(yt, "fetch_channel", lambda *_a: {"id": "UC2", "title": "Second", "url": "u"})
    link(client, "youtube")
    return ids(client, "youtube")[0]


def test_youtube_gets_the_video_early_with_its_publish_time(client, short, fake_google, second_channel):
    at = (utcnow() + timedelta(hours=5)).replace(microsecond=0)
    ask(client, short, [second_channel], when="at", at=at.isoformat() + "Z")
    tick(client)
    status = fake_google.uploads[-1]["status"]
    assert status["privacyStatus"] == "private" and status["publishAt"] == at.isoformat() + "Z"
    [p] = posts(client)
    assert p["state"] == "set" and p["note"] is None and p["url"].endswith("vid123")
    with client.app.state.ctx.session() as s:
        assert s.get(Clip, short["clip"]).youtube is None, "the main channel's record is not touched"
    assert client.delete(f"/api/posts/{p['id']}").status_code == 200
    assert "publishAt" not in fake_google.updates[-1]["status"]


def test_youtube_now_is_private_first_then_public_and_an_unaudited_project_is_said(client, short, fake_google, second_channel):
    fake_google.locked_private = True
    ask(client, short, [second_channel])
    tick(client)
    assert fake_google.uploads[-1]["status"]["privacyStatus"] == "private"
    assert fake_google.updates[-1]["status"]["privacyStatus"] == "public"
    assert "kept this video private" in posts(client)[0]["note"]


def test_a_really_rendered_short_can_be_posted(client, web, sample_video):
    """The record a real render leaves is the one posting reads."""
    project, clip = finished_project(client, sample_video)
    link(client, "linkedin")
    base = f"/api/projects/{project['id']}/clips/{clip['id']}"
    text = client.get(base + "/post-text").json()
    assert text["text"].startswith(clip["meta"]["title"]) and "#shorts" not in text["text"].lower()
    r = client.post(base + "/posts", json={"account_ids": ids(client, "linkedin"), "when": "now", "confirm": True, **text})
    if clip["final"]["duration"] < 3:
        assert r.status_code == 409 and "takes videos of 3 s" in r.json()["error"]
    else:
        assert r.status_code == 200, r.text


def test_the_worker_starts_and_stops_with_the_app(settings, web):
    settings.posting_interval_seconds = 1
    with TestClient(create_app(settings, configure_logging=False)) as c:
        assert c.app.state.ctx.posting._thread.is_alive()
    assert not c.app.state.ctx.posting._thread.is_alive()


def test_linkedin_text_keeps_hashtags_and_escapes_the_rest():
    assert posting.linkedin_text("a_b @me [x] #one_two https://e.co/a#b") == (
        "a\\_b \\@me \\[x\\] {hashtag|\\#|one\\_two} https://e.co/a\\#b")
