"""Agent Studio timeline (A1 and A2): every operation, every refusal, undo and redo, and the gate: a hand-written
timeline renders frame for frame the same as the same clip made by the manual editor today."""

from __future__ import annotations

import subprocess

import pytest

from clipforge import clip_edits as ed
from clipforge import timeline as tlm
from clipforge.framing import FramePlan
from clipforge.media import read_frames, render_framed
from clipforge.models import Clip, ClipRevision, TranscriptSegment

from .test_clip_edits import W, _done, _video
from .test_qc_export import client, wait_ready  # noqa: F401  (fixture)


def _tl(*ranges) -> tlm.Timeline:
    return tlm.from_clip([list(r) for r in ranges], None)


def _ok(tl, ops, total=60.0, words=None):
    r = tlm.apply_batch(tl, ops, total, words)
    assert r["ok"], r["refused"]
    return tlm.Timeline(**r["timeline"]), r


def _refused(tl, ops, total=60.0) -> str:
    r = tlm.apply_batch(tl, ops, total)
    assert not r["ok"] and r["timeline"] is None
    return " | ".join(x["reason"] for x in r["refused"])


# ---- operations ---------------------------------------------------------------------------------------------

def test_from_clip_and_back_keeps_the_cut_and_the_editor_settings():
    edits = {"start": 1.0, "end": 9.0, "words": {"4.300": "CHAT!"}, "transition": "dip",
             "camera": {"x": 0.1, "y": 0.0, "zoom": 1.4, "push_in": False}, "music_gap_db": 12}
    tl = tlm.from_clip([[1.0, 4.0], [6.0, 9.0]], edits)
    assert [(p.src_in, p.src_out) for p in tl.video.items] == [(1.0, 4.0), (6.0, 9.0)]
    assert tl.video.transition == "dip" and tl.video.camera.zoom == 1.4 and tl.music_gap_db == 12
    layer, segs = tlm.to_layer(tl, edits, {"segments": [[1.0, 9.0]]})
    assert segs == [[1.0, 4.0], [6.0, 9.0]] and layer["timeline"] is True
    assert layer["words"] == {"4.300": "CHAT!"}, "the owner's caption word fixes are kept"
    assert layer["transition"] == "dip" and layer["camera"]["zoom"] == 1.4 and layer["music_gap_db"] == 12


def test_add_trim_split_remove():
    tl, _ = _ok(_tl((10.0, 20.0)), [{"op": "ADD_CLIP", "src_in": 30.0, "src_out": 34.0}])
    assert tlm.segments(tl) == [[10.0, 20.0], [30.0, 34.0]]
    tl, _ = _ok(tl, [{"op": "TRIM_CLIP", "id": "p2", "src_out": 33.0}, {"op": "TRIM_CLIP", "id": "p1", "src_in": 12.0}])
    assert tlm.segments(tl) == [[12.0, 20.0], [30.0, 33.0]]
    tl, _ = _ok(tl, [{"op": "SPLIT_CLIP", "id": "p1", "at": 15.0}])
    assert [p.id for p in tl.video.items] == ["p1", "p3", "p2"]
    assert tlm.segments(tl) == [[12.0, 20.0], [30.0, 33.0]], "a split alone plays the same: touching pieces join"
    tl, _ = _ok(tl, [{"op": "REMOVE_CLIP", "id": "p1"}])
    assert tlm.segments(tl) == [[15.0, 20.0], [30.0, 33.0]]


def test_settings_operations():
    tl, _ = _ok(_tl((0.0, 10.0)), [
        {"op": "SET_TRANSITION", "kind": "crossfade"},
        {"op": "SET_CAMERA", "camera": {"x": -0.2, "y": 0.1, "zoom": 2.0, "push_in": True}},
        {"op": "SET_MUSIC_LEVEL", "gap_db": 20},
        {"op": "SET_CAPTION_STYLE", "style": {"preset": "bold"}}])
    assert tl.video.transition == "crossfade" and tl.video.camera.zoom == 2.0 and tl.music_gap_db == 20
    assert tl.caption_style["preset"] == "bold"
    tl, _ = _ok(tl, [{"op": "SET_CAMERA", "camera": None}, {"op": "SET_CAPTION_STYLE", "style": None},
                     {"op": "SET_MUSIC_LEVEL", "gap_db": None}])
    assert tl.video.camera is None and tl.caption_style is None and tl.music_gap_db is None


