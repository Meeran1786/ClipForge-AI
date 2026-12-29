"""Thumbnails (11.4): ranking measured on synthetic frames, candidates that are real frames of the Short,
the design drawn where asked with the logo, YouTube's file rules, the export, and thumbnails.set sent
once when asked and a refusal reported, not retried."""

from __future__ import annotations

import subprocess

import cv2
import numpy as np
import pytest

from clipforge import thumbnails as th
from clipforge.media import read_frames
from clipforge.models import Clip, Project, iso, utcnow

from .test_youtube import CLIENT, client, client_file, connect  # noqa: F401  (fixtures)


def textured(bright=128, blur=0):
    rng = np.random.default_rng(1)
    frame = np.clip(rng.normal(bright, 40, (640, 360, 3)), 0, 255).astype(np.uint8)
    return cv2.GaussianBlur(frame, (0, 0), blur) if blur else frame


def test_ranking_on_synthetic_frames():
    sharp = th.measure(textured(), [(100, 100, 120, 120)], covered=None)
    blurred = th.measure(textured(blur=6), [(100, 100, 120, 120)], covered=None)
    dark = th.measure(textured(bright=25), [(100, 100, 120, 120)], covered=None)
    no_face = th.measure(textured(), [], covered=None)
    small_face = th.measure(textured(), [(10, 10, 20, 20)], covered=None)
    captioned = th.measure(textured(), [(100, 100, 120, 120)], covered="caption on screen")
    assert sharp["score"] > max(blurred["score"], dark["score"], no_face["score"], captioned["score"])
    assert "blurred" in blurred["notes"] and "dark" in dark["notes"] and "no face" in no_face["notes"]
    assert "small face" in small_face["notes"] and "caption on screen" in captioned["notes"]
    assert small_face["parts"]["face"] < sharp["parts"]["face"] == 10.0
    assert sharp["notes"] == [] and 0 <= sharp["score"] <= 100


def test_sample_times_stay_inside_the_short():
    times = th.sample_times(30)
    assert len(times) == th.CANDIDATES and 1.5 <= min(times) and max(times) <= 28.5
    assert th.sample_times(0) == [] and th.caption_on(2.0, [{"start": 1, "end": 3}])


