"""Agent Studio A6: a camera that moves through a piece, effects at one moment, animated text, and how captions come in."""

from __future__ import annotations

import re
import subprocess

import numpy as np
import pytest

from clipforge import clip_edits as ed
from clipforge import director as d
from clipforge import motion_text as mt
from clipforge import timeline as tlm
from clipforge.captions import CaptionStyle, build_captions
from clipforge.framing import FACE_OVERLAP, FLASH, Box, FramePlan, drawer
from clipforge.media import read_frames
from clipforge.models import Clip, TranscriptSegment

from .test_clip_edits import W, _done, _video
from .test_director import M, STYLE, _answer, _plan
from .test_qc_export import client, wait_ready  # noqa: F401  (fixture)
from .test_timeline import _ok, _refused, _tl

PATH = {"t": [0.0], "x": [960.0], "y": [540.0], "cuts": []}


def _framed(tl, layout="full"):
    layer, segs = tlm.to_layer(tl, None, {})
    return ed.apply_camera(FramePlan(layout, 1920, 1080, PATH, zoom=False), layer, segs), layer, segs


# ---- the timeline ---------------------------------------------------------------------------------------------

def test_moves_effects_and_texts_belong_to_their_piece():
    tl, _ = _ok(_tl([0, 4], [10, 14]), [
        {"op": "SET_MOVE", "id": "p2", "to": {"zoom": 2.0}},
        {"op": "SET_EFFECTS", "id": "p2", "effects": [{"kind": "flash", "at": 13.0}, {"kind": "punch", "at": 11.0}]},
        {"op": "SET_TEXT", "id": "p2", "text": {"text": "  Years\nlater ", "delay": 1, "seconds": 6}}])
    _plan_, layer, segs = _framed(tl)
    assert segs == [[0, 4], [10, 14]] and layer["effects"] == [{"at": 5.0, "kind": "punch"}, {"at": 7.0, "kind": "flash"}]
    assert layer["texts"] == [{"at": 5.0, "seconds": 3.0, "text": "Years later", "animation": "pop", "position": "top"}], \
        "a text ends with its piece"
    moved, _ = _ok(tl, [{"op": "MOVE_CLIP", "id": "p2", "to": 0}])
    assert tlm.to_layer(moved, None, {})[0]["effects"][0] == {"at": 1.0, "kind": "punch"}, "they go along with the piece"
    back = tlm.from_clip(segs, layer)
    assert back.video.items[1].move.zoom == 2.0 and [e.at for e in back.video.items[1].effects] == [11.0, 13.0]
    assert back.video.items[1].text.text == "Years later"


def test_trim_and_split_share_out_what_a_piece_has():
    tl, _ = _ok(_tl([10, 14]), [{"op": "SET_MOVE", "id": "p1", "to": {"zoom": 2.0}},
                                {"op": "SET_EFFECTS", "id": "p1", "effects": [{"kind": "punch", "at": 11}, {"kind": "shake", "at": 13}]},
                                {"op": "SET_TEXT", "id": "p1", "text": {"text": "Later", "delay": 2.5}}])
    a, b = _ok(tl, [{"op": "SPLIT_CLIP", "id": "p1", "at": 12}])[0].video.items
    assert [e.kind for e in a.effects] == ["punch"] and [e.kind for e in b.effects] == ["shake"]
    assert a.move.zoom == b.camera.zoom == 1.5 and b.move.zoom == 2.0, "the move goes on where it was"
    assert a.text is None and b.text.delay == 0.5
    trimmed = _ok(tl, [{"op": "TRIM_CLIP", "id": "p1", "src_in": 10, "src_out": 13}])[0].video.items[0]
    assert [e.kind for e in trimmed.effects] == ["punch"], "an effect goes with the footage that was cut off"


@pytest.mark.parametrize("op, why", [
    ({"op": "SET_EFFECTS", "id": "p1", "effects": [{"kind": "flash", "at": 5}]}, "outside piece"),
    ({"op": "SET_EFFECTS", "id": "p1", "effects": [{"kind": "flash", "at": 1}, {"kind": "flash", "at": 1.3}]}, "at least 0.5 s apart"),
    ({"op": "SET_EFFECTS", "id": "p1", "effects": [{"kind": "explosion", "at": 1}]}, "punch"),
    ({"op": "SET_MOVE", "id": "p1", "to": {"zoom": 9}}, "zoom"),
    ({"op": "SET_MOVE", "id": "p1", "to": {"push_in": True}}, "whole clip"),
    ({"op": "SET_TEXT", "id": "p1", "text": {"text": "   "}}, "text"),
    ({"op": "SET_TEXT", "id": "p1", "text": {"text": "x" * 61}}, "text"),
])
def test_refusals(op, why):
    assert why in _refused(_tl([0, 4]), [op])


