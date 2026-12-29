"""Opening title: timing, layout clear of everything else, the caption-file events, the logo, and real renders."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from clipforge import title_overlay as to
from clipforge.app import create_app
from clipforge.captions import FRAME_H, PLATFORM_UI_ZONE, SAFE_WIDTH
from clipforge.framing import Box, caption_band

from .test_qc_export import wait_ready

CAPTIONS = to.Obstacle(caption_band(60, 88, 7), "captions")
EVENT = re.compile(r"^Dialogue: \d+,(\d+:\d\d:\d\d\.\d\d),(\d+:\d\d:\d\d\.\d\d),(Title|TitleSub|TitleShape),", re.M)


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings, configure_logging=False)) as c:
        yield c


def spans(ass: str) -> list[tuple[str, str, str]]:
    return EVENT.findall(ass)


def seconds(stamp: str) -> float:
    h, m, s = stamp.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def layout(**kw) -> to.Layout:
    spec = to.TitleOverlay(**{"text": "Speed's robbery went wrong", **kw})
    out = to.place(spec, 20.0, [CAPTIONS])
    assert out is not None
    return out


# ---- on and off --------------------------------------------------------------------------------


def test_no_title_when_empty_or_turned_off():
    assert to.place(to.TitleOverlay(text=""), 20.0, []) is None
    assert to.place(to.TitleOverlay(text="   "), 20.0, []) is None
    assert to.place(to.TitleOverlay(text="Hello", enabled=False), 20.0, []) is None
    assert to.spec_of(None).active() is False
    assert to.add_to_ass("[Events]\n", None) == "[Events]\n"


def test_default_duration_is_exactly_three_seconds():
    assert to.TitleOverlay().seconds == 3.0
    ass = to.add_to_ass("[V4+ Styles]\nStyle: Caption,x\n\n[Events]\nFormat: x\n", layout())
    times = spans(ass)
    assert times and min(seconds(a) for a, _, _ in times) == 0.0
    assert max(seconds(b) for _, b, _ in times) == 3.0, "the last title event ends at 3.00 s"
    assert "Style: Title," in ass and ass.index("Style: Title,") < ass.index("[Events]")


@pytest.mark.parametrize("length,wanted,expected", [(20.0, 4.5, 4.5), (20.0, 0.5, 0.5), (2.2, 3.0, 2.2)])
def test_custom_duration_and_never_past_the_clip(length, wanted, expected):
    spec = to.TitleOverlay(text="Wait for it", seconds=wanted)
    lay = to.place(spec, length, [])
    ass = to.add_to_ass("[Events]\n", lay)
    assert max(seconds(b) for _, b, _ in spans(ass)) == pytest.approx(expected, abs=0.005)
    # the stages join up with no gap, so the title never blinks
    title = sorted((seconds(a), seconds(b)) for a, b, k in spans(ass) if k == "Title")
    assert all(abs(b1 - a2) < 0.005 for (_, b1), (a2, _) in zip(title, title[1:]))


def test_out_of_range_values_are_refused():
    for bad in ({"seconds": 0.2}, {"seconds": 11}, {"size": 20}, {"font": "Comic Sans"}, {"text_color": "red"},
                {"position": "left"}, {"animation_in": "spin"}):
        with pytest.raises(ValueError):
            to.TitleOverlay(text="x", **bad)


# ---- placement --------------------------------------------------------------------------------


@pytest.mark.parametrize("position", ["top", "centre", "bottom"])
def test_each_position_stays_clear_of_captions_and_youtube(position):
    lay = layout(position=position, subtitle="He had one job")
    b = lay.box
    assert lay.zone == position, lay.note
    assert b.overlap(CAPTIONS.box) == 0
    assert b.y >= to.TOP_LIMIT - 0.5, "below the PART label area"
    assert b.y1 <= PLATFORM_UI_ZONE * FRAME_H, "above YouTube's channel name and title"
    assert b.w <= (to.TOP_WIDTH if b.y1 <= FRAME_H * to.BUTTONS_FROM else SAFE_WIDTH) + 1


def test_a_long_title_wraps_then_shrinks_to_fit():
    lay = layout(text="This is the moment the whole lobby realised the heist plan was a disaster", size=120)
    assert 1 <= len(lay.block.lines) <= to.MAX_LINES
    assert lay.block.size <= 120 and lay.box.overlap(CAPTIONS.box) == 0
    assert all(w for w in lay.block.lines)


def test_the_title_moves_off_a_face_and_says_so():
    face = Box(300, 380, 480, 360)  # a big face in the top third, in every sample
    spec = to.TitleOverlay(text="He did not see it coming", position="top")
    lay = to.place(spec, 20.0, [CAPTIONS], faces=[[face]] * 10)
    assert lay.zone != "top" and lay.face_share == 0
    assert "face" in (lay.note or "")
    from clipforge.framing import FACE_OVERLAP

    # the same rule as captions: face boxes already carry a margin, and only an edge may be touched
    assert lay.box.overlap(face) <= FACE_OVERLAP * face.area


def test_label_credit_and_story_items_are_kept_clear():
    placement = {"caption_position": 60, "label": {"text": "PART 1/2", "x": 540, "y": 163},
                 "tag": {"text": "@Streamer", "x": 150, "y": 86}}
    story = {"lines": [], "cards": [{"id": "c", "text": "earlier", "at": 0.5, "seconds": 2}],
             "stickers": [{"id": "s", "sticker": "no_way", "at": 1.0, "seconds": 1.6}]}
    blockers = to.obstacles(placement, 88, 7, [{"start": 0.2}], story, 3.0)
    assert {o.what for o in blockers} == {"captions", "PART label", "creator credit", "story card", "sticker"}
    lay = to.place(to.TitleOverlay(text="Clutch or kick", position="centre"), 20.0, blockers)
    assert not any(lay.box.overlap(o.box) > 0 for o in blockers)


def test_captions_that_only_start_after_the_title_do_not_push_it():
    blockers = to.obstacles({"caption_position": 60, "label": None, "tag": None}, 88, 7, [{"start": 3.4}],
                            {"lines": [], "cards": [], "stickers": []}, 3.0)
    assert blockers == []


# ---- animation --------------------------------------------------------------------------------


def test_entry_and_exit_animations_are_written_as_libass_tags():
    pop = to.add_to_ass("[Events]\n", layout(animation_in="pop", animation_out="fade"))
    assert "\\fscx70\\fscy70\\t(0," in pop and "\\fad(0,300)" in pop
    slide = to.add_to_ass("[Events]\n", layout(animation_in="slide", animation_out="slide"))
    assert "\\move(540," in slide
    still = to.add_to_ass("[Events]\n", layout(animation_in="none", animation_out="none"))
    assert "\\fad" not in still and "\\move" not in still and len(spans(still)) >= 1


def test_band_box_and_accent_bar():
    band = to.add_to_ass("[Events]\n", layout(background="band", accent_bar=True, subtitle="Part one"))
    assert band.count("TitleShape") >= 3 and "\\p1" in band and "m 0 0 l 1080 0 1080" in band
    box = layout(background="box")
    assert "Style: Title,Montserrat Black,96,&H00FFFFFF,&H00FFFFFF,&H59000000" in to.add_to_ass(
        "[V4+ Styles]\n\n[Events]\n", box)


def test_the_logo_follows_the_same_timing_as_the_text():
    lay = layout(animation_in="fade", animation_out="fade")
    assert to.phase(lay, 0.0)[0] == 0.0 and to.phase(lay, 1.5) == (1.0, 0.0, 1.0)
    assert 0 < to.phase(lay, 2.85)[0] < 1 and to.phase(lay, 3.0)[0] == 0.0
    logo = np.zeros((40, 80, 4), np.uint8)
    logo[..., 2] = 255
    logo[..., 3] = 255  # opaque red
    spec = to.TitleOverlay(text="Logo test", logo="logo_x.png")
    lay = to.place(spec, 10.0, [], logo_aspect=to.logo_aspect(logo))
    draw = to.with_logo(lambda f, t: np.zeros((960, 540, 3), np.uint8), lay, logo, 540)
    lit = lambda t: int((draw(None, t)[..., 2] > 200).sum())
    assert lit(1.5) > 500 and lit(3.2) == 0, "the logo is there during the title and gone after it"


# ---- through the app, on rendered files ------------------------------------------------------


def final_file(client, clip_id: int) -> str:
    from clipforge.models import Clip

    with client.app.state.ctx.session() as s:
        return s.get(Clip, clip_id).final["file"]


def frame_at(settings, video, t: float, tmp_path) -> np.ndarray:
    out = tmp_path / f"f_{t:.2f}.png"
    subprocess.run([settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t:.3f}", "-i", str(video),
                    "-frames:v", "1", str(out)], check=True)
    return cv2.imread(str(out))


def test_the_final_short_shows_the_title_for_its_seconds_only(client, settings, tmp_path):
    video = tmp_path / "game.mp4"
    subprocess.run([settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=s=1280x720:r=30:d=14", "-f", "lavfi", "-i", "sine=f=440:d=14", "-c:v", "libx264",
                    "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(video)], check=True)
    body = {"source": "local", "path": str(video), "rights_status": "own",
            "options": {"min_score": 0, "target_duration": 10, "duration_mode": "strict"}}
    project = wait_ready(client, client.post("/api/projects", json=body).json()["id"])
    [clip] = client.get(f"/api/projects/{project['id']}/clips").json()
    from clipforge.models import Clip

    with client.app.state.ctx.session() as s:  # the stand-in AI picks a 1 s moment; make it a real-length clip
        row = s.get(Clip, clip["id"])
        row.segments, row.start, row.end, row.duration = [[0.5, 8.5]], 0.5, 8.5, 8.0
        s.commit()
    client.patch(f"/api/projects/{project['id']}/clips/{clip['id']}", json={"review": "approved"})
    client.post(f"/api/projects/{project['id']}/render-final", json={})
    wait_ready(client, project["id"])
    [clip] = client.get(f"/api/projects/{project['id']}/clips").json()
    assert clip["final"]["title"] is None, "no title until the owner writes one"
    assert clip["duration"] > 4.5
    before = tmp_path / "before.mp4"
    before.write_bytes(Path(final_file(client, clip["id"])).read_bytes())
    plain = {t: frame_at(settings, before, t, tmp_path) for t in (1.5, 3.5)}
    base = f"/api/projects/{project['id']}/clips/{clip['id']}/title"

    got = client.get(base).json()
    assert got["active"] is False and got["title"]["seconds"] == 3.0 and "punch" in got["presets"]
    saved = client.put(base, json={**got["title"], "text": "Robbery went wrong SO fast", "subtitle": "watch till the end"})
    assert saved.status_code == 200 and saved.json()["active"] and saved.json()["render_needed"]
    assert client.put(base, json={**got["title"], "seconds": 0.1}).status_code == 422

    still = client.post(f"{base}/preview", json={"title": saved.json()["title"], "at": 1.5})
    assert still.status_code == 200 and still.headers["content-type"] == "image/png"
    img = cv2.imdecode(np.frombuffer(still.content, np.uint8), cv2.IMREAD_COLOR)
    assert img.shape[:2] == (960, 540)

    client.post(f"/api/projects/{project['id']}/render-final", json={"clip_ids": [clip["id"]]})
    wait_ready(client, project["id"])
    [clip] = client.get(f"/api/projects/{project['id']}/clips").json()
    final = clip["final"]
    assert (final["width"], final["height"]) == (1080, 1920)
    assert abs(final["duration"] - clip["duration"]) < 0.1, "picture and sound keep the clip's length"
    title = final["title"]
    assert title["shown"] and title["seconds"] == 3.0 and title["position"] == "top"
    x, y, w, h = title["box"]
    assert Box(x, y, w, h).overlap(caption_band(final["caption_position"], 88, 7)) == 0
    assert not client.get(base).json()["render_needed"]

    def change(t: float) -> float:
        now = frame_at(settings, final_file(client, clip["id"]), t, tmp_path)
        region = (slice(y, y + h), slice(x, x + w))
        return float(np.abs(now[region].astype(int) - plain[t][region].astype(int)).mean())

    assert change(1.5) > 20, "the title is drawn into the final MP4"
    assert change(3.5) < 6, "and gone half a second after its 3 s"

    # the preview still matches the render at the same moment (same compositor, same caption renderer)
    region = (slice(y // 2, (y + h) // 2), slice(x // 2, (x + w) // 2))
    rendered = cv2.resize(frame_at(settings, final_file(client, clip["id"]), 1.5, tmp_path), (540, 960), interpolation=cv2.INTER_AREA)
    assert float(np.abs(rendered[region].astype(int) - img[region].astype(int)).mean()) < 12

    # turned off: the next render has no title
    client.put(base, json={**saved.json()["title"], "enabled": False})
    client.post(f"/api/projects/{project['id']}/render-final", json={"clip_ids": [clip["id"]]})
    wait_ready(client, project["id"])
    [clip] = client.get(f"/api/projects/{project['id']}/clips").json()
    assert clip["final"]["title"] is None