@pytest.fixture
def vertical_video(settings, tmp_path):
    if not settings.ffmpeg:
        pytest.skip("FFmpeg is not installed")
    out = tmp_path / "final" / "short.mp4"
    out.parent.mkdir()
    subprocess.run([settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", "testsrc2=s=360x640:r=30:d=4", "-c:v", "libx264", "-preset", "ultrafast", str(out)],
                   check=True, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return out


def test_every_candidate_is_a_real_frame_of_the_short(settings, vertical_video, tmp_path):
    found = th.candidates(settings, vertical_video, (360, 640), 4.0, [{"start": 0, "end": 2, "text": "x"}],
                          None, tmp_path / "c", n=5, title_until=0.5)
    assert len(found) == 5 and [c["score"] for c in found] == sorted((c["score"] for c in found), reverse=True)
    for c in found:
        img = cv2.imread(str(tmp_path / "c" / c["file"]))
        real = next(iter(read_frames(settings, vertical_video, c["t"], c["t"] + 0.2, 30, (360, 640))))
        assert img.shape == real.shape and float(np.mean(cv2.absdiff(img, real))) < 4  # only JPEG loss
        assert ("caption on screen" in c["notes"]) == (0.5 <= c["t"] < 2)
        assert ("opening title on screen" in c["notes"]) == (c["t"] < 0.5)


def test_the_design_is_drawn_where_asked_with_the_logo(settings, tmp_path):
    frame = tmp_path / "frame.jpg"
    cv2.imwrite(str(frame), np.full((1920, 1080, 3), 90, np.uint8))
    logo = tmp_path / "logo.png"
    cv2.imwrite(str(logo), np.dstack([np.zeros((60, 60, 2), np.uint8), np.full((60, 60), 255, np.uint8),
                                      np.full((60, 60), 255, np.uint8)]))  # pure red, opaque
    plain = th.render(settings, frame, th.Design(t=0), "landscape", tmp_path / "plain.jpg")
    assert plain["lines"] == []
    design = th.Design(t=0, text="what happened next is wild", position="top", text_color="#FFFF00")
    for fmt, (w, h) in th.SIZES.items():
        made = th.render(settings, frame, design, fmt, tmp_path / f"{fmt}.jpg", logo)
        img = cv2.imread(str(tmp_path / f"{fmt}.jpg"))
        assert img.shape[:2] == (h, w) and made["bytes"] <= th.MAX_BYTES == 2 * 1024 * 1024
        yellow = (img[:, :, 2] > 200) & (img[:, :, 1] > 200) & (img[:, :, 0] < 90)
        rows = np.where(yellow.any(axis=1))[0]
        assert len(rows) and rows.max() < h * 0.5  # text in the top half
        margin, side = round(h * 0.05), round(h * 0.12)  # the logo: 12% of the height, inside a 5% margin
        cy, cx = h - margin - side // 2, w - margin - side // 2
        b, g, r = img[cy - 5:cy + 5, cx - 5:cx + 5].reshape(-1, 3).mean(axis=0)
        assert r > 200 and g < 60 and b < 60  # the logo, bottom right, away from the text at the top
    assert not (tmp_path / "landscape.txt").exists()  # the text file is cleaned up
    with pytest.raises(ValueError):
        th.Design(t=0, font="Comic Sans")


@pytest.fixture
def short(client, vertical_video):  # noqa: F811
    with client.app.state.ctx.session() as s:
        p = Project(title="thumbs", source_kind="local", rights_status="own", options={})
        s.add(p)
        s.flush()
        c = Clip(project_id=p.id, status="final", review="approved", duration=4.0, rank=1,
                 captions={"lines": [{"start": 0.0, "end": 1.0, "text": "hello"}]},
                 meta={"title": "A title", "description": "d", "hashtags": ["#Shorts"], "pinned_comment": "q"},
                 final={"file": str(vertical_video), "width": 360, "height": 640, "duration": 4.0,
                        "rendered_at": iso(utcnow()), "qc": {"passed": True, "checks": []}})
        s.add(c)
        s.commit()
        return p.id, c.id


def test_candidates_design_and_export_through_the_api(client, short, settings):  # noqa: F811
    pid, cid = short
    base = f"/api/projects/{pid}/clips/{cid}/thumbnail"
    assert client.get(base).json()["candidates"] == []
    out = client.post(f"{base}/candidates").json()
    assert len(out["candidates"]) >= 5 and out["stale"] is False
    first = out["candidates"][0]
    assert client.get(f"{base}/frames/{first['file']}").status_code == 200
    assert client.get(f"{base}/frames/..%5Cclipforge.db").status_code == 404
    assert client.put(base, json={"t": first["t"], "logo": "logo_missing.png"}).status_code == 422
    made = client.put(base, json={"t": first["t"], "text": "Wait for it"}).json()
    assert made["design"]["text"] == "Wait for it" and set(made["files"]) == {"landscape", "vertical"}
    img = client.get(f"/api/projects/{pid}/clips/{cid}/thumbnail.jpg?format=landscape")
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
    assert client.put(base, json={"t": 1.234}).status_code == 200  # any moment, taken from the render
    assert client.put(base, json={"t": 99}).status_code == 422
    r = client.post(f"/api/projects/{pid}/export", json={"clip_ids": [cid]})
    assert r.status_code == 200, r.text
    exported = settings.exports_dir
    names = {p.name for p in exported.rglob("*.jpg")}
    assert any(n.endswith("_thumbnail.jpg") for n in names) and any(n.endswith("_thumbnail_vertical.jpg") for n in names)


def test_thumbnails_set_is_sent_once_and_a_refusal_is_reported(client, client_file, fake_google, short):  # noqa: F811
    pid, cid = short
    base = f"/api/projects/{pid}/clips/{cid}/thumbnail"
    assert client.post(f"{base}/youtube").status_code == 409  # not uploaded yet
    with client.app.state.ctx.session() as s:
        s.get(Clip, cid).youtube = {"video_id": "vid123", "privacy": "private"}
        s.commit()
    assert "Make the thumbnail first" in client.post(f"{base}/youtube").json()["error"]
    client.post(f"{base}/candidates")
    client.put(base, json={"t": 2.0, "text": "x"})
    connect(client, client_file, fake_google)
    fake_google.refuse_thumbnail = True
    r = client.post(f"{base}/youtube")
    assert r.status_code == 409 and "did not take the thumbnail" in r.json()["error"]
    sent = [u for u in fake_google.requests if "thumbnails/set" in u[1]]
    assert len(sent) == 1  # refused once: not retried
    assert client.get(base).json()["youtube"]["status"] == "refused"
    fake_google.refuse_thumbnail = False
    assert client.post(f"{base}/youtube").status_code == 200
    assert fake_google.thumbnails[0][0] == "vid123" and fake_google.thumbnails[0][1] <= 2 * 1024 * 1024
    assert client.get(base).json()["youtube"]["status"] == "sent"
