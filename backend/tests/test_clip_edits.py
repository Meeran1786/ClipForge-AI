"""Manual clip editor (11.5): bounds checked at word edges, "cut here anyway" recorded, a caption word fix keeps
its timing, revisions kept and restored (the AI's cut exactly), a corrupt layer falls back to the AI version,
re-cutting keeps the edits, and the source file is never changed."""

from __future__ import annotations

import hashlib
import subprocess

from clipforge import clip_edits as ed
from clipforge.models import Clip, ClipRevision, TranscriptSegment

from .conftest import wait_for
from .test_qc_export import client, wait_ready  # noqa: F401  (fixture)

WORDS = [("We", 1.0, 1.3), ("went", 1.3, 1.6), ("in.", 1.6, 2.0), ("Then", 4.0, 4.3), ("chat", 4.3, 4.7),
         ("went", 4.7, 5.0), ("wild.", 5.0, 5.5), ("Okay", 8.0, 8.4), ("fine.", 8.4, 8.8)]
W = [{"s": s, "e": e, "w": w, "p": 0.9} for w, s, e in WORDS]


def test_bounds_are_checked_at_word_edges():
    assert ed.check_bounds(W, 0.5, 6.0, 12.0) == ([], [])  # between sentences
    soft, hard = ed.check_bounds(W, 4.5, 9.0, 12.0)
    assert hard == [] and any("start cuts into the word “chat”" in p for p in soft)
    assert any("mid-sentence, just after “Then”" in p for p in soft)
    soft, _ = ed.check_bounds(W, 0.5, 4.7, 12.0)
    assert any("end stops mid-sentence" in p for p in soft) and not any("cuts into" in p for p in soft)
    soft, _ = ed.check_bounds(W, 0.5, 4.5, 12.0)
    assert any("end cuts into the word “chat”" in p for p in soft)
    assert ed.check_bounds(W, 4.3, 4.3 + 2.0, 12.0)[1] == ["A Short must be at least 3 s."]
    assert "only 12.0 s long" in ed.check_bounds(W, 2.0, 13.0, 12.0)[1][0]
    assert ed.check_bounds(W, 0.0, 200.0, None)[1] == ["A Short can be at most 180 s."]


def test_segments_keep_the_removed_dead_air_and_word_fixes_keep_timing():
    ai = [[1.0, 2.0], [4.0, 5.5], [8.0, 8.8]]
    assert ed.segments_for(ai, 0.5, 9.5) == [[0.5, 2.0], [4.0, 5.5], [8.0, 9.5]]
    assert ed.segments_for(ai, 4.2, 6.0) == [[4.2, 6.0]]
    assert ed.segments_for(ai, 2.5, 3.5) == [[2.5, 3.5]]  # inside a gap the AI cut out
    fixed, changed = ed.apply_words(W, {"4.300": "Chat"})
    assert [w["w"] for w in fixed][3:6] == ["Then", "Chat", "went"] and len(fixed) == len(W)
    assert (fixed[4]["s"], fixed[4]["e"], fixed[4]["edited"]) == (4.3, 4.7, True)
    assert changed == [{"t": 4.3, "heard": "chat", "shown": "Chat"}]
    try:
        ed.EditLayer(start=0, end=5, words={"4.3": "two words"})
        raise AssertionError("a fix with a space must be refused")
    except ValueError as e:
        assert "one word" in str(e)


def test_a_corrupt_layer_falls_back():
    assert ed.parse(None) == (None, None)
    layer, problem = ed.parse({"start": "soon", "end": 4})
    assert layer is None and "AI version is used" in problem
    assert ed.parse({"start": 5, "end": 4})[0] is None


def test_a_clip_can_have_its_own_style_and_music_level():
    from clipforge.captions import CaptionStyle

    project = CaptionStyle(preset="viral")
    layer = {"start": 0, "end": 5, "caption_style": {"preset": "podcast"}, "music_gap_db": 20}
    assert ed.style_for(layer, project).preset == "podcast"
    assert ed.style_for(None, project) is project and ed.style_for({"start": 0, "end": 5}, project) is project
    assert ed.gap_for(layer, 14) == 20 and ed.gap_for(None, 14) == 14
    assert ed.parse({**layer, "caption_style": {"preset": "nope"}})[0] is None  # a bad style: the AI version
    assert ed.parse({**layer, "music_gap_db": 99})[0] is None


