"""The Performance page's API (Phase 12, Stage 3): shape, source labels, too-new Shorts, best and worst,
and an honest empty state."""

from __future__ import annotations

from datetime import timedelta

from clipforge.models import Clip, Project, VideoStat, iso, utcnow

from .test_analytics import client, connect, fake, run_fetch  # noqa: F401  (fixtures)

SOURCES = {"actual", "estimated", "unavailable"}


def add_short(client, video_id, *, public_days=None, scheduled=False, views=None, extra=None, approved=True):
    """A Short on the channel; with `views`, a stored figure as the analytics job would leave it."""
    now = utcnow()
    with client.app.state.ctx.session() as s:
        p = s.query(Project).first()
        if p is None:
            p = Project(title="t", source_kind="local", rights_status="own")
            s.add(p)
            s.flush()
        y = {"video_id": video_id, "uploaded_at": iso(now - timedelta(days=(public_days or 1) + 1)), "privacy": "private"}
        if public_days is not None:
            y.update(privacy="public", published_at=iso(now - timedelta(days=public_days)))
        if scheduled:
            y["publish_at"] = iso(now + timedelta(days=1))
        c = Clip(project_id=p.id, status="exported", review="approved" if approved else "pending", youtube=y,
                 meta={"title": f"Short {video_id}"}, category="funny", score=70)
        s.add(c)
        s.flush()
        if views is not None:
            m = {"views": views, "likes": 5, "averageViewPercentage": 80.0, **(extra or {})}
            s.add(VideoStat(clip_id=c.id, video_id=video_id, day=now.date().isoformat(), metrics=m,
                            sources={k: "actual" if v is not None else "unavailable" for k, v in m.items()}))
        s.commit()
        return c.id


def every_figure_is_labelled(body):
    for name, card in body["cards"].items():
        assert card["source"] in SOURCES, name
    for sh in body["shorts"]:
        assert sh["views_per_day"]["source"] in SOURCES
        for k, src in sh["sources"].items():
            assert src in SOURCES, k


def test_empty_state_shows_nothing_made_up(client):
    body = client.get("/api/analytics/performance").json()
    assert body["has_data"] is False and body["shorts"] == [] and body["best"] == [] and body["series"] == []
    assert body["counts"] == {"generated": 0, "approved": 0, "uploaded": 0, "scheduled": 0, "public": 0}
    for card in body["cards"].values():
        assert card["value"] is None and card["source"] == "unavailable"
    assert body["analytics"]["enabled"] is False


def test_cards_best_worst_and_too_new(client):
    for i, v in enumerate([100, 700, 300, 50, 900, 20]):
        add_short(client, f"v{i}", public_days=10, views=v)
    add_short(client, "fresh", public_days=2, views=5000)  # too new: never in best or worst
    add_short(client, "nodata", public_days=20)  # no figures yet
    add_short(client, "later", scheduled=True, approved=False)
    body = client.get("/api/analytics/performance").json()
    every_figure_is_labelled(body)
    assert body["counts"]["uploaded"] == 9 and body["counts"]["scheduled"] == 1 and body["counts"]["public"] == 8
    assert body["counts"]["approved"] == 8
    views = body["cards"]["views"]
    assert views["value"] == 100 + 700 + 300 + 50 + 900 + 20 + 5000 and views["n"] == 7 and views["source"] == "actual"
    # a figure no Short has is unavailable, not zero
    assert body["cards"]["engagedViews"] == {"value": None, "source": "unavailable", "n": 0, "of": 7}
    assert body["cards"]["swipedAway"]["source"] == "unavailable"
    assert body["cards"]["retention3s"]["value"] is None  # no Short has it yet: unavailable, not 0%
    assert [b["video_id"] for b in body["best"]] == ["v4", "v1", "v2", "v0", "v3"]
    assert [w["video_id"] for w in body["worst"]] == ["v5", "v3", "v0", "v2", "v1"]
    by = {s["video_id"]: s for s in body["shorts"]}
    assert by["fresh"]["too_new"] is True and "fresh" not in [b["video_id"] for b in body["best"]]
    assert by["nodata"]["views_per_day"]["source"] == "unavailable" and by["nodata"]["metrics"] == {}
    assert by["later"]["status"] == "scheduled"  # never shown as published
    assert by["v4"]["views_per_day"]["value"] == 90.0