# ---- refusals -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("ops, reason", [
    ([{"op": "BLUR_EVERYTHING"}], "Unknown operation"),
    (["cut"], "must be an object"),
    ([{"src_in": 1}], "needs an “op”"),
    ([{"op": "ADD_CLIP", "src_in": 30, "src_out": 34, "words": ["hi"]}], "not part of this operation"),
    ([{"op": "TRIM_CLIP", "id": "p9", "src_out": 5}], "no piece “p9”"),
    ([{"op": "TRIM_CLIP", "id": "p1"}], "needs a new src_in"),
    ([{"op": "TRIM_CLIP", "id": "p1", "src_in": 15, "src_out": 12}], "ends before it starts"),
    ([{"op": "ADD_CLIP", "src_in": 30, "src_out": 30.1}], "shorter than"),
    ([{"op": "ADD_CLIP", "src_in": 55, "src_out": 70}], "past the end of the video"),
    ([{"op": "ADD_CLIP", "src_in": 30, "src_out": 34, "at": 4}], "past the end of the track"),
    ([{"op": "SET_TRANSITION", "id": "p1", "kind": "dip"}], "no join before it"),
    ([{"op": "SET_TRANSITION", "kind": None}], "Say which transition"),
    ([{"op": "SET_TRANSITION", "id": "p9", "kind": "dip"}], "no piece “p9”"),
    ([{"op": "SET_CAMERA", "id": "p1", "camera": {"push_in": True}}], "for the whole clip"),
    ([{"op": "SPLIT_CLIP", "id": "p1", "at": 10.1}], "must be inside piece"),
    ([{"op": "MOVE_CLIP", "id": "p1", "to": 5}], "past the end of the track"),
    ([{"op": "SET_TRANSITION", "kind": "spin"}], "cut, crossfade, dip"),
    ([{"op": "SET_CAMERA", "camera": {"zoom": 9}}], "zoom"),
    ([{"op": "SET_CAPTION_STYLE", "style": {"preset": "nope"}}], "caption style cannot be used"),
    ([{"op": "SET_MUSIC_LEVEL", "gap_db": 99}], "gap_db"),
    ([{"op": "REMOVE_CLIP", "id": "p1"}], "would be empty"),
    ([{"op": "TRIM_CLIP", "id": "p1", "src_out": 11.5}], "at least 3 s"),
    ([{"op": "ADD_CLIP", "src_in": 20, "src_out": 200}], "at most 180 s"),
    ([], "at least one operation"),
])
def test_refusals(ops, reason):
    assert reason in _refused(_tl((10.0, 20.0)), ops, total=300.0 if "180" in reason else 60.0)


def test_one_refused_operation_refuses_the_whole_batch():
    tl = _tl((10.0, 20.0))
    r = tlm.apply_batch(tl, [{"op": "SET_TRANSITION", "kind": "dip"}, {"op": "SET_TRANSITION", "kind": "spin"}], 60.0)
    assert not r["ok"] and [x["index"] for x in r["refused"]] == [1]
    assert tl.video.transition == "cut", "the timeline it was given is never changed"


def test_there_is_no_way_to_change_a_caption_word():
    assert not any("WORD" in n or "CAPTION_TEXT" in n for n in tlm.OP_NAMES)
    assert "Unknown operation" in _refused(_tl((10.0, 20.0)), [{"op": "FIX_WORD", "t": 12.0, "text": "x"}])


def test_only_shorts():
    with pytest.raises(ValueError, match="1080x1920"):
        tlm.Timeline(format={"w": 1920, "h": 1080})


def test_a_piece_edge_inside_a_word_is_a_soft_problem():
    words = [{"s": 4.3, "e": 4.7, "w": "chat"}]
    _tl2, r = _ok(_tl((1.0, 9.0)), [{"op": "TRIM_CLIP", "id": "p1", "src_in": 4.5}], words=words)
    assert r["problems"] and "chat" in r["problems"][0]


