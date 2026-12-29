"""Monetization tracker (Phase 12, Stage 4): threshold arithmetic, the rolling windows, which programmes
apply when, missing figures, the owner's corrections and the "check again" reminder."""

from __future__ import annotations

from datetime import datetime, timedelta

from clipforge import monetization as mon
from clipforge.models import ChannelStat, Clip, Project, iso

from .test_analytics import client  # noqa: F401  (fixture)


def totals(client, **metrics):
    sources = {k: ("estimated" if k in ("subscriberCount", "longformWatchHours_365d", "shortsEngagedViews_90d")
                   else "actual") for k in metrics}
    with client.app.state.ctx.session() as s:
        s.add(ChannelStat(kind="totals", day="2026-12-08", metrics=metrics, sources=sources))
        s.commit()


def by_id(body):
    return {p["id"]: p for p in body["programs"]}


def test_progress_remaining_and_daily_averages():
    p = mon.path_progress(2_500_000, "estimated", 10_000_000, 90, "Shorts")
    assert p["percent"] == 25.0 and p["remaining"] == 7_500_000
    assert p["per_day_now"] == round(2_500_000 / 90, 1) and p["needed_per_day"] == round(10_000_000 / 90, 1)
    assert p["met"] is False
    done = mon.path_progress(12_000_000, "estimated", 10_000_000, 90, "Shorts")
    assert done["percent"] == 100.0 and done["remaining"] == 0 and done["met"] is True
    missing = mon.path_progress(None, "estimated", 4000, 365, "Hours")
    assert missing["source"] == "unavailable" and missing["percent"] is None and missing["remaining"] is None


def test_tracker_uses_stored_figures_with_their_labels(client):
    totals(client, subscriberCount=620, longformWatchHours_365d=1500.0, shortsEngagedViews_90d=3_600_000)
    with client.app.state.ctx.session() as s:
        body = mon.tracker(s, now=datetime(2026, 12, 10))
    progs = by_id(body)
    ypp = progs["ypp"]
    assert ypp["applies"] == "current" and ypp["subscribers"]["current"] == 620
    assert ypp["subscribers"]["source"] == "estimated" and ypp["subscribers"]["remaining"] == 380
    hours, shorts = ypp["paths"]
    assert hours["target"] == 4000 and hours["days"] == 365 and hours["remaining"] == 2500
    assert shorts["target"] == 10_000_000 and shorts["days"] == 90 and shorts["percent"] == 36.0
    assert "engaged views" in shorts["label"] and shorts["source"] == "estimated"
    assert progs["ypp_2027"]["applies"] == "upcoming" and progs["shorts_pool"]["group"] == "ongoing"
    assert progs["expanded"]["paths"][1]["met"] is True  # 3.6M of 3M Shorts views
    assert "does not mean acceptance" in body["disclaimer"]
    assert all(p["source"].startswith("https://support.google.com/youtube/") for p in body["programs"])


def test_after_1_february_2027_the_new_thresholds_apply(client):
    with client.app.state.ctx.session() as s:
        progs = by_id(mon.tracker(s, now=datetime(2027, 2, 1, 12)))
    assert progs["ypp"]["applies"] == "ended" and progs["ypp_2027"]["applies"] == "current"
    assert progs["shorts_pool"]["applies"] == "current"


def test_no_figures_means_unavailable_not_zero(client):
    with client.app.state.ctx.session() as s:
        body = mon.tracker(s, now=datetime(2026, 12, 10))
    assert body["as_of"] is None
    for p in body["programs"]:
        for path in p["paths"]:
            assert path["current"] is None and path["source"] == "unavailable"


def test_uploads_count_only_the_last_90_days(client):
    now = datetime(2026, 12, 10)
    with client.app.state.ctx.session() as s:
        pr = Project(title="t", source_kind="local", rights_status="own")
        s.add(pr)
        s.flush()
        for days in (5, 40, 89, 91, 200):
            s.add(Clip(project_id=pr.id, youtube={"video_id": f"v{days}",
                                                    "published_at": iso(now - timedelta(days=days))}))
        s.commit()
        assert mon.recent_uploads(s, now, 90) == 3
        up = by_id(mon.tracker(s, now=now))["expanded"]["uploads"]
    assert up["current"] == 3 and up["met"] is True and up["source"] == "estimated"


def test_the_owner_corrects_thresholds_and_is_reminded_to_check(client):
    cfg = client.get("/api/analytics/monetization/thresholds").json()
    assert cfg["last_checked"] == "2026-12-08"
    cfg["programs"][0]["paths"][1]["target"] = 12_000_000
    cfg["last_checked"] = "2026-01-01"  # long ago: the tracker asks to check again
    r = client.put("/api/analytics/monetization/thresholds", json=cfg)
    assert r.status_code == 200, r.text
    body = r.json()
    assert by_id(body)["ypp"]["paths"][1]["target"] == 12_000_000 and body["check_again"] is True
    assert by_id(body)["ypp_2027"]["from"] == "2027-02-01"  # dates survive the round trip
    bad = {**cfg, "programs": [{**cfg["programs"][0], "source": "made up"}]}
    assert client.put("/api/analytics/monetization/thresholds", json=bad).status_code == 422
    reset = client.delete("/api/analytics/monetization/thresholds").json()
    assert by_id(reset)["ypp"]["paths"][1]["target"] == 10_000_000
