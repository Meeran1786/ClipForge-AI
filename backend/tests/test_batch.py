"""Batch processing (11.7): priority order, queue position, pause and resume at a stage boundary, the free-
space check, duplicate sources, and several videos in one request."""

from __future__ import annotations

import shutil

from clipforge.ingest import link_fingerprint
from clipforge.jobs import JobWorker, Pipeline, StageDef
from clipforge.jobs.engine import queue_positions
from clipforge.media import file_fingerprint
from clipforge.models import Job, Project

from .conftest import wait_for
from .test_jobs import Recorder, make_worker, status_of
from .test_qc_export import client  # noqa: F401  (fixture)


def tagged_worker(settings, db, bus, order: list[str]) -> JobWorker:
    def stage(ctx):
        order.append(ctx.params["tag"])
        return {}

    return JobWorker(settings, db, bus, {"demo": Pipeline(stages=[StageDef("only", "Only", stage)])})


def test_higher_priority_runs_first_then_oldest(settings, db, bus):
    order: list[str] = []
    worker = tagged_worker(settings, db, bus, order)
    a = worker.enqueue("demo", params={"tag": "a"})
    b = worker.enqueue("demo", params={"tag": "b"})
    c = worker.enqueue("demo", params={"tag": "c"})
    worker.set_priority(c["id"], 5)
    assert worker.set_priority(b["id"], 99)["priority"] == 10  # kept within the range
    with db() as s:
        assert queue_positions(s) == {b["id"]: 1, c["id"]: 2, a["id"]: 3}
    worker.start()
    try:
        wait_for(lambda: len(order) == 3)
    finally:
        worker.stop()
    assert order == ["b", "c", "a"]


def test_pause_stops_at_a_stage_boundary_and_resume_continues(settings, db, bus):
    rec = Recorder()
    rec.block.clear()
    worker = make_worker(settings, db, bus, rec, slow="a")
    worker.start()
    try:
        job = worker.enqueue("demo")
        assert rec.entered.wait(5)
        assert worker.pause(job["id"])["pausing"] is True
        rec.block.set()  # stage a finishes; the job stops before b
        wait_for(lambda: status_of(db, job["id"]) == "paused")
        assert rec.calls == ["a"]
        with db() as s:
            row = s.get(Job, job["id"])
            assert [st.status for st in row.stages] == ["done", "pending", "pending"]
            assert "Resume" in row.stages[1].message
        worker.resume(job["id"])
        wait_for(lambda: status_of(db, job["id"]) == "done")
    finally:
        worker.stop()
    assert rec.calls == ["a", "b", "c"]  # a was not run again


def test_a_paused_queued_job_waits_and_survives_a_restart(settings, db, bus):
    rec = Recorder()
    worker = make_worker(settings, db, bus, rec)
    job = worker.enqueue("demo")
    assert worker.pause(job["id"])["status"] == "paused"
    worker.start()
    worker.stop()
    assert status_of(db, job["id"]) == "paused" and rec.calls == []
    again = make_worker(settings, db, bus, rec)
    again.start()  # recovering after a restart leaves it paused
    try:
        assert status_of(db, job["id"]) == "paused"
        again.resume(job["id"])
        wait_for(lambda: status_of(db, job["id"]) == "done")
    finally:
        again.stop()


def test_a_heavy_job_does_not_start_on_a_nearly_full_drive(settings, db, bus):
    ran = []
    worker = JobWorker(settings, db, bus, {"cut": Pipeline(stages=[StageDef("x", "X", lambda ctx: ran.append(1))])})
    worker.free_bytes = lambda: int(1.2 * 1024**3)
    worker.start()
    try:
        job = worker.enqueue("cut")
        wait_for(lambda: status_of(db, job["id"]) == "failed")
    finally:
        worker.stop()
    with db() as s:
        assert "1.2 GB is free" in s.get(Job, job["id"]).error
    assert ran == []
    assert worker.resource_blocker("analytics") is None  # light jobs are not held back


def test_fingerprints():
    same = ["https://www.youtube.com/watch?v=abcDEF12345&t=30s", "https://youtu.be/abcDEF12345?si=x",
            "https://youtube.com/shorts/abcDEF12345", "https://m.youtube.com/watch?feature=share&v=abcDEF12345"]
    assert {link_fingerprint(u) for u in same} == {"youtube:abcDEF12345"}
    assert link_fingerprint("https://www.twitch.tv/videos/123456?t=1h") == "twitch:123456"
    assert link_fingerprint("https://example.com/v.mp4") is None


def test_a_duplicate_source_asks_first(client, sample_video):
    body = {"source": "local", "path": str(sample_video), "rights_status": "own"}
    first = client.post("/api/projects", json=body)
    assert first.status_code == 201
    again = client.post("/api/projects", json=body)
    assert again.status_code == 409 and "Already a project" in again.json()["error"]
    assert client.post("/api/projects", json={**body, "allow_duplicate": True}).status_code == 201
    with client.app.state.ctx.session() as s:
        assert {p.fingerprint for p in s.query(Project)} == {file_fingerprint(sample_video)}


def test_several_videos_in_one_request(client, sample_video, tmp_path):
    other = tmp_path / "other.mp4"
    shutil.copyfile(sample_video, other)
    with open(other, "ab") as f:
        f.write(b"\0" * 2048)  # a different file
    body = {"items": [{"source": "local", "path": str(sample_video)}, {"source": "local", "path": str(other)},
                      {"source": "local", "path": str(sample_video)},  # the same video twice
                      {"source": "local", "path": str(tmp_path / "missing.mp4")}],
            "rights_status": "own", "options": {"target_duration": 20}}
    r = client.post("/api/projects/batch", json=body)
    assert r.status_code == 201, r.text
    out = r.json()
    assert len(out["created"]) == 2 and len(out["skipped"]) == 2
    assert out["skipped"][0]["duplicate"] is True and "not found" in out["skipped"][1]["reason"]
    for p in out["created"]:
        assert p["rights_status"] == "own" and p["options"]["target_duration"] == 20
    jobs = client.get("/api/jobs").json()
    assert all("queue_position" in j for j in jobs)
    wait_for(lambda: all(j["status"] in ("done", "failed") for j in client.get("/api/jobs").json()), timeout=120)
