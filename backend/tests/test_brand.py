"""Brand kit (11.6): profiles kept across restarts and reused, a bad logo refused, deleting one in use asks
first, the watermark placed off faces and text (or left off with the reason), the title tone sent to the
AI, and renders without a profile unchanged."""

from __future__ import annotations

import subprocess
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient

from clipforge import brand as br
from clipforge.app import create_app
from clipforge.framing import Box
from clipforge.models import Clip
from clipforge.title_overlay import Obstacle

from .test_qc_export import client, wait_ready  # noqa: F401  (fixture)
from .test_title_overlay import final_file, frame_at


def png(colour=(0, 0, 255), size=(60, 120)) -> bytes:
    img = np.zeros((size[0], size[1], 4), np.uint8)
    img[..., :3], img[..., 3] = colour, 255
    return cv2.imencode(".png", img)[1].tobytes()


def test_the_watermark_goes_to_a_clear_corner_or_is_left_off():
    mark = br.Watermark(corner="top_right", size=100)
    placed = br.place_watermark(mark, 2.0, [], [])
    assert placed["shown"] and placed["corner"] == "top_right" and placed["note"] is None
    x, y, w, h = placed["box"]
    assert (w, h) == (200, 100) and x + w == 1080 - br.MARGIN and y == br.MARGIN
    face = [[Box(800, 20, 200, 200)]]  # a face in the top right in one sampled frame
    moved = br.place_watermark(mark, 2.0, [], face)
    assert moved["corner"] == "top_left" and "not clear (a face)" in moved["note"]
    credit = Obstacle(Box(30, 30, 300, 60), "creator credit")
    lower = br.place_watermark(mark, 2.0, [credit], face)
    assert lower["corner"] == "bottom_left" and lower["box"][1] + lower["box"][3] < 0.78 * 1920
    band = Obstacle(Box(0, 1300, 1080, 200), "captions")
    none = br.place_watermark(mark, 2.0, [credit, band], [[Box(800, 20, 200, 200)], [Box(30, 1250, 300, 200)]])
    assert none["shown"] is False and "Left off" in none["note"]


def test_no_profile_leaves_the_drawer_as_it_is():
    draw = lambda f, t: f  # noqa: E731
    assert br.with_watermark(draw, None, None, 540) is draw
    assert br.with_watermark(draw, {"shown": False}, np.zeros((4, 4, 4), np.uint8), 540) is draw
    logo = np.zeros((50, 100, 4), np.uint8)
    logo[..., 2], logo[..., 3] = 255, 255
    drawn = br.with_watermark(draw, {"shown": True, "box": [40, 40, 200, 100], "opacity": 50}, logo, 1080)
    out = drawn(np.zeros((1920, 1080, 3), np.uint8), 0.0)
    assert 120 <= out[90, 140, 2] <= 135 and out[90, 140, 1] == 0 and out[500, 500].sum() == 0  # half-strength red


def test_profiles_are_kept_reused_and_a_bad_logo_is_refused(client, settings):  # noqa: F811
    r = client.post("/api/brand", json={"name": "  Main   channel ", "caption_preset": "bold", "highlight_color": "#22FF88",
                                        "layout": "full", "title_tone": "dry humour", "watermark": {"corner": "top_left"}})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    assert r.json()["name"] == "Main channel"
    assert r.json()["fills"] == {"caption_style": {"preset": "bold", "highlight_color": "#22FF88"}, "layout": "full"}
    assert client.post("/api/brand", json={"name": "x", "caption_font": "Comic Sans"}).status_code == 422
    assert client.post("/api/brand", json={"name": "x", "caption_preset": "nope"}).status_code == 422
    logo = f"/api/brand/{pid}/logo"
    assert client.post(logo, files={"file": ("l.png", b"not an image", "image/png")}).status_code == 422
    assert client.post(logo, files={"file": ("l.gif", png(), "image/gif")}).status_code == 422
    big = b"\x89PNG" + b"\0" * (br.MAX_LOGO + 10)
    assert "over 5 MB" in client.post(logo, files={"file": ("l.png", big, "image/png")}).json()["error"]
    ok = client.post(logo, files={"file": ("l.png", png(), "image/png")})
    assert ok.status_code == 200 and ok.json()["has_logo"]
    assert client.patch(f"/api/brand/{pid}", json={"title_tone": "calm"}).json()["title_tone"] == "calm"
    with TestClient(create_app(settings, configure_logging=False)) as again:  # a restart
        [kept] = again.get("/api/brand").json()
        assert kept["name"] == "Main channel" and kept["has_logo"] and kept["watermark"]["corner"] == "top_left"
        assert again.get(logo).status_code == 200


