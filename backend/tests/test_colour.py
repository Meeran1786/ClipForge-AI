"""Agent Studio A7: the picture's colour, for the whole clip or one piece."""

from __future__ import annotations

import numpy as np
import pytest

from clipforge import clip_edits as ed
from clipforge import colour as col
from clipforge import timeline as tlm
from clipforge.framing import FramePlan, drawer
from clipforge.media import read_frames
from clipforge.models import Clip, TranscriptSegment

from .test_clip_edits import W, _done, _video
from .test_director import _answer, _plan
from .test_motion import PATH, _framed
from .test_qc_export import client, wait_ready  # noqa: F401  (fixture)
from .test_timeline import _ok, _refused, _tl

MONO, WARM = (col.LOOKS[k][1].model_dump() for k in ("mono", "warm"))


def _one(bgr, **kw):
    return col.apply(np.full((2, 2, 3), bgr, np.uint8), col.matrix(col.Colour(**kw)))[0, 0].astype(int).tolist()


def test_each_setting_does_what_it_says():
    assert _one((40, 120, 200)) == [40, 120, 200], "natural changes nothing"
    b, g, r = _one((40, 120, 200), saturation=0)
    assert b == g == r == pytest.approx(0.2126 * 200 + 0.7152 * 120 + 0.0722 * 40, abs=1)
    b, g, r = _one((120, 120, 120), warmth=1)
    assert r > g > b and g == 120
    assert _one((60, 60, 60), contrast=1.5)[0] < 60 < 200 < _one((200, 200, 200), contrast=1.5)[0]
    assert _one((100, 100, 100), brightness=0.1) == [126] * 3 or _one((100, 100, 100), brightness=0.1) == [125] * 3
    assert _one((250, 250, 250), brightness=0.2) == [255] * 3, "it stops at white"


@pytest.mark.parametrize("look", col.LOOKS)
def test_the_browser_gets_the_renderers_colours(look):
    c = col.LOOKS[look][1]
    m = col.for_browser(c)
    if look == "natural":
        assert m is None and col.name(c) is None
        return
    rgba = np.array([200, 120, 40, 255]) / 255
    seen = np.clip(np.array(m).reshape(4, 5) @ [*rgba, 1.0], 0, 1) * 255
    drawn = col.apply(np.full((1, 1, 3), (40, 120, 200), np.uint8), col.matrix(c))[0, 0][::-1]
    assert np.abs(seen[:3] - drawn).max() <= 1 and seen[3] == 255 and col.name(c) == col.LOOKS[look][0]


def test_a_pieces_colour_wins_and_the_order_carries_it():
    tl, _ = _ok(_tl([0, 4], [10, 14], [20, 24]), [{"op": "SET_COLOUR", "colour": WARM}, {"op": "SET_COLOUR", "id": "p2", "colour": MONO},
                                                  {"op": "SET_COLOUR", "id": "p3", "colour": col.NATURAL.model_dump()}])
    plan, layer, segs = _framed(tl)
    assert [(c[0], c[1], c[4]) for c in plan.colours] == [(0, 4, 1.08), (4, 8, 0.0)], "a natural piece stays as filmed"
    assert FramePlan.from_dict(plan.to_dict()).colours == plan.colours
    back = tlm.from_clip(segs, layer)
    assert back.video.colour == tl.video.colour and [p.colour for p in back.video.items] == [p.colour for p in tl.video.items]
    draw, frame = drawer(plan, 180, 1.0), np.full((1080, 1920, 3), (40, 120, 200), np.uint8)
    mean = lambda t: draw(frame, t).reshape(-1, 3).mean(axis=0)  # noqa: E731
    assert np.ptp(mean(4.0)) < 1 and np.ptp(mean(3.99)) > 100 and np.allclose(mean(9), (40, 120, 200), atol=1)
    moved, _ = _ok(tl, [{"op": "MOVE_CLIP", "id": "p2", "to": 0}])
    assert _framed(moved)[0].colours[0][4] == 0.0