def test_history_drops_what_was_undone_when_a_new_batch_is_applied():
    st = tlm.pushed(None, {"a": 1}, 10)
    st = tlm.pushed(st, {"a": 2}, 11)
    st = tlm.pushed(st, {"a": 3}, 12)
    assert tlm.can_undo(st) and not tlm.can_redo(st)
    st = {**st, "pos": 0}
    assert tlm.can_redo(st) and not tlm.can_undo(st)
    st = tlm.pushed(st, {"a": 4}, 13)
    assert st["history"] == [10, 13] and st["pos"] == 1


# ---- A2: any order, a transition per join, a camera per piece ----------------------------------------------

def test_pieces_play_in_track_order_and_footage_may_play_twice():
    tl, _ = _ok(_tl((10.0, 20.0)), [{"op": "ADD_CLIP", "src_in": 30.0, "src_out": 34.0},
                                    {"op": "MOVE_CLIP", "id": "p2", "to": 0},
                                    {"op": "ADD_CLIP", "src_in": 15.0, "src_out": 17.0, "at": 0}])
    assert tlm.segments(tl) == [[15.0, 17.0], [30.0, 34.0], [10.0, 20.0]]
    layer, _segs = tlm.to_layer(tl, None, {"segments": [[10.0, 20.0]]})
    assert (layer["start"], layer["end"]) == (10.0, 34.0) and ed.parse(layer)[0] is not None


def test_each_join_and_each_piece_can_have_its_own_setting():
    tl, _ = _ok(_tl((0.0, 4.0), (10.0, 14.0), (20.0, 24.0)), [
        {"op": "SET_TRANSITION", "id": "p2", "kind": "dip"},
        {"op": "SET_CAMERA", "id": "p3", "camera": {"x": 0.1, "zoom": 1.5}}])
    layer, segs = tlm.to_layer(tl, None, {})
    assert ed.transition_for(layer, 3) == ["dip", "cut"]
    assert ed.camera_spans(layer, segs) == [[8.0, 12.0, 0.1, 0.0, 1.5]]
    again = tlm.from_clip(segs, layer)
    assert [p.transition_in for p in again.video.items] == [None, "dip", None], "read back from the clip"
    assert again.video.items[2].camera.zoom == 1.5
    tl, _ = _ok(tl, [{"op": "SET_TRANSITION", "id": "p2", "kind": None}, {"op": "SET_CAMERA", "id": "p3", "camera": None}])
    layer, _segs = tlm.to_layer(tl, None, {})
    assert layer["joins"] is None and layer["range_cameras"] is None


def test_a_split_shows_only_once_a_half_is_changed_and_cuts_no_word():
    words = [{"s": 4.8, "e": 5.4, "w": "chat"}]
    tl, r = _ok(_tl((0.0, 10.0)), [{"op": "SPLIT_CLIP", "id": "p1", "at": 5.0},
                                  {"op": "SET_CAMERA", "id": "p2", "camera": {"zoom": 2.0}}], words=words)
    assert tlm.segments(tl) == [[0.0, 5.0], [5.0, 10.0]]
    assert r["problems"] == [], "the sound plays straight on through the word"
    _t, r = _ok(tl, [{"op": "MOVE_CLIP", "id": "p2", "to": 0}], words=words)
    assert len(r["problems"]) == 2, "moved apart, both halves cut into it"


def test_a_piece_camera_applies_to_its_own_time_only():
    plan = FramePlan("full", 1920, 1080, {"t": [0.0], "x": [960.0], "y": [540.0], "cuts": []}, zoom=False)
    layer = {"start": 0, "end": 24, "camera": {"zoom": 1.2}, "range_cameras": [None, {"x": 0.1, "zoom": 2.0}, None]}
    plan = ed.apply_camera(plan, layer, [[0, 4.1], [10, 14.1], [20, 24]])
    plan = FramePlan.from_dict(plan.to_dict())
    heights = [round(plan.regions(t)[0][0].h) for t in (0.0, 4.05, 4.1, 4.1 - 1e-9, 8.15, 8.2, 9.0)]
    assert heights == [900, 900, 540, 540, 540, 900, 900]
    assert plan.regions(5.0)[0][0].cx == pytest.approx(960 + 192)


