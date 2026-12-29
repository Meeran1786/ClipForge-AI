"""Deleting original videos and posted Shorts' files, by hand and 24 hours later. Files are real, platforms stand-ins."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clipforge import cleanup
from clipforge.app import create_app
from clipforge.framing import Box, FramePlan
from clipforge.models import Clip, SocialPost, iso, utcnow

from .test_qc_export import wait_ready
from .test_youtube import client_file, connect  # noqa: F401 (fixture)

DAY = timedelta(hours=24)
MINUTE = timedelta(minutes=1)


@pytest.fixture(autouse=True)
def _forget_what_was_asked():
    cleanup._asked.clear()


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings, configure_logging=False)) as c:
        yield c


@pytest.fixture
def linked(client, fake_sources, sample_video):
    """A project downloaded from a link, with one approved and really rendered Short: (project id, clip id)."""
    fake_sources["youtube"].video = sample_video
    r = client.post("/api/projects", json={
        "source": "url", "url": "https://www.youtube.com/watch?v=abc", "rights_status": "own",
        "options": {"min_score": 0, "target_duration": 10}})
    pid = wait_ready(client, r.json()["id"])["id"]
    [clip] = client.get(f"/api/projects/{pid}/clips").json()
    client.patch(f"/api/projects/{pid}/clips/{clip['id']}", json={"review": "approved"})
    render(client, pid)
    return pid, clip["id"]


def render(client, pid: int) -> None:
    r = client.post(f"/api/projects/{pid}/render-final", json={})
    assert r.status_code == 200, r.text
    wait_ready(client, pid)


def tick(client, later: timedelta = timedelta()) -> int:
    ctx = client.app.state.ctx
    return cleanup.tick(ctx.settings, ctx.session, now=utcnow() + later)


def change(client, model, row_id: int, **values) -> None:
    with client.app.state.ctx.session() as s:
        row = s.get(model, row_id)
        for k, v in values.items():
            setattr(row, k, v)
        s.commit()


def source(client, pid: int) -> Path:
    return Path(client.get(f"/api/projects/{pid}").json()["source_path"])


def final_file(client, clip_id: int) -> Path:
    with client.app.state.ctx.session() as s:
        return Path(s.get(Clip, clip_id).final["file"])


def short(client, pid: int) -> dict:
    return client.get(f"/api/projects/{pid}/clips").json()[0]


def post(client, linked, **values) -> int:
    pid, clip_id = linked
    with client.app.state.ctx.session() as s:
        row = SocialPost(**{"clip_id": clip_id, "project_id": pid, "account_id": 1, "platform": "instagram",
                            "account_name": "me", "state": "posted", "due_at": utcnow(), **values})
        s.add(row)
        s.commit()
        return row.id


# ---- originals ---------------------------------------------------------------------------------------------


def test_deleting_an_original_keeps_everything_else_and_final_renders_wait_for_it(client, linked, fake_sources):
    pid, clip_id = linked
    path, final = source(client, pid), final_file(client, clip_id)
    assert client.get("/api/settings/cleanup").json()["originals"][0]["bytes"] == path.stat().st_size
    r = client.delete(f"/api/projects/{pid}/original")
    assert r.status_code == 200, r.text
    assert r.json()["removed_at"] and r.json()["freed"] > 0 and not path.exists()
    assert final.is_file() and client.get(f"/api/projects/{pid}/proxy").status_code == 200
    assert client.delete(f"/api/projects/{pid}/original").status_code == 409, "nothing left to delete"

    for url, body in (("render-final", {}), ("studio/run", {"instruction": "make it punchy"})):
        r = client.post(f"/api/projects/{pid}/{url}", json=body)
        assert r.status_code == 409 and "Download original again" in r.json()["error"]

    # previews can still be changed, and keep their framing
    assert client.patch(f"/api/projects/{pid}/captions", json={"preset": "bold"}).status_code in (200, 422)
    wait_ready(client, pid)

    assert client.post(f"/api/projects/{pid}/original").status_code == 200
    wait_ready(client, pid)
    assert path.is_file() and fake_sources["youtube"].download_calls == 2
    assert client.get(f"/api/projects/{pid}/original").json()["removed_at"] is None
    render(client, pid)
    assert short(client, pid)["final"]["exists"]


def test_the_render_stage_itself_refuses_without_the_original(client, linked):
    pid, clip_id = linked
    client.delete(f"/api/projects/{pid}/original")
    client.app.state.ctx.worker.enqueue("final", project_id=pid, params={"clip_ids": [clip_id]})
    assert "original video was deleted" in wait_ready(client, pid)["status_detail"]


def test_a_changed_video_is_not_taken_as_the_original(client, linked, fake_sources, settings, tmp_path):
    from .test_qc_export import voice_video

    pid, _ = linked
    path = source(client, pid)
    client.delete(f"/api/projects/{pid}/original")
    fake_sources["youtube"].video = voice_video(settings, tmp_path / "longer.mp4", 6.0)
    client.post(f"/api/projects/{pid}/original")
    assert "no longer the same length" in wait_ready(client, pid)["status_detail"]
    assert not path.exists() and client.get(f"/api/projects/{pid}/original").json()["removed_at"]


def test_a_video_from_the_owners_own_disk_is_never_deleted(client, sample_video):
    pid = client.post("/api/projects", json={"source": "local", "path": str(sample_video)}).json()["id"]
    wait_ready(client, pid)
    [clip] = client.get(f"/api/projects/{pid}/clips").json()
    client.patch(f"/api/projects/{pid}/clips/{clip['id']}", json={"review": "approved"})
    render(client, pid)
    client.put("/api/settings/cleanup", json={"originals": True})
    assert client.delete(f"/api/projects/{pid}/original").status_code == 409
    tick(client)
    tick(client, 3 * DAY)
    assert sample_video.is_file()


def test_originals_go_24_hours_after_the_shorts_are_finished_only_when_turned_on(client, linked):
    pid, clip_id = linked
    path = source(client, pid)
    tick(client)
    tick(client, 3 * DAY)
    assert path.is_file(), "off until the owner turns it on"

    client.put("/api/settings/cleanup", json={"originals": True})
    assert tick(client, MINUTE) == 1
    assert client.get(f"/api/projects/{pid}/original").json()["remove_at"]
    tick(client, DAY)
    assert path.is_file(), "not a full day since"
    tick(client, DAY + 2 * MINUTE)
    assert not path.exists() and final_file(client, clip_id).is_file()


def test_an_original_waits_for_unfinished_shorts_and_the_day_starts_again_after_work(client, linked):
    pid, clip_id = linked
    path = source(client, pid)
    client.put("/api/settings/cleanup", json={"originals": True})
    tick(client)
    render(client, pid)  # worked on again
    tick(client, DAY + MINUTE)
    assert path.is_file()
    change(client, Clip, clip_id, title_overlay={"text": "New", "updated_at": iso(utcnow() + DAY)})
    tick(client, 3 * DAY)
    assert path.is_file() and client.get(f"/api/projects/{pid}/original").json()["remove_at"] is None
    r = client.delete(f"/api/projects/{pid}/original")
    assert r.status_code == 409 and "changed since" in r.json()["error"]
    change(client, Clip, clip_id, title_overlay=None, final=None)
    assert "not rendered yet" in client.delete(f"/api/projects/{pid}/original").json()["error"]


def test_a_project_without_finished_shorts_keeps_its_original(client, linked):
    pid, clip_id = linked
    client.put("/api/settings/cleanup", json={"originals": True})
    change(client, Clip, clip_id, review="pending")
    tick(client)
    tick(client, 3 * DAY)
    assert source(client, pid).is_file()


def test_turning_it_off_forgets_the_deletion_time(client, linked):
    pid, _ = linked
    client.put("/api/settings/cleanup", json={"originals": True})
    tick(client)
    client.put("/api/settings/cleanup", json={"originals": False})
    client.put("/api/settings/cleanup", json={"originals": True})
    tick(client, 2 * DAY)
    assert source(client, pid).is_file(), "a new day starts when it is turned on again"


# ---- posted Shorts -------------------------------------------------------------------------------------------


def test_a_posted_short_is_announced_then_deleted_and_its_record_stays(client, linked, settings):
    pid, clip_id = linked
    final = final_file(client, clip_id)
    post(client, linked)
    tick(client)
    tick(client, 2 * DAY)
    assert final.is_file(), "off until the owner turns it on"
    client.put("/api/settings/cleanup", json={"shorts": True})
    tick(client)
    assert short(client, pid)["cleanup"]["remove_at"]
    assert [x["clip_id"] for x in client.get("/api/settings/cleanup").json()["shorts"]] == [clip_id]
    assert client.get(f"/api/projects/{pid}/clips/{clip_id}/final?download=1").status_code == 200
    tick(client, DAY - MINUTE)
    assert final.is_file()
    tick(client, DAY + MINUTE)
    assert not final.exists()
    after = short(client, pid)
    assert after["cleanup"]["removed_at"] and after["final"]["exists"] is False
    assert after["final"]["qc"] and after["meta"]["title"] and after["has_vertical"], "its record and preview stay"
    # rendering "all approved" does not make it again, naming it does
    assert client.post(f"/api/projects/{pid}/render-final", json={}).status_code == 409
    assert client.post(f"/api/projects/{pid}/render-final", json={"clip_ids": [clip_id]}).status_code == 200
    wait_ready(client, pid)
    assert short(client, pid)["cleanup"] is None and final_file(client, clip_id).is_file()


@pytest.mark.parametrize("state", ["scheduled", "sending", "failed", "missed", "set"])
def test_a_short_is_kept_while_any_account_is_not_done(client, linked, state):
    pid, clip_id = linked
    client.put("/api/settings/cleanup", json={"shorts": True})
    post(client, linked)
    other = post(client, linked, account_id=2, state=state, due_at=utcnow() + 9 * DAY)
    tick(client)
    tick(client, 2 * DAY)
    assert final_file(client, clip_id).is_file()
    if state != "set":
        assert client.delete(f"/api/projects/{pid}/clips/{clip_id}/final").status_code == 409
    change(client, SocialPost, other, state="cancelled")
    tick(client)
    tick(client, 2 * DAY)
    assert not final_file(client, clip_id).exists()


def test_a_short_that_was_never_posted_is_kept(client, linked):
    client.put("/api/settings/cleanup", json={"shorts": True})
    tick(client)
    tick(client, 5 * DAY)
    assert final_file(client, linked[1]).is_file()


def test_youtube_has_to_say_the_video_is_public(client, linked, client_file, fake_google):  # noqa: F811
    pid, clip_id = linked
    connect(client, client_file, fake_google)
    client.put("/api/settings/cleanup", json={"shorts": True})
    due = utcnow() + timedelta(hours=2)
    change(client, Clip, clip_id, youtube={"video_id": "vid123", "privacy": "private", "publish_at": iso(due)})
    asked = len(fake_google.requests)
    tick(client)
    assert len(fake_google.requests) == asked, "not asked before its publish time"
    tick(client, timedelta(hours=3))  # YouTube kept it private
    assert short(client, pid)["cleanup"] is None
    fake_google.privacy = "public"
    asked = len(fake_google.requests)
    tick(client, timedelta(hours=3, minutes=5))
    assert len(fake_google.requests) == asked, "asked at most once an hour"
    tick(client, timedelta(hours=5))
    assert short(client, pid)["cleanup"]["remove_at"]
    fake_google.privacy = "private"  # taken back during the day
    tick(client, timedelta(hours=30))
    assert final_file(client, clip_id).is_file() and short(client, pid)["cleanup"] is None
    fake_google.privacy = "public"
    tick(client, timedelta(hours=32))
    tick(client, timedelta(hours=57))
    assert not final_file(client, clip_id).exists()


def test_nothing_is_deleted_while_youtube_cannot_be_asked(client, linked):
    client.put("/api/settings/cleanup", json={"shorts": True})
    change(client, Clip, linked[1], youtube={"video_id": "vid123", "privacy": "public"},
           cleanup={"render": short(client, linked[0])["final"]["rendered_at"], "since": iso(utcnow() - 3 * DAY)})
    from clipforge import youtube as yt

    class Down:
        def close(self): ...

        def get(self, *_a, **_k):
            import httpx
            raise httpx.ConnectError("offline")

    real, yt.make_http = yt.make_http, Down
    try:
        tick(client)
    finally:
        yt.make_http = real
    assert final_file(client, linked[1]).is_file()


def test_a_short_can_be_deleted_by_hand(client, linked):
    pid, clip_id = linked
    r = client.delete(f"/api/projects/{pid}/clips/{clip_id}/final")
    assert r.status_code == 200 and r.json()["cleanup"]["removed_at"]
    assert not final_file(client, clip_id).exists()
    assert client.delete(f"/api/projects/{pid}/original").status_code == 200, "a deleted Short counts as finished"


def test_framing_is_the_same_at_another_size():
    plan = FramePlan("facecam", 1920, 1080, {"t": [0.0], "x": [600.0], "y": [540.0], "cuts": []},
                     Box(1500, 60, 300, 240), bars=(30.0, 30.0))
    small = plan.resized(640, 360)
    assert (small.src_w, small.src_h) == (640, 360) and small.path["x"] == [200.0] and small.path["y"] == [180.0]
    assert small.facecam.to_list() == [500, 20, 100, 80] and small.bars == (10.0, 10.0)
    assert plan.path["x"] == [600.0]