def test_with_few_shorts_there_is_no_worst_list(client):
    for i in range(3):
        add_short(client, f"v{i}", public_days=10, views=10 * (i + 1))
    body = client.get("/api/analytics/performance").json()
    assert len(body["best"]) == 3 and body["worst"] == []


def test_figures_from_a_real_fetch_reach_the_page(client, settings, tmp_path, fake):  # noqa: F811
    connect(client, settings, tmp_path)
    client.put("/api/analytics/collection", json={"enabled": True})
    add_short(client, "vidA", public_days=10)
    assert run_fetch(client)["job"]["status"] == "done"
    body = client.get("/api/analytics/performance").json()
    assert body["has_data"] and body["cards"]["views"]["value"] == 1000 and len(body["series"]) == 2
    every_figure_is_labelled(body)


def test_the_daily_view_lists_without_starting_anything(client, tmp_path):
    from clipforge.models import Job, Moment

    now = utcnow()
    final = tmp_path / "final.mp4"
    final.write_bytes(b"\0")
    with client.app.state.ctx.session() as s:
        p = Project(title="Stream", source_kind="local", rights_status="own")
        s.add(p)
        s.flush()
        ms = [Moment(project_id=p.id, start=i, end=i + 20, peak=i + 5, category="funny", score=sc, reason="r")
              for i, sc in enumerate([55, 91, 72, 88])]
        s.add_all(ms)
        s.flush()
        s.add_all([
            Clip(project_id=p.id, moment_id=ms[1].id, review="pending", score=91),  # its moment is used
            Clip(project_id=p.id, moment_id=ms[3].id, review="approved", score=88, final={"file": str(final)}),
            Clip(project_id=p.id, review="approved", score=60, final={"file": str(tmp_path / "gone.mp4")}),
            Clip(project_id=p.id, review="approved", score=70, youtube={
                "video_id": "sch", "uploaded_at": iso(now - timedelta(hours=1)),
                "publish_at": iso(now + timedelta(days=1)), "state": "scheduled"}),
        ])
        s.commit()
    jobs_before = len(client.get("/api/jobs").json())
    d = client.get("/api/analytics/daily").json()
    assert [c["score"] for c in d["candidates"]] == [72, 55]  # unused moments, best first
    assert [c["score"] for c in d["review"]] == [91] and d["review_total"] == 1
    assert [c["score"] for c in d["ready"]] == [88]  # rendered file present, not yet on the channel
    assert [x["video_id"] for x in d["scheduled"]] == ["sch"]
    assert d["target"]["per_day"] == 3 and d["target"]["today"] == 0 and "not a quota" in d["target"]["note"]
    assert len(client.get("/api/jobs").json()) == jobs_before  # looking starts nothing
    assert client.put("/api/analytics/daily/target", json={"per_day": 2}).json()["target"]["per_day"] == 2
    assert client.put("/api/analytics/daily/target", json={"per_day": 50}).status_code == 422


def test_the_three_second_card_is_a_percentage(client):
    add_short(client, "a", public_days=10, views=100, extra={"retention3s": 1.1})
    add_short(client, "b", public_days=10, views=100, extra={"retention3s": 0.7})
    add_short(client, "c", public_days=10, views=100)  # no curve from YouTube: left out of the average
    card = client.get("/api/analytics/performance").json()["cards"]["retention3s"]
    assert card["value"] == 90.0 and card["n"] == 2 and card["of"] == 3 and card["source"] == "actual"