def _video(settings, tmp_path):
    video = tmp_path / "talk.mp4"
    subprocess.run([settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=s=1280x720:r=30:d=12", "-f", "lavfi", "-i", "sine=f=440:d=12", "-c:v", "libx264",
                    "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(video)], check=True)
    return video


def _done(client, job_id):
    return wait_for(lambda: (j := client.get(f"/api/jobs/{job_id}").json())["status"] in ("done", "failed") and j,
                    timeout=180)


def test_editing_a_clip_through_the_app(client, settings, tmp_path):  # noqa: F811
    video = _video(settings, tmp_path)
    source_hash = hashlib.sha256(video.read_bytes()).hexdigest()
    body = {"source": "local", "path": str(video), "rights_status": "own",
            "options": {"min_score": 0, "target_duration": 10, "duration_mode": "strict", "part_labels": False}}
    project = wait_ready(client, client.post("/api/projects", json=body).json()["id"])
    pid = project["id"]
    [clip] = client.get(f"/api/projects/{pid}/clips").json()
    cid = clip["id"]
    with client.app.state.ctx.session() as s:  # a known transcript and AI cut
        for r in s.query(TranscriptSegment).filter_by(project_id=pid).all():
            s.delete(r)
        s.add(TranscriptSegment(project_id=pid, chunk=0, start=1.0, end=8.8, text="...", words=W))
        row = s.get(Clip, cid)
        row.segments, row.start, row.end, row.duration = [[0.5, 6.0]], 0.5, 6.0, 5.5
        s.commit()
    base = f"/api/projects/{pid}/clips/{cid}"

    got = client.get(f"{base}/edits").json()
    assert got["edited"] is False and got["ai"]["segments"] == [[0.5, 6.0]] and len(got["words"]) == len(W)
    v = client.post(f"{base}/edits/validate", json={"start": 4.5, "end": 9.0}).json()
    assert v["problems"] and v["blocking"] == [] and v["duration"] == 4.5

    r = client.put(f"{base}/edits", json={"start": 4.5, "end": 9.0})
    assert r.status_code == 409 and r.json()["problems"], r.text  # a mid-word cut needs the override
    assert client.put(f"{base}/edits", json={"start": 4.5, "end": 6.0}).status_code == 422  # too short: never
    r = client.put(f"{base}/edits", json={"start": 4.5, "end": 9.0, "cut_anyway": True})
    assert r.status_code == 200, r.text
    assert any("cuts into the word" in p for p in r.json()["recorded_problems"])
    assert _done(client, r.json()["job"]["id"])["status"] == "done"
    [clip] = client.get(f"/api/projects/{pid}/clips").json()
    assert clip["edited"] and clip["segments"] == [[4.5, 9.0]] and clip["has_vertical"]
    assert clip["captions"]["word_count"] == 5  # went wild. Okay fine. (+ "chat" cut into, kept as heard)

    # a caption word fix: same timing, marked as the owner's
    r = client.put(f"{base}/edits", json={"start": 0.5, "end": 6.0, "words": {"4.3": "CHAT!"}})
    assert r.status_code == 200, r.text
    assert _done(client, r.json()["job"]["id"])["status"] == "done"
    [clip] = client.get(f"/api/projects/{pid}/clips").json()
    assert clip["captions"]["edited_words"] == [{"t": 4.3, "heard": "chat", "shown": "CHAT!"}]
    shown = [w for ln in clip["captions"]["lines"] for w in ln["words"] if w["w"] == "CHAT!"]
    assert shown and abs(shown[0]["s"] - (4.3 - 0.5)) < 0.01  # on the clip's clock, timing unchanged

    revs = client.get(f"{base}/revisions").json()
    assert [x["kind"] for x in revs] == ["edit", "edit", "ai"] and revs[-1]["segments"] == [[0.5, 6.0]]
    assert revs[1]["note"].startswith("Cut here anyway")
    r = client.post(f"{base}/restore", json={"to": "revision", "revision_id": revs[1]["id"]})
    assert r.status_code == 200 and _done(client, r.json()["job"]["id"])["status"] == "done"
    assert client.get(f"/api/projects/{pid}/clips").json()[0]["segments"] == [[4.5, 9.0]]

    # re-cutting the project keeps the edits on the same moment
    options = {**client.get(f"/api/projects/{pid}").json()["options"], "target_duration": 11}
    assert client.patch(f"/api/projects/{pid}/options", json=options).status_code == 200
    wait_ready(client, pid)
    [recut] = client.get(f"/api/projects/{pid}/clips").json()
    assert recut["edited"] and recut["segments"] == [[4.5, 9.0]]
    with client.app.state.ctx.session() as s:
        assert s.query(ClipRevision).filter_by(clip_id=recut["id"]).count() == 4  # the history followed it
    client.patch(f"/api/projects/{pid}/clips/{recut['id']}", json={"review": "approved"})
    client.post(f"/api/projects/{pid}/render-final", json={})
    wait_ready(client, pid)
    [final] = client.get(f"/api/projects/{pid}/clips").json()
    q = final["final"]["qc"]  # the edited clip is checked like any other
    assert q["checks"] and abs(final["final"]["duration"] - 4.5) < 0.2, final["final"]

    r = client.post(f"/api/projects/{pid}/clips/{recut['id']}/restore", json={"to": "ai"})
    assert r.status_code == 200 and _done(client, r.json()["job"]["id"])["status"] == "done"
    [back] = client.get(f"/api/projects/{pid}/clips").json()
    with client.app.state.ctx.session() as s:
        ai = s.get(Clip, back["id"])
        assert ai.edits is None and back["edited"] is False
    assert back["captions"]["edited_words"] == []

    with client.app.state.ctx.session() as s:  # a corrupt layer: the AI version is used, nothing breaks
        row = s.get(Clip, back["id"])
        row.edits = {"start": "soon", "words": 3}
        s.commit()
    got = client.get(f"/api/projects/{pid}/clips/{back['id']}/edits").json()
    assert got["edited"] is False and "AI version is used" in got["problem"]
    assert hashlib.sha256(video.read_bytes()).hexdigest() == source_hash  # the source was never written to

    # only the style and music level: the cut is not checked again, and the clip renders in its own style
    r = client.put(f"/api/projects/{pid}/clips/{back['id']}/edits",
                   json={"start": back["start"], "end": back["end"], "caption_style": {"preset": "podcast"},
                         "music_gap_db": 20})
    assert r.status_code == 200, r.text
    assert _done(client, r.json()["job"]["id"])["status"] == "done"
    [styled] = client.get(f"/api/projects/{pid}/clips").json()
    assert styled["captions"]["style"]["preset"] == "podcast" and styled["segments"] == back["segments"]
    assert client.get(f"/api/projects/{pid}").json()["options"]["caption_style"]["preset"] != "podcast"
