"""Agent Studio A5: one instruction becomes a new, finished and checked Short that waits for the owner's approval.
No existing clip changes, each step is measured, and cutting the project again keeps the Short."""

from __future__ import annotations

from pathlib import Path

import pytest

from clipforge import director as d
from clipforge.measure import Measured, _tree
from clipforge.models import Clip, Job, Project, TranscriptSegment

from .test_clip_edits import W, _done, _video
from .test_director import _answer
from .test_qc_export import client, wait_ready  # noqa: F401  (fixture)


def test_only_the_tree_of_this_process_is_counted():
    assert _tree([(1, 0), (5, 1), (6, 5), (7, 2), (5, 5)], 5) == {5, 6}
    with Measured() as m:
        pass
    assert m.result()["seconds"] < 5 and (m.result()["peak_mb"] is None or m.result()["peak_mb"] > 5)


@pytest.mark.parametrize("segments, valid, problem", [
    ([[3.92, 5.65], [0.92, 2.15]], True, None),
    ([[4.3, 5.65]], False, "starts mid-sentence"),  # “chat went wild.”
    ([[0.92, 2.15], [3.92, 4.95]], False, "ends mid-sentence"),
    ([[20.0, 25.0]], True, None),  # nobody speaks: there is no sentence to break
])
def test_the_report_is_measured_from_the_words(segments, valid, problem):
    ok, report = d.short_report(segments, W, 20)
    assert ok is valid and report["requested_seconds"] == 20
    assert (problem is None and report["problems"] == []) or problem in report["problems"][0]
    assert report["event_complete"] is None, "what was not measured is not claimed"


def test_one_instruction_to_a_finished_short(client, settings, tmp_path, fake_ai):  # noqa: F811
    body = {"source": "local", "path": str(_video(settings, tmp_path)), "rights_status": "own",
            "options": {"min_score": 0, "target_duration": 10, "duration_mode": "strict", "part_labels": False}}
    pid = wait_ready(client, client.post("/api/projects", json=body).json()["id"])["id"]
    run = f"/api/projects/{pid}/studio/run"
    [before] = client.get(f"/api/projects/{pid}/clips").json()
    with client.app.state.ctx.session() as s:
        for r in s.query(TranscriptSegment).filter_by(project_id=pid).all():
            s.delete(r)
        s.add(TranscriptSegment(project_id=pid, chunk=0, start=1.0, end=8.8, text="We went in. Then chat went wild.", words=W))
        s.get(Project, pid).rights_status = "unverified"
        s.commit()
    assert client.get(run).json() == {"job_id": None}
    assert client.post(run, json={"preset": "story"}).status_code == 403, "no rights, no request"
    with client.app.state.ctx.session() as s:
        s.get(Project, pid).rights_status = "own"
        s.commit()
    assert client.post(run, json={}).status_code == 422

    # a plan that cannot be used stops the run, makes nothing and leaves the project usable
    fake_ai.director_answer = _answer((900, 920, "cut", 1.0))
    job = _done(client, client.post(run, json={"instruction": "Open on chat"}).json()["id"])
    assert job["status"] == "failed" and "past the end" in job["error"]
    assert len(client.get(f"/api/projects/{pid}/clips").json()) == 1
    assert client.get(f"/api/projects/{pid}").json()["status"] == "ready"

    fake_ai.director_answer = _answer((4.0, 5.5, "cut", 1.0), (1.0, 2.0, "dip", 1.0), (8.0, 8.8, "cut", 1.0),
                                      not_possible=["add an explosion"])
    plans = len(fake_ai.director_tasks)
    job = _done(client, client.post(run, json={"instruction": "Open on chat"}).json()["id"])
    assert job["status"] == "done", job["error"]
    assert len(fake_ai.director_tasks) == plans + 1 and len(fake_ai.meta_tasks) == 1, "one plan, one text request"
    assert "(empty)" in fake_ai.director_tasks[-1], "a new Short starts from nothing"

    clips = client.get(f"/api/projects/{pid}/clips").json()
    old, new = next(c for c in clips if c["id"] == before["id"]), next(c for c in clips if c["id"] != before["id"])
    assert {k: old[k] for k in ("segments", "review", "edited", "final")} == {k: before[k] for k in ("segments", "review", "edited", "final")}
    assert new["segments"] == [[3.92, 5.65], [0.92, 2.15], [7.92, 8.95]] and new["rank"] == 101 and new["parts"] == 1
    assert new["valid"] and new["meta"]["title"] and new["final"]["exists"] and new["final"]["qc"]["checks"]
    assert (new["final"]["width"], new["final"]["height"]) == (1080, 1920)
    assert new["review"] == "pending" and "approved" in new["export_blocker"], "the owner decides"

    got = client.get(run).json()
    assert got["clip_id"] == new["id"] and got["not_possible"] == ["add an explosion"]
    assert all(x["status"] == "done" and x["seconds"] is not None for x in got["steps"]) and len(got["steps"]) == 9
    assert got["totals"]["seconds"] > 0 and got["totals"]["requests"] >= 1 and got["totals"]["retries"] == 0
    plan = client.get(f"/api/projects/{pid}/clips/{new['id']}/director").json()
    assert plan["status"] == "done" and plan["plan"]["applied"]

    # the new Short is edited like any other, its ending is measured again, and it survives a new cut of the project
    base = f"/api/projects/{pid}/clips/{new['id']}/timeline"
    items = client.get(base).json()["timeline"]["video"]["items"]
    trim = [{"op": "MOVE_CLIP", "id": items[0]["id"], "to": 2}, {"op": "TRIM_CLIP", "id": items[0]["id"], "src_out": 4.95}]
    r = client.post(f"{base}/ops", json={"ops": trim, "cut_anyway": True})
    assert r.status_code == 200 and not r.json()["clip"]["valid"] and "ends mid-sentence" in r.json()["clip"]["report"]["problems"][0]
    assert _done(client, r.json()["job"]["id"])["status"] == "done"
    assert client.post(f"/api/projects/{pid}/cut").status_code == 200
    wait_ready(client, pid)
    clips = client.get(f"/api/projects/{pid}/clips").json()
    again = next(c for c in clips if c["id"] == new["id"])
    assert again["segments"] == r.json()["clip"]["segments"] and again["has_vertical"]
    assert sum(c["rank"] < 100 for c in clips) == 1
    with client.app.state.ctx.session() as s:
        assert Path(s.get(Clip, new["id"]).preview).is_file()
        assert s.get(Project, pid).analysis["clips"]["edits_dropped"] == 0

    # stopped right after the Short was made: doing the step again finds it instead of making a second one
    with client.app.state.ctx.session() as s:
        row = s.query(Job).filter_by(project_id=pid, kind="agent_edit").order_by(Job.id.desc()).first()
        jid = row.id
        for st in row.stages[2:]:
            st.status, st.result = "pending", None
        row.status = "failed"
        s.commit()
    client.post(f"/api/jobs/{jid}/retry")
    assert _done(client, jid)["status"] == "done"
    assert len(client.get(f"/api/projects/{pid}/clips").json()) == len(clips)
    assert len(fake_ai.director_tasks) == plans + 1, "a resumed run never asks for the plan again"