def test_deleting_a_profile_in_use_asks_first(client, sample_video, settings):  # noqa: F811
    pid = client.post("/api/brand", json={"name": "Kit"}).json()["id"]
    client.post(f"/api/brand/{pid}/logo", files={"file": ("l.png", png(), "image/png")})
    project = client.post("/api/projects", json={"source": "local", "path": str(sample_video), "rights_status": "own",
                                                 "options": {"brand_profile_id": pid}}).json()
    wait_ready(client, project["id"])
    assert client.get("/api/brand").json()[0]["used_by"] == [{"id": project["id"], "title": project["title"]}]
    r = client.delete(f"/api/brand/{pid}")
    assert r.status_code == 409 and "Used by 1 project" in r.json()["error"]
    assert client.delete(f"/api/brand/{pid}?confirm=true").json()["projects_cleared"] == [project["id"]]
    assert client.get(f"/api/projects/{project['id']}").json()["options"]["brand_profile_id"] is None
    assert not br.brand_dir(settings, pid).exists() and client.get("/api/brand").json() == []
    bad = {**client.get(f"/api/projects/{project['id']}").json()["options"], "brand_profile_id": pid}
    assert client.patch(f"/api/projects/{project['id']}/options", json=bad).status_code == 422


def test_the_title_tone_goes_to_the_ai():
    from clipforge import metadata as md

    src = md.Source(title="t", original_title=None, creator=None, channel=None, platform="local", url=None,
                    rights_status="own", tone="dry humour, no hype")
    clip = md.ClipText(1, "funny", None, "hello", 10.0)
    assert "The creator wants this tone: dry humour, no hype." in md.task([clip], src)
    src.tone = None
    assert "tone" not in md.task([clip], src)


def test_the_final_short_carries_the_watermark_only_with_a_profile(client, settings, tmp_path):  # noqa: F811
    video = tmp_path / "game.mp4"
    subprocess.run([settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "color=c=0x202020:s=1280x720:r=30:d=12", "-f", "lavfi", "-i", "sine=f=440:d=12", "-c:v",
                    "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(video)], check=True)
    body = {"source": "local", "path": str(video), "rights_status": "own",
            "options": {"min_score": 0, "target_duration": 10, "duration_mode": "strict", "part_labels": False}}
    project = wait_ready(client, client.post("/api/projects", json=body).json()["id"])
    [clip] = client.get(f"/api/projects/{project['id']}/clips").json()
    with client.app.state.ctx.session() as s:
        row = s.get(Clip, clip["id"])
        row.segments, row.start, row.end, row.duration = [[0.5, 8.5]], 0.5, 8.5, 8.0
        s.commit()
    client.patch(f"/api/projects/{project['id']}/clips/{clip['id']}", json={"review": "approved"})
    client.post(f"/api/projects/{project['id']}/render-final", json={})
    wait_ready(client, project["id"])
    [clip] = client.get(f"/api/projects/{project['id']}/clips").json()
    assert clip["final"]["watermark"] is None  # no profile: nothing added
    plain = frame_at(settings, Path(final_file(client, clip["id"])), 4.0, tmp_path)

    pid = client.post("/api/brand", json={"name": "Kit", "watermark": {"corner": "top_right", "size": 100,
                                                                         "opacity": 100}}).json()["id"]
    client.post(f"/api/brand/{pid}/logo", files={"file": ("l.png", png((0, 0, 255), (50, 100)), "image/png")})
    options = {**project["options"], "brand_profile_id": pid}
    assert client.patch(f"/api/projects/{project['id']}/options", json=options).status_code == 200
    wait_ready(client, project["id"])
    client.patch(f"/api/projects/{project['id']}/clips/{clip['id']}", json={"review": "approved"})
    client.post(f"/api/projects/{project['id']}/render-final", json={})
    wait_ready(client, project["id"])
    [clip] = client.get(f"/api/projects/{project['id']}/clips").json()
    mark = clip["final"]["watermark"]
    assert mark["shown"] and mark["corner"] == "top_right", mark
    x, y, w, h = mark["box"]
    branded = frame_at(settings, Path(final_file(client, clip["id"])), 4.0, tmp_path)
    b, g, r = branded[y + h // 2, x + w // 2].astype(int)
    assert r > 200 and g < 70 and b < 70  # the red logo, in its corner
    assert np.abs(branded[960, 540].astype(int) - plain[960, 540].astype(int)).max() < 12  # the rest unchanged