def test_split_keeps_the_colour_and_changes_no_cut_until_one_half_differs():
    tl, _ = _ok(_tl([0, 6]), [{"op": "SET_COLOUR", "id": "p1", "colour": MONO}, {"op": "SPLIT_CLIP", "id": "p1", "at": 3}])
    assert tlm.segments(tl) == [[0, 6]]
    assert tlm.segments(_ok(tl, [{"op": "SET_COLOUR", "id": "p2", "colour": None}])[0]) == [[0, 3], [3, 6]]


@pytest.mark.parametrize("colour, why", [({"saturation": 5}, "saturation"), ({"tint": 1}, "not part of"), ({"brightness": -1}, "brightness")])
def test_refusals(colour, why):
    assert why in _refused(_tl([0, 4]), [{"op": "SET_COLOUR", "colour": colour}])


def test_an_older_clip_has_no_colour():
    assert ed.colour_spans(None, [[0, 4]]) == [] and FramePlan.from_dict({**FramePlan("full", 1920, 1080, PATH).to_dict(), "colours": None}).colours == []


def test_the_director_picks_looks_only():
    a = _answer((4.1, 5.4, "cut", 1.0), (0.9, 2.1, "cut", 1.0), (7.9, 9.0, "cut", 1.0))
    a["pieces"][0]["colour"], a["pieces"][1]["colour"], a["colour"] = "mono", "same", "warm"
    p, ai = _plan(a)
    doc = tlm.Timeline(**p["timeline"])
    assert p["ok"] and p["refused"] == [] and doc.video.colour.model_dump() == WARM
    assert [x["colour"] for x in p["pieces"]] == ["Black and white", "Warm", "Warm"] and "flashback in mono" in ai.tasks[0]
    a["colour"] = "sepia"
    p, _ = _plan(a)
    assert p["ok"] and [r["reason"] for r in p["refused"]] == ["There is no look “sepia”"]


def test_a_coloured_clip_renders_and_its_captions_keep_their_colour(client, settings, tmp_path):  # noqa: F811
    body = {"source": "local", "path": str(_video(settings, tmp_path)), "rights_status": "own",
            "options": {"min_score": 0, "target_duration": 10, "duration_mode": "strict", "part_labels": False}}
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
    ops = [{"op": "SPLIT_CLIP", "id": "p1", "at": 3.0}, {"op": "SET_COLOUR", "id": "p1", "colour": MONO}]
    got = client.post(f"{base}/timeline/check", json={"ops": ops}).json()
    assert got["colours"] == [col.for_browser(col.LOOKS["mono"][1]), None]
    assert _done(client, client.post(f"{base}/timeline/ops", json={"ops": ops}).json()["job"]["id"])["status"] == "done"
    with client.app.state.ctx.session() as s:
        path = s.get(Clip, clip["id"]).vertical
    frames = [f.astype(int) for f in read_frames(settings, path, 0, 5.1, 30, (270, 480))]

    def spread(f):  # how coloured each pixel is
        return f.max(axis=2) - f.min(axis=2)

    grey, coloured = spread(frames[15]), spread(frames[100])  # t = 0.5 s: a caption is on screen
    band = slice(int(480 * 0.55), int(480 * 0.66))
    assert np.median(grey) < 8 and grey[:200].mean() < 8 and np.median(coloured) > 60
    assert (grey[band] > 100).sum() > 20, "the caption's highlight is still in colour"

    r = client.put(f"{base}/edits", json={"start": 0.8, "end": 6.0, "music_gap_db": 14})  # the manual editor keeps it
    assert r.status_code == 200 and _done(client, r.json()["job"]["id"])["status"] == "done"
    items = client.get(f"{base}/timeline").json()["timeline"]["video"]["items"]
    assert [p["colour"] for p in items] == [MONO, None]