def test_the_picture_follows_the_order_and_each_join(settings, tmp_path):
    src, dest = tmp_path / "rgb.mp4", tmp_path / "out.mp4"
    subprocess.run([settings.ffmpeg, "-loglevel", "error", "-y", "-filter_complex",
                    "color=red:s=180x320:r=30:d=2[a];color=lime:s=180x320:r=30:d=2[b];color=blue:s=180x320:r=30:d=2[c];"
                    "[a][b][c]concat=n=3[v]", "-map", "[v]", "-c:v", "libx264", str(src)], check=True)

    def render(kinds):
        render_framed(settings, src, dest, [(4.2, 5.8), (0.2, 1.8), (2.2, 3.8)], lambda f, t: f, (180, 320), None,
                      width=180, has_audio=False, transition=kinds)
        return [f.reshape(-1, 3).mean(axis=0) for f in read_frames(settings, dest, 0, 4.8, 30, (180, 320))]

    frames = render(["dip", "crossfade"])
    assert [int(frames[n].argmax()) for n in (20, 70, 120)] == [0, 2, 1], "blue, red, green (BGR)"
    assert frames[48].max() < 60, "the first join dips to black"
    assert min(frames[96][1], frames[96][2]) > 60, "the second blends red and green"
    frames = render(["cut", "dip"])
    assert frames[47].max() > 200 and frames[48].max() > 200, "a cut join is not dimmed"
    assert frames[96].max() < 60


def test_the_a2_gate_three_pieces_out_of_order_pass_quality_checks(client, settings, tmp_path):  # noqa: F811
    video = _video(settings, tmp_path)
    body = {"source": "local", "path": str(video), "rights_status": "own",
            "options": {"min_score": 0, "target_duration": 10, "duration_mode": "strict", "part_labels": False}}
    pid = wait_ready(client, client.post("/api/projects", json=body).json()["id"])["id"]
    [clip] = client.get(f"/api/projects/{pid}/clips").json()
    cid = clip["id"]
    with client.app.state.ctx.session() as s:
        for r in s.query(TranscriptSegment).filter_by(project_id=pid).all():
            s.delete(r)
        s.add(TranscriptSegment(project_id=pid, chunk=0, start=1.0, end=8.8, text="...", words=W))
        row = s.get(Clip, cid)
        row.segments, row.start, row.end, row.duration = [[0.8, 2.2]], 0.8, 2.2, 1.4
        s.commit()
    base = f"/api/projects/{pid}/clips/{cid}"
    ops = [{"op": "ADD_CLIP", "src_in": 7.8, "src_out": 9.0, "at": 0}, {"op": "ADD_CLIP", "src_in": 3.8, "src_out": 5.7},
           {"op": "SET_TRANSITION", "id": "p1", "kind": "dip"}, {"op": "SET_TRANSITION", "id": "p3", "kind": "crossfade"},
           {"op": "SET_CAMERA", "id": "p3", "camera": {"x": 0.1, "zoom": 1.5}}]
    r = client.post(f"{base}/timeline/ops", json={"ops": ops, "by": "test"})
    assert r.status_code == 200, r.text
    assert _done(client, r.json()["job"]["id"])["status"] == "done"
    client.patch(base, json={"review": "approved"})
    assert client.post(f"/api/projects/{pid}/render-final", json={}).status_code == 200
    wait_ready(client, pid)
    [c] = client.get(f"/api/projects/{pid}/clips").json()
    assert c["segments"] == [[7.8, 9.0], [0.8, 2.2], [3.8, 5.7]] and (c["start"], c["end"]) == (0.8, 9.0)
    shown = [w["w"] for ln in c["captions"]["lines"] for w in ln["words"]]
    assert shown == ["Okay", "fine.", "We", "went", "in.", "Then", "chat", "went", "wild."]
    starts = [w["s"] for ln in c["captions"]["lines"] for w in ln["words"]]
    assert starts[0] == pytest.approx(0.2, abs=0.02) and starts[2] == pytest.approx(1.4, abs=0.02)
    assert starts[5] == pytest.approx(2.8, abs=0.02), "each word is timed inside its own piece"
    q = c["final"]["qc"]
    assert q["passed"], [x for x in q["checks"] if x["status"] != "pass"]

    # a style-only save in the manual editor keeps the pieces and what was set on them
    r = client.put(f"{base}/edits", json={"start": 0.8, "end": 9.0, "music_gap_db": 14})
    assert r.status_code == 200, r.text
    assert _done(client, r.json()["job"]["id"])["status"] == "done"
    t = client.get(f"{base}/timeline").json()
    assert t["segments"] == [[7.8, 9.0], [0.8, 2.2], [3.8, 5.7]] and t["timeline"]["music_gap_db"] == 14
    assert [p["transition_in"] for p in t["timeline"]["video"]["items"]] == [None, "dip", "crossfade"]
    assert t["timeline"]["video"]["items"][2]["camera"]["zoom"] == 1.5
    with client.app.state.ctx.session() as s:  # a layout the whole clip's camera cannot move in says so (A6: a piece's can)
        row = s.get(Clip, cid)
        row.framing = {**(row.framing or {}), "layout": "stacked"}
        s.commit()
    assert client.get(f"{base}/timeline").json()["notes"] == []
    whole = client.post(f"{base}/timeline/check", json={"ops": [{"op": "SET_CAMERA", "camera": {"zoom": 1.5}}]}).json()
    assert "no effect" in whole["notes"][0]


