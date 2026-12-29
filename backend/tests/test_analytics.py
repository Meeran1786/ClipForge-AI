"""YouTube Analytics (Phase 12, Stage 2): separate consent, off by default, fetched only on request and at
most once a day, every figure tagged with its source, nothing made up, and everything deletable."""

from __future__ import annotations

import json
import urllib.parse
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from clipforge import analytics as an
from clipforge import youtube as yt
from clipforge.app import create_app
from clipforge.models import ChannelStat, Clip, Project, VideoStat, iso, utcnow

from .conftest import wait_for

CLIENT = {"installed": {"client_id": "abc.apps.googleusercontent.com", "client_secret": "s3cret",
                        "project_id": "my-clips", "redirect_uris": ["http://localhost"]}}


class FakeAnalytics:
    """Stands in for Google's sign-in, the YouTube Analytics API and channels.list. Nothing leaves this computer."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, dict]] = []
        self.scope = " ".join(an.SCOPES)
        self.quota = False
        self.revoked = False
        self.refuse_optional = False  # YouTube refuses the query while engagedViews/shares are in it
        self.known = {"vidA": 1000, "vidB": 40}  # videos YouTube has figures for (views); others: none yet
        self.subscribers: str | None = "1230"

    def reports(self) -> list[dict]:
        return [q for m, u, q in self.requests if u == an.REPORTS]

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url).split("?")[0]
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(str(request.url)).query))
        self.requests.append((request.method, url, query))
        if url == yt.TOKEN_URL:
            form = dict(urllib.parse.parse_qsl(request.content.decode()))
            if form.get("grant_type") == "refresh_token" and self.revoked:
                return httpx.Response(400, json={"error": "invalid_grant"})
            body = {"access_token": "access-a", "expires_in": 3600, "scope": self.scope}
            if form.get("grant_type") == "authorization_code":
                body["refresh_token"] = "refresh-a"
            return httpx.Response(200, json=body)
        if url == yt.REVOKE_URL:
            self.revoked = True
            return httpx.Response(200)
        if url == an.REPORTS:
            if self.quota:
                return httpx.Response(403, json={"error": {"message": "quota",
                                                           "errors": [{"reason": "quotaExceeded"}]}})
            metrics = query["metrics"].split(",")
            if self.refuse_optional and set(metrics) & an.OPTIONAL:
                return httpx.Response(400, json={"error": {"message": "Unknown identifier (engagedViews)",
                                                           "errors": [{"reason": "badRequest"}]}})
            dims = [d for d in query.get("dimensions", "").split(",") if d]
            heads = [{"name": n} for n in dims + metrics]
            if dims == ["video"]:
                ids = query["filters"].removeprefix("video==").split(",")
                rows = [[v, *[self.known[v] if m == "views" else 3 for m in metrics]] for v in ids if v in self.known]
            elif dims == ["creatorContentType"]:
                values = {"estimatedMinutesWatched": {"SHORTS": 60000, "VIDEO_ON_DEMAND": 120000},
                          "views": {"SHORTS": 2_500_000, "VIDEO_ON_DEMAND": 9000},
                          "engagedViews": {"SHORTS": 1_800_000, "VIDEO_ON_DEMAND": 8000}}
                rows = [[ct, *[values[m][ct] for m in metrics]] for ct in ("SHORTS", "VIDEO_ON_DEMAND")]
            elif dims == ["elapsedVideoTimeRatio"]:
                self.retention_asked = getattr(self, "retention_asked", []) + [query["filters"]]
                if query["filters"].removeprefix("video==") not in self.known:
                    rows = []
                else:  # a Short that loses viewers steadily: 1.2 at the start (replays), 0.2 at the end
                    rows = [[round(x / 100, 2), round(1.2 - x / 100, 3)] for x in range(1, 101)]
            elif dims == ["day"]:
                rows = [["2026-12-06", *[10 for _ in metrics]], ["2026-12-07", *[12 for _ in metrics]]]
            else:
                rows = [[7 if m == "subscribersGained" else 2 for m in metrics]]
            return httpx.Response(200, json={"columnHeaders": heads, "rows": rows})
        if url == f"{yt.API}/channels":
            stats = {"subscriberCount": self.subscribers} if self.subscribers else {"hiddenSubscriberCount": True}
            return httpx.Response(200, json={"items": [{"id": "UC1", "statistics": stats}]})
        raise AssertionError(f"unexpected request to {url}")


@pytest.fixture
def fake(monkeypatch) -> FakeAnalytics:
    f = FakeAnalytics()
    make = lambda: httpx.Client(transport=httpx.MockTransport(f.handler))  # noqa: E731
    monkeypatch.setattr(an, "make_http", make)
    monkeypatch.setattr(yt, "make_http", make)
    return f


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings, configure_logging=False)) as c:
        yield c


def connect(client, settings, tmp_path) -> None:
    path = tmp_path / "client_secret.json"
    path.write_text(json.dumps(CLIENT), encoding="utf-8")
    yt.save_client(settings, path)
    url = client.post("/api/analytics/connect").json()["url"]
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert q["scope"] == "https://www.googleapis.com/auth/yt-analytics.readonly"  # this and nothing else
    page = client.get(f"/api/analytics/callback?state={q['state']}&code=one-time")
    assert page.status_code == 200 and "Analytics connected" in page.text, page.text


def youtube_connected(settings) -> None:
    yt.save_token(settings, {"refresh_token": "refresh-y", "access_token": "access-y", "expires_at": 4e9})


def uploads(client, *video_ids: str, days_ago: int = 30) -> list[int]:
    ids = []
    with client.app.state.ctx.session() as s:
        p = Project(title="t", source_kind="local", rights_status="own")
        s.add(p)
        s.flush()
        for v in video_ids:
            c = Clip(project_id=p.id, status="exported",
                     youtube={"video_id": v, "uploaded_at": iso(utcnow() - timedelta(days=days_ago))})
            s.add(c)
            s.flush()
            ids.append(c.id)
        s.commit()
    return ids


def run_fetch(client, refresh: bool = False) -> dict:
    r = client.post("/api/analytics/fetch", json={"refresh": refresh})
    assert r.status_code == 200, r.text
    body = r.json()
    if body["job_id"]:
        job = wait_for(lambda: (j := client.get(f"/api/jobs/{body['job_id']}").json())["status"]
                       in ("done", "failed", "cancelled") and j)
        body["job"] = job
    return body


def test_off_by_default_and_nothing_is_fetched_while_off(client, settings, tmp_path, fake):
    s = client.get("/api/analytics/summary").json()
    assert s["enabled"] is False and s["connected"] is False and s["videos"] == []
    assert client.post("/api/analytics/fetch").status_code == 409  # neither on nor connected
    connect(client, settings, tmp_path)
    uploads(client, "vidA")
    before = len(fake.requests)
    r = client.post("/api/analytics/fetch")
    assert r.status_code == 409 and "off" in r.json()["error"]
    assert len(fake.requests) == before and fake.reports() == []
    # the stage checks again too: a job queued anyhow fetches nothing while collection is off
    job = client.app.state.ctx.worker.enqueue("analytics")
    done = wait_for(lambda: (j := client.get(f"/api/jobs/{job['id']}").json())["status"] in ("done", "failed") and j)
    assert done["status"] == "failed" and fake.reports() == []
    with client.app.state.ctx.session() as s:
        assert s.query(VideoStat).count() == 0 and s.query(ChannelStat).count() == 0


def test_a_normal_fetch_tags_every_figure_and_keeps_missing_ones_missing(client, settings, tmp_path, fake):
    connect(client, settings, tmp_path)
    client.put("/api/analytics/collection", json={"enabled": True})
    youtube_connected(settings)
    clip_ids = uploads(client, "vidA", "vidB", "vidNew")
    body = run_fetch(client)
    assert body["job"]["status"] == "done", body["job"]
    video_queries = [q for q in fake.reports() if q.get("dimensions") == "video"]
    assert len(video_queries) == 1  # one batched query for all three videos
    assert set(video_queries[0]["filters"].removeprefix("video==").split(",")) == {"vidA", "vidB", "vidNew"}

    s = client.get("/api/analytics/summary").json()
    by = {v["video_id"]: v for v in s["videos"]}
    assert by["vidA"]["metrics"]["views"] == 1000 and by["vidA"]["sources"]["views"] == "actual"
    assert by["vidA"]["clip_id"] == clip_ids[0]
    # YouTube has no figures yet for vidNew: stored as unavailable, never as zero
    assert all(v is None for v in by["vidNew"]["metrics"].values())
    assert set(by["vidNew"]["sources"].values()) == {"unavailable"}
    # "viewed vs swiped away" is not in the API: always unavailable, never estimated
    for v in by.values():
        assert v["metrics"]["swipedAway"] is None and v["sources"]["swipedAway"] == "unavailable"
    assert "swipedAway" in s["not_in_api"]
    # the subscriber total is rounded by YouTube, so it is labelled an estimate; 28-day gains are exact
    assert s["totals"]["metrics"]["subscriberCount"] == 1230
    assert s["totals"]["sources"]["subscriberCount"] == "estimated"
    assert s["totals"]["sources"]["subscribersGained_28d"] == "actual"
    # what the Partner Program counts, split by type; YouTube's "qualified" count is its own: estimated
    assert s["totals"]["metrics"]["longformWatchHours_365d"] == 2000.0  # 120,000 min; Shorts hours left out
    assert s["totals"]["metrics"]["shortsEngagedViews_90d"] == 1_800_000
    assert s["totals"]["sources"]["shortsEngagedViews_90d"] == "estimated"
    assert [d["day"] for d in s["series"]] == ["2026-12-06", "2026-12-07"]
    assert s["state"]["last_fetch"] and not s["state"].get("last_error")


def test_at_most_one_fetch_a_day_unless_refreshed(client, settings, tmp_path, fake):
    connect(client, settings, tmp_path)
    client.put("/api/analytics/collection", json={"enabled": True})
    uploads(client, "vidA")
    assert run_fetch(client)["job"]["status"] == "done"
    n = len(fake.reports())
    again = run_fetch(client)
    assert again == {"cached": True, "job_id": None} and len(fake.reports()) == n
    fresh = run_fetch(client, refresh=True)
    assert fresh["job"]["status"] == "done" and len(fake.reports()) > n
    with client.app.state.ctx.session() as s:
        assert s.query(VideoStat).count() == 1  # the same day's figures are updated, not duplicated


def test_metrics_youtube_will_not_give_are_marked_unavailable(client, settings, tmp_path, fake):
    connect(client, settings, tmp_path)
    client.put("/api/analytics/collection", json={"enabled": True})
    uploads(client, "vidA")
    fake.refuse_optional = True
    assert run_fetch(client)["job"]["status"] == "done"
    v = client.get("/api/analytics/summary").json()["videos"][0]
    assert v["metrics"]["views"] == 1000 and v["sources"]["views"] == "actual"
    for m in an.OPTIONAL:
        assert v["metrics"][m] is None and v["sources"][m] == "unavailable"


def test_a_quota_error_fails_the_fetch_and_keeps_stored_figures(client, settings, tmp_path, fake):
    connect(client, settings, tmp_path)
    client.put("/api/analytics/collection", json={"enabled": True})
    uploads(client, "vidA")
    assert run_fetch(client)["job"]["status"] == "done"
    fake.quota = True
    job = run_fetch(client, refresh=True)["job"]
    assert job["status"] == "failed" and "limit" in job["error"]
    s = client.get("/api/analytics/summary").json()
    assert s["videos"][0]["metrics"]["views"] == 1000  # yesterday's (here: earlier) figures stay
    assert "limit" in s["state"]["last_error"]


def test_revoked_consent_asks_to_connect_again(client, settings, tmp_path, fake):
    connect(client, settings, tmp_path)
    client.put("/api/analytics/collection", json={"enabled": True})
    uploads(client, "vidA")
    token = an.load_token(settings)
    token["expires_at"] = 0  # make it renew, which Google now refuses
    an.save_token(settings, token)
    fake.revoked = True
    job = run_fetch(client)["job"]
    assert job["status"] == "failed" and "Connect it again" in job["error"]
    assert fake.reports() == []


def test_the_sign_in_must_grant_analytics(client, settings, tmp_path, fake):
    fake.scope = "openid"
    path = tmp_path / "client_secret.json"
    path.write_text(json.dumps(CLIENT), encoding="utf-8")
    yt.save_client(settings, path)
    url = client.post("/api/analytics/connect").json()["url"]
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    page = client.get(f"/api/analytics/callback?state={q['state']}&code=one-time")
    assert "not connected" in page.text and an.load_token(settings) is None


def test_hidden_or_missing_subscriber_total_is_unavailable(client, settings, tmp_path, fake):
    connect(client, settings, tmp_path)
    client.put("/api/analytics/collection", json={"enabled": True})
    # without the YouTube connection there is no total: unavailable, not zero
    assert run_fetch(client)["job"]["status"] == "done"
    t = client.get("/api/analytics/summary").json()["totals"]
    assert t["metrics"]["subscriberCount"] is None and t["sources"]["subscriberCount"] == "unavailable"
    assert "Settings → YouTube channel" in t["metrics"]["subscriberCount_why"]  # it says why
    assert not [u for _m, u, _q in fake.requests if u == f"{yt.API}/channels"]
    youtube_connected(settings)
    fake.subscribers = None  # the channel hides its count
    assert run_fetch(client, refresh=True)["job"]["status"] == "done"
    assert [u for _m, u, _q in fake.requests if u == f"{yt.API}/channels"]
    t = client.get("/api/analytics/summary").json()["totals"]
    assert t["metrics"]["subscriberCount"] is None and t["sources"]["subscriberCount"] == "unavailable"
    assert "hides its subscriber count" in t["metrics"]["subscriberCount_why"]


def test_retention_at_three_seconds(client, settings, tmp_path, fake):
    connect(client, settings, tmp_path)
    client.put("/api/analytics/collection", json={"enabled": True})
    ids = uploads(client, "vidA", "vidB", "vidNew", "vidShort")
    with client.app.state.ctx.session() as s:
        for cid, d in zip(ids, (30.0, 60.0, 30.0, 2.0)):
            s.get(Clip, cid).final = {"duration": d}
        s.commit()
    assert run_fetch(client)["job"]["status"] == "done"
    by = {v["video_id"]: v for v in client.get("/api/analytics/summary").json()["videos"]}
    # 3 s of a 30 s Short is 10% in: the curve reads 1.2 - 0.10
    assert by["vidA"]["metrics"]["retention3s"] == 1.1 and by["vidA"]["sources"]["retention3s"] == "actual"
    assert by["vidB"]["metrics"]["retention3s"] == 1.15  # 3 s of 60 s is 5% in
    # no views yet, or under 3 s long: not asked, and unavailable rather than zero
    assert by["vidNew"]["metrics"]["retention3s"] is None and by["vidNew"]["sources"]["retention3s"] == "unavailable"
    assert by["vidShort"]["metrics"]["retention3s"] is None
    assert sorted(fake.retention_asked) == ["video==vidA", "video==vidB"]  # one query per Short with views
    assert an.retention_point(30) == 0.1 and an.retention_point(2.5) is None and an.retention_point(None) is None


def test_delete_all_removes_every_figure_and_disconnect_forgets_the_token(client, settings, tmp_path, fake):
    connect(client, settings, tmp_path)
    client.put("/api/analytics/collection", json={"enabled": True})
    clip_ids = uploads(client, "vidA", "vidB")
    assert run_fetch(client)["job"]["status"] == "done"
    r = client.delete("/api/analytics").json()
    assert r["deleted"]["video_stats"] == 2 and r["deleted"]["channel_stats"] >= 3
    assert r["videos"] == [] and r["series"] == [] and r["totals"] is None and r["state"] == {}
    with client.app.state.ctx.session() as s:
        assert s.query(VideoStat).count() == 0 and s.query(ChannelStat).count() == 0
        assert all(s.get(Clip, i).youtube["video_id"] for i in clip_ids)  # the Shorts themselves are untouched
    assert r["enabled"] is True  # deleting figures does not change the owner's choices
    client.post("/api/analytics/disconnect")
    assert an.load_token(settings) is None and fake.revoked


def test_too_new_shorts_are_flagged(client, settings, tmp_path, fake):
    connect(client, settings, tmp_path)
    client.put("/api/analytics/collection", json={"enabled": True})
    uploads(client, "vidA", days_ago=2)
    run_fetch(client)
    assert client.get("/api/analytics/summary").json()["videos"][0]["too_new"] is True


def test_real_google_stays_blocked_in_tests(settings):
    with pytest.raises(AssertionError, match="must not reach Google"):
        an.make_http()