def test_two_flashes_never_come_close_even_across_pieces():
    tl, _ = _ok(_tl([0, 4], [10, 14]), [{"op": "SET_EFFECTS", "id": "p1", "effects": [{"kind": "flash", "at": 3.9}]},
                                        {"op": "SET_EFFECTS", "id": "p2", "effects": [{"kind": "flash", "at": 10.1}]}])
    assert tlm.clip_effects(tl) == ([{"at": 3.9, "kind": "flash"}], 1)


def test_a_timeline_saved_before_a6_still_reads_the_same():
    doc = _tl([0, 4]).model_dump()
    for p in doc["video"]["items"]:
        for k in ("move", "effects", "text"):
            p.pop(k)
    assert tlm.Timeline(**doc).model_dump() == _tl([0, 4]).model_dump()


# ---- the picture ----------------------------------------------------------------------------------------------

def test_the_camera_glides_through_its_piece_and_only_there():
    tl, _ = _ok(_tl([0, 4], [10, 14]), [{"op": "SET_MOVE", "id": "p2", "to": {"zoom": 2.0}}])
    plan, _layer, _segs = _framed(tl)
    widths = [plan.regions(t)[0][0].w for t in (0, 3.99, 4.0, 5, 6, 7, 7.999)]
    assert widths[0] == widths[1] == widths[2] and widths[2] > widths[3] > widths[4] > widths[5] > widths[6]
    assert widths[-1] == pytest.approx(widths[0] / 2, rel=0.01)


@pytest.mark.parametrize("layout, cam, role", [("stacked", None, "main"), ("stacked", Box(0, 0, 400, 300), "main"),
                                               ("split", Box(0, 0, 400, 300), "main"), ("reaction", Box(0, 0, 400, 300), "cam")])
def test_a_piece_camera_works_in_every_layout_and_shows_nothing_from_outside(layout, cam, role):
    tl, _ = _ok(_tl([0, 4]), [{"op": "SET_CAMERA", "id": "p1", "camera": {"zoom": 2.0, "x": 0.5}},
                              {"op": "SET_EFFECTS", "id": "p1", "effects": [{"kind": "shake", "at": 1}]}])
    layer, segs = tlm.to_layer(tl, None, {})
    before = FramePlan(layout, 1920, 1080, PATH, facecam=cam, zoom=False)
    plan = ed.apply_camera(before, layer, segs)
    for t in (0.5, 1.05, 1.2):
        for (s0, d0, r0), (s1, d1, _r) in zip(before.regions(t), plan.regions(t)):
            assert d0 == d1, "the layout stays as it is"
            if r0 != role:
                assert s0 == s1
            else:
                assert s1.w < s0.w * 0.55 and s1.w / s1.h == pytest.approx(s0.w / s0.h)
                assert s1.x >= s0.x - 0.01 and s1.x1 <= s0.x1 + 0.01 and s1.y >= s0.y - 0.01 and s1.y1 <= s0.y1 + 0.01


def test_effects_last_a_moment():
    tl, _ = _ok(_tl([0, 6]), [{"op": "SET_EFFECTS", "id": "p1", "effects": [
        {"kind": "punch", "at": 1}, {"kind": "shake", "at": 2}, {"kind": "flash", "at": 3}]}])
    plan, _l, _s = _framed(tl)
    calm = plan.regions(0.5)[0][0]
    assert plan.regions(1.08)[0][0].w < calm.w * 0.9 and plan.regions(1.6)[0][0] == calm
    shaken = [plan.regions(2 + n / 30)[0][0].cx for n in range(12)]
    assert max(shaken) - min(shaken) > 20 and plan.regions(2.5)[0][0] == calm
    assert plan.flash_at(3.0) == FLASH and plan.flash_at(2.99) == plan.flash_at(3.25) == 0
    draw, grey = drawer(plan, 180, 1.0), np.full((1080, 1920, 3), 60, np.uint8)
    assert draw(grey, 0.5).mean() == pytest.approx(60, abs=1) and draw(grey, 3.0).mean() > 190
    assert FramePlan.from_dict(plan.to_dict()).effects == plan.effects


# ---- the text -------------------------------------------------------------------------------------------------

def _text(kind="pop", at=4.0, **kw):
    return {"at": at, "seconds": 2.5, "text": "Two years later", "animation": kind, "position": "top", **kw}