# ---- through the app, and the A1 gate -------------------------------------------------------------------------

def _frames(settings, path) -> list[str]:
    out = subprocess.run([settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(path),
                          "-f", "framemd5", "-"], capture_output=True, text=True, check=True).stdout
    return [ln.split(",")[-1].strip() for ln in out.splitlines() if ln and not ln.startswith("#")]


def test_a_timeline_renders_the_same_as_the_manual_editor_and_undoes(client, settings, tmp_path):  # noqa: F811
    video = _video(settings, tmp_path)
    body = {"source": "local", "path": str(video), "rights_status": "own",
            "options": {"min_score": 0, "target_duration": 10, "duration_mode": "strict", "part_labels": False}}
    pid = wait_ready(client, client.post("/api/projects", json=body).json()["id"])["id"]
    [clip] = client.get(f"/api/projects/{pid}/clips").json()
    cid = clip["id"]
    with client.app.state.ctx.session() as s:
        for r in s.query(TranscriptSegment).filter_by(project_id=pid).all():
            s.delete(r)
        s.add(TranscriptSegment(project_id=pid, chunk=0, start=1.0, end=8.8, text="...", words=W))
        row = s.get(Clip, cid)
        row.segments, row.start, row.end, row.duration = [[0.5, 6.0]], 0.5, 6.0, 5.5
        s.commit()
    base = f"/api/projects/{pid}/clips/{cid}"

    # today's way: the manual editor, with a camera, a transition and a music level
    r = client.put(f"{base}/edits", json={"start": 0.5, "end": 6.0, "transition": "dip", "music_gap_db": 12,
                                          "camera": {"x": 0.1, "y": 0.0, "zoom": 1.3}})
    assert r.status_code == 200, r.text
    assert _done(client, r.json()["job"]["id"])["status"] == "done"
    with client.app.state.ctx.session() as s:
        before = _frames(settings, s.get(Clip, cid).vertical)
    assert len(before) > 100

    got = client.get(f"{base}/timeline").json()
    assert got["segments"] == [[0.5, 6.0]] and got["timeline"]["video"]["transition"] == "dip"
    assert got["can_undo"] is False and "ADD_CLIP" in got["operations"]

    # a refused batch changes nothing and starts no job
    r = client.post(f"{base}/timeline/ops", json={"ops": [{"op": "ADD_CLIP", "src_in": 3, "src_out": 50}]})
    assert r.status_code == 422 and "past the end" in r.json()["error"]
    with client.app.state.ctx.session() as s:
        assert s.get(Clip, cid).timeline is None
    # a piece edge inside a word needs the owner's override
    r = client.post(f"{base}/timeline/check", json={"ops": [{"op": "TRIM_CLIP", "id": "p1", "src_out": 4.5}]})
    assert r.json()["ok"] and r.json()["problems"]

    # the gate: the same clip written by hand as a timeline renders frame for frame the same
    hand = [{"op": "REMOVE_CLIP", "id": "p1"}, {"op": "ADD_CLIP", "src_in": 0.5, "src_out": 6.0},
            {"op": "SET_TRANSITION", "kind": "dip"}, {"op": "SET_MUSIC_LEVEL", "gap_db": 12},
            {"op": "SET_CAMERA", "camera": {"x": 0.1, "y": 0.0, "zoom": 1.3}}]
    r = client.post(f"{base}/timeline/ops", json={"ops": hand, "by": "test"})
    assert r.status_code == 200, r.text
    assert _done(client, r.json()["job"]["id"])["status"] == "done"
    with client.app.state.ctx.session() as s:
        same = _frames(settings, s.get(Clip, cid).vertical)
    assert same == before, "a timeline renders exactly like the same clip made by the manual editor"

    # a real change, then undo and redo
    r = client.post(f"{base}/timeline/ops", json={"ops": [{"op": "SPLIT_CLIP", "id": "p2", "at": 2.5},
                                                          {"op": "TRIM_CLIP", "id": "p3", "src_out": 5.6},
                                                          {"op": "ADD_CLIP", "src_in": 8.0, "src_out": 8.8}]})
    assert r.status_code == 200, r.text
    assert r.json()["segments"] == [[0.5, 5.6], [8.0, 8.8]] and r.json()["can_undo"]
    assert _done(client, r.json()["job"]["id"])["status"] == "done"
    [c] = client.get(f"/api/projects/{pid}/clips").json()
    assert c["segments"] == [[0.5, 5.6], [8.0, 8.8]] and c["has_vertical"]
    words = [w["w"] for ln in c["captions"]["lines"] for w in ln["words"]]
    assert "Okay" in words and "fine." in words and "wild." in words, "captions follow the pieces"

    r = client.post(f"{base}/timeline/undo")
    assert r.status_code == 200 and r.json()["segments"] == [[0.5, 6.0]] and r.json()["can_redo"]
    assert _done(client, r.json()["job"]["id"])["status"] == "done"
    r = client.post(f"{base}/timeline/redo")
    assert r.status_code == 200 and r.json()["segments"] == [[0.5, 5.6], [8.0, 8.8]]
    assert _done(client, r.json()["job"]["id"])["status"] == "done"
    assert client.post(f"{base}/timeline/redo").status_code == 409

    with client.app.state.ctx.session() as s:
        kinds = [r.kind for r in s.query(ClipRevision).filter_by(clip_id=cid).order_by(ClipRevision.id)]
    assert kinds == ["ai", "edit", "timeline", "timeline", "timeline"]

    # re-cutting the project keeps the timeline's exact pieces
    options = {**client.get(f"/api/projects/{pid}").json()["options"], "target_duration": 11}
    assert client.patch(f"/api/projects/{pid}/options", json=options).status_code == 200
    wait_ready(client, pid)
    [recut] = client.get(f"/api/projects/{pid}/clips").json()
    assert recut["segments"] == [[0.5, 5.6], [8.0, 8.8]]
    assert client.get(f"/api/projects/{pid}/clips/{recut['id']}/timeline").json()["can_undo"]

    # the manual editor's own save starts the timeline again from its cut
    r = client.put(f"/api/projects/{pid}/clips/{recut['id']}/edits", json={"start": 0.5, "end": 6.0})
    assert r.status_code == 200, r.text
    assert _done(client, r.json()["job"]["id"])["status"] == "done"
    t = client.get(f"/api/projects/{pid}/clips/{recut['id']}/timeline").json()
    assert t["can_undo"] is False and t["segments"] == [[0.5, 6.0]]