def _placed(texts, placement=None, faces=(), others=()):
    place = {"caption_position": 60, "label": None, "tag": None, **(placement or {})}
    return mt.layouts(texts, 20.0, place, 88, 7, [{"start": 0, "end": 20, "words": []}], {}, list(faces), list(others))


@pytest.mark.parametrize("kind", ed.TEXT_ANIMATIONS)
def test_every_animation_shows_the_whole_text_for_its_time_only(kind):
    placed = _placed([_text(kind)])
    ass = mt.add_to_ass("[V4+ Styles]\n\n[Events]\nFormat: x\n", placed)
    rows = [r for r in ass.splitlines() if r.startswith("Dialogue")]
    assert rows[0].split(",")[1] == "0:00:04.00" and rows[-1].split(",")[2] == "0:00:06.50"
    for r in rows:
        assert re.sub(r"\{[^}]*\}", "", r.split(",,0,0,0,,")[1]).replace("\\N", " ") == "TWO YEARS LATER"
    if kind in ("typewriter", "words"):
        reveals = [int(x) for x in re.findall(r"\\t\((\d+),", "".join(rows))]
        assert reveals == sorted(reveals) and len(reveals) == (13 if kind == "typewriter" else 3) and reveals[-1] <= 1000


def test_a_text_keeps_clear_of_faces_and_captions_while_it_shows():
    [(_a, _k, free)] = _placed([_text()])
    face = Box(free.box.x, free.box.y, free.box.w, free.box.h)
    [(_a, _k, moved)] = _placed([_text()], faces=[(5.0, [face])])
    assert moved.box.overlap(face) <= FACE_OVERLAP * face.area and moved.face_share == 0 and moved.box != free.box
    [(_a, _k, same)] = _placed([_text()], faces=[(12.0, [face])])
    assert same.box == free.box, "a face at another time does not matter"
    from clipforge.framing import caption_band

    for zone in ("top", "centre", "bottom"):
        [(_a, _k, ly)] = _placed([_text(position=zone)])
        assert ly.box.overlap(caption_band(60, 88, 7)) == 0 and not ly.overlaps


# ---- how captions come in -------------------------------------------------------------------------------------

def test_caption_animations_never_change_the_words():
    want = None
    for kind in (None, "pop", "slide", "fade", "build", "none"):
        got = build_captions(W, [[0.0, 12.0]], 12.0, CaptionStyle(animation=kind))
        assert all(c.ok for c in got.checks)
        rows = [r for r in got.ass.splitlines() if r.startswith("Dialogue")]
        said = [(r.split(",")[1:3], re.sub(r"\{[^}]*\}", "", r.split(",,0,0,0,,")[1])) for r in rows]
        want = want or said
        assert said == want, "same words, same times"
        assert ("\\move(" in got.ass) is (kind == "slide") and ("\\alpha&HFF&" in got.ass) is (kind == "build")
    assert CaptionStyle().resolve().animation == "pop" and CaptionStyle(preset="minimal", animation="build").resolve().animation == "build"


# ---- the Director ---------------------------------------------------------------------------------------------

def _styled(**kw):
    a = _answer((4.1, 5.4, "cut", 1.2), (0.9, 2.1, "cut", 1.0), (7.9, 9.0, "cut", 1.0))
    a["pieces"][0].update({"move": "none", "effect": "none", "effect_at": 0, "text": "", "text_animation": "pop", **kw})
    return a


def test_the_director_can_ask_for_moves_effects_and_text():
    p, ai = _plan({**_styled(move="zoom_in", effect="punch", effect_at=5.0, text="Chat goes wild", text_animation="words"),
                   "caption_animation": "build"})
    assert p["ok"] and p["refused"] == [], p["refused"]
    first = tlm.Timeline(**p["timeline"]).video.items[0]
    assert (first.camera.zoom, first.move.zoom) == (1.2, 1.5) and first.effects[0].at == 5.0
    assert first.text.text == "Chat goes wild" and first.text.animation == "words"
    assert p["timeline"]["caption_style"]["animation"] == "build" and p["timeline"]["caption_style"]["preset"] == STYLE["preset"]
    assert p["pieces"][0]["text"]["text"] == "Chat goes wild" and p["pieces"][1]["move"] is None
    assert "never repeat it" in ai.tasks[0]
    out = tlm.Timeline(**_plan(_styled(move="zoom_out"))[0]["timeline"]).video.items[0]
    assert (out.camera.zoom, out.move.zoom) == (1.5, 1.2)
    side = tlm.Timeline(**_plan(_styled(move="left"))[0]["timeline"]).video.items[0]
    assert side.camera.x > 0 > side.move.x


@pytest.mark.parametrize("kw, why", [
    ({"text": "MrBeast paid 5000 dollars"}, "not said"),
    ({"text": "a text that goes on for much longer than it can be read"}, "longer than"),
    ({"effect": "explosion"}, "punch"), ({"effect": "flash", "effect_at": 50.0}, "outside"), ({"move": "spin"}, "no move"),
])
def test_what_the_video_does_not_back_up_is_left_out_and_said(kw, why):
    p, _ = _plan(_styled(**kw))
    assert p["ok"] and len(p["refused"]) == 1 and why in p["refused"][0]["reason"], "only that is left out"


def test_the_words_are_checked_not_the_capitals():
    assert _plan(_styled(text="CHAT WENT WILD"))[0]["refused"] == [] and M.words


# ---- through the app, on real frames ---------------------------------------------------------------------------

def test_a_styled_timeline_renders_and_passes_its_checks(client, settings, tmp_path):  # noqa: F811
    body = {"source": "local", "path": str(_video(settings, tmp_path)), "rights_status": "own",
            "options": {"min_score": 0, "target_duration": 10, "duration_mode": "strict", "part_labels": False, "layout": "stacked"}}
    pid = wait_ready(client, client.post("/api/projects", json=body).json()["id"])["id"]
    [clip] = client.get(f"/api/projects/{pid}/clips").json()
    with client.app.state.ctx.session() as s:
        for r in s.query(TranscriptSegment).filter_by(project_id=pid).all():
            s.delete(r)
        s.add(TranscriptSegment(project_id=pid, chunk=0, start=1.0, end=8.8, text="...", words=W))
        row = s.get(Clip, clip["id"])
        row.segments, row.start, row.end, row.duration = [[0.8, 6.0]], 0.8, 6.0, 5.2
        s.commit()
    base = f"/api/projects/{pid}/clips/{clip['id']}"

    def render(ops):
        r = client.post(f"{base}/timeline/ops", json={"ops": ops})
        assert r.status_code == 200, r.text
        assert _done(client, r.json()["job"]["id"])["status"] == "done"
        with client.app.state.ctx.session() as s:
            path = s.get(Clip, clip["id"]).vertical
        return [f.astype(int) for f in read_frames(settings, path, 0, 5.1, 30, (270, 480))]

    plain = render([{"op": "SET_MUSIC_LEVEL", "gap_db": 18}])
    moving = render([{"op": "SET_MOVE", "id": "p1", "to": {"zoom": 2.0}},
                     {"op": "SET_EFFECTS", "id": "p1", "effects": [{"kind": "flash", "at": 2.8}]},
                     {"op": "SET_TEXT", "id": "p1", "text": {"text": "Watch this", "delay": 3, "seconds": 1.5, "animation": "typewriter"}}])
    [c] = client.get(f"/api/projects/{pid}/clips").json()
    assert c["framing"]["layout"] == "stacked"
    [text] = c["captions"]["texts"]
    assert text["at"] == 3.0 and text["overlaps"] == []

    def differs(n, y0, y1):
        return float(np.abs(plain[n][y0:y1] - moving[n][y0:y1]).mean())

    y0, y1 = 130, 215  # inside the picture band of the stacked layout
    assert differs(1, y0, y1) < 4, "it starts as before"
    assert differs(50, y0, y1) > 15, "and has moved closer"
    assert moving[60].mean() > plain[60].mean() + 60 and abs(moving[75].mean() - plain[75].mean()) < 25, "one flash at 2.0 s"
    rows = slice(int((480 * 0.18)), int(480 * 0.6))
    yellow = [int(((f[rows][..., 2] > 200) & (f[rows][..., 1] > 180) & (f[rows][..., 0] < 90)).sum()) for f in moving]
    base_y = [int(((f[rows][..., 2] > 200) & (f[rows][..., 1] > 180) & (f[rows][..., 0] < 90)).sum()) for f in plain]
    extra = [a - b for a, b in zip(yellow, base_y)]
    assert extra[125] > 200 and extra[125] > extra[92] + 100, "the text writes itself in"

    client.patch(base, json={"review": "approved"})
    assert client.post(f"/api/projects/{pid}/render-final", json={}).status_code == 200
    wait_ready(client, pid)
    [c] = client.get(f"/api/projects/{pid}/clips").json()
    assert c["final"]["qc"]["passed"] and c["final"]["texts"][0]["text"] == "Watch this"
