"""The learning loop (Phase 12, Stages 6 and 7): grouping maths, the owner's thresholds (5 to compare, 10 to
suggest), missing figures left out, nothing applied by itself, a history entry for every change and revert,
consent before "Explain Performance", and one experiment at a time."""

from __future__ import annotations

from datetime import timedelta

from clipforge import learning as lr
from clipforge.models import Clip, Moment, Project, Setting, VideoStat, iso, utcnow
from clipforge.pipelines import WEIGHTS_KEY

from .conftest import wait_for
from .test_analytics import client  # noqa: F401  (fixture)

AI = {"entertainment": 7, "emotion": 7, "surprise": 7, "retention": 7, "context": 7, "replay": 7, "standalone": 7,
      "hook": 7}


def seed(client, layout, views, *, category="funny", public_days=40, late=0, hook=7, stats=True):
    """A public Short with its decisions and, unless `stats` is off, figures fetched 7 (+late) days in."""
    now = utcnow()
    since = now - timedelta(days=public_days)
    with client.app.state.ctx.session() as s:
        p = s.query(Project).filter_by(title="learn").first()
        if p is None:
            p = Project(title="learn", source_kind="local", rights_status="own", options={"hook": "auto"})
            s.add(p)
            s.flush()
        m = Moment(project_id=p.id, start=0, end=30, peak=5, category=category, reason="r",
                   subscores={**AI, "hook": hook}, measured={"audio_quality": 8, "visual_quality": 8}, score=70)
        s.add(m)
        s.flush()
        vid = f"v{m.id}"
        c = Clip(project_id=p.id, moment_id=m.id, status="exported", review="approved", category=category,
                 score=70, duration=30, final={"layout": layout, "duration": 30.0, "score": 95},
                 meta={"title": f"Secret title {m.id}"},
                 youtube={"video_id": vid, "privacy": "public", "published_at": iso(since),
                          "uploaded_at": iso(since - timedelta(days=1))})
        s.add(c)
        s.flush()
        if stats:
            day = (since + timedelta(days=7 + late)).date().isoformat()
            metrics = {"views": views, "likes": 3}
            s.add(VideoStat(clip_id=c.id, video_id=vid, day=day, metrics=metrics,
                            sources={k: "actual" if v is not None else "unavailable" for k, v in metrics.items()}))
        s.commit()
        return c.id


def rec(layout, views):
    return {"decisions": {"layout": layout, "parts": {}, "score": 70},
            "outcomes": {"d7": {"day": "x", "metrics": {} if views is None else {"views": views}}, "d28": None}}


def test_grouping_maths_and_wording():
    recs = [rec("split", v) for v in (100, 200, 300, 400, 900)] + [rec("full", v) for v in (10, 20, 30, 40, 50, 60)]
    rep = lr.group_report(recs, "layout")
    split = next(g for g in rep["groups"] if g["value"] == "split")
    assert (split["n"], split["median"], split["min"], split["max"]) == (5, 300, 100, 900)
    assert (split["rest"]["n"], split["rest"]["median"]) == (6, 35)
    text = split["finding"]
    assert "have had higher median views at 7 days" in text and "n = 5 against 6" in text
    assert "300 against 35" in text and lr.CAUTION in text
    assert "will" not in text.lower() and "cause" in text  # never a prediction, always "not cause"


def test_below_five_nothing_is_compared_and_missing_figures_are_left_out():
    recs = [rec("split", v) for v in (100, 200, 300, 400)] + [rec("full", v) for v in (10, 20, 30, 40, 50)]
    recs += [rec("split", None)] * 3  # no figure from YouTube: left out, never zero
    rep = lr.group_report(recs, "layout")
    split = next(g for g in rep["groups"] if g["value"] == "split")
    assert split["n"] == 4 and not split["enough"] and "finding" not in split and "has 4 and 5" in split["needs"]
    assert rep["findings"] == []
    assert lr.suggestions(recs, {"hook": 1.0}, "v1", {"layout": "auto"}) == []


def test_a_late_reading_does_not_count_as_seven_days(client):
    seed(client, "split", 500, late=1)
    seed(client, "split", 900, late=5)  # fetched 12 days in: not a 7-day figure
    body = client.get("/api/learning").json()
    readings = sorted((r["outcomes"]["d7"] or {}).get("metrics", {}).get("views", -1) for r in body["records"])
    assert readings == [-1, 500]


def test_suggestions_need_ten_and_nothing_is_applied_by_itself(client):
    for i in range(9):
        seed(client, "split", 800 + i)
        seed(client, "full", 100 + i)
    assert client.get("/api/learning").json()["suggestions"] == []  # 9 against 9
    seed(client, "split", 850)
    seed(client, "full", 120)
    body = client.get("/api/learning").json()
    sug = next(x for x in body["suggestions"] if x["kind"] == "default")
    assert sug["key"] == "layout" and sug["before"] == "auto" and sug["after"] == "split"
    assert "n = 10 against 10" in sug["evidence"]["text"]
    for _ in range(3):
        client.get("/api/learning")
    assert client.get("/api/settings/defaults").json()["layout"] == "auto"  # looking changes nothing
    assert body["history"] == []


def test_apply_and_revert_keep_a_history_with_evidence(client):
    for i in range(10):
        seed(client, "split", 800 + i)
        seed(client, "full", 100 + i)
    sug = next(x for x in client.get("/api/learning").json()["suggestions"] if x["kind"] == "default")
    assert client.post("/api/learning/apply", json={"id": "not-a-real-one"}).status_code == 409
    r = client.post("/api/learning/apply", json={"id": sug["id"]})
    assert r.status_code == 200, r.text
    assert client.get("/api/settings/defaults").json()["layout"] == "split"
    hist = client.get("/api/learning").json()["history"]
    assert len(hist) == 1 and hist[0]["action"] == "applied" and hist[0]["before"] == "auto"
    assert hist[0]["evidence"]["n"] == 10 and "against" in hist[0]["evidence"]["text"]
    r = client.post(f"/api/learning/history/{hist[0]['n']}/revert")
    assert r.status_code == 200
    assert client.get("/api/settings/defaults").json()["layout"] == "auto"
    hist = client.get("/api/learning").json()["history"]
    assert [h["action"] for h in hist] == ["reverted", "applied"]
    assert client.post(f"/api/learning/history/{hist[1]['n']}/revert").status_code == 409


def test_a_weight_suggestion_is_applied_only_on_request_and_rescores(client):
    owner = {"entertainment": 0.1628, "emotion": 0.1008, "surprise": 0.1008, "retention": 0.2171, "context": 0.0775,
             "replay": 0.0775, "standalone": 0.0698, "hook": 0.1163, "audio_quality": 0.0388,
             "visual_quality": 0.0388}
    with client.app.state.ctx.session() as s:
        s.add(Setting(key=WEIGHTS_KEY, value=dict(owner)))
        s.commit()
    for i in range(12):  # the hook mark has gone with the views
        seed(client, "split" if i % 2 else "full", 100 + 50 * i, hook=2 + i % 9 if i < 9 else 9)
    body = client.get("/api/learning").json()
    corr = next(c for c in body["correlations"] if c["part"] == "hook")
    assert corr["n"] == 12 and corr["rho"] > 0.3
    sug = next(x for x in body["suggestions"] if x["kind"] == "weight" and x["key"] == "hook")
    assert sug["after"]["hook"] > sug["before"]["hook"]
    with client.app.state.ctx.session() as s:
        assert s.get(Setting, WEIGHTS_KEY).value == owner  # not until the owner applies it
    with client.app.state.ctx.session() as s:
        before = {m.id: m.score for m in s.query(Moment)}
    assert client.post("/api/learning/apply", json={"id": sug["id"]}).status_code == 200
    with client.app.state.ctx.session() as s:
        assert s.get(Setting, WEIGHTS_KEY).value["hook"] == sug["after"]["hook"]
        assert {m.id: m.score for m in s.query(Moment)} != before  # every moment re-scored, without the AI
    body = client.get("/api/learning").json()
    assert not any(x["kind"] == "weight" and x["key"] == "hook" for x in body["suggestions"])  # same evidence: not again
    hist = body["history"]
    client.post(f"/api/learning/history/{hist[0]['n']}/revert")
    assert any(x["key"] == "hook" for x in client.get("/api/learning").json()["suggestions"])  # reverted: offered again
    with client.app.state.ctx.session() as s:
        assert s.get(Setting, WEIGHTS_KEY).value == lr.clean_weights(owner)


def test_explain_needs_consent_and_sends_exactly_what_was_shown(client, fake_ai):
    for i in range(6):
        seed(client, "split", 900 + i)
        seed(client, "full", 100 + i)
    preview = client.get("/api/learning/explain/preview").json()
    assert preview["shorts"] == 12 and not hasattr(fake_ai, "explain_tasks")  # looking sends nothing
    assert "Secret title" not in preview["text"] and "v1" not in preview["payload"]["shorts"][0].values()
    assert "learn" not in preview["text"]  # no project name
    assert client.post("/api/learning/explain", json={"consent": False, "hash": preview["hash"]}).status_code == 422
    assert client.post("/api/learning/explain", json={"consent": True, "hash": "0" * 64}).status_code == 409
    r = client.post("/api/learning/explain", json={"consent": True, "hash": preview["hash"]})
    assert r.status_code == 200, r.text
    job = wait_for(lambda: (j := client.get(f"/api/jobs/{r.json()['id']}").json())["status"]
                   in ("done", "failed") and j)
    assert job["status"] == "done", job
    assert fake_ai.explain_tasks == [preview["text"]]  # exactly the previewed text, once
    expl = client.get("/api/learning").json()["explanation"]
    assert "http" not in str(expl["patterns"]) and expl["caveats"][-1] == lr.CAUTION and expl["by"] == "fake-ai"


def test_one_experiment_at_a_time_with_its_result(client):
    body = {"name": "Split screen against full", "dimension": "layout", "a": "split", "b": "full", "days": 14}
    e = client.post("/api/learning/experiments", json=body).json()
    assert e["status"] == "running"
    assert client.post("/api/learning/experiments", json=body).status_code == 409
    assert client.post("/api/learning/experiments", json={**body, "dimension": "nope"}).status_code == 422
    running = client.get("/api/learning").json()["experiments"][0]
    assert "Too few to tell" in running["result"]["conclusion"]
    # Shorts published while it runs (their figures are back-dated here to simulate a week later)
    with client.app.state.ctx.session() as s:
        row = s.get(Setting, lr.EXPERIMENTS_KEY)
        start = utcnow() - timedelta(days=20)
        row.value = [{**row.value[0], "started_at": iso(start), "ends_at": iso(start + timedelta(days=14))}]
        s.commit()
    for i in range(5):
        seed(client, "split", 700 + i, public_days=15)
        seed(client, "full", 200 + i, public_days=15)
    seed(client, "split", 5000, public_days=30)  # before it started: not counted
    ended = client.post(f"/api/learning/experiments/{e['id']}/end").json()
    assert ended["status"] == "ended" and ended["result"]["arms"]["a"]["n"] == 5
    assert "“split” has had higher median views" in ended["result"]["conclusion"]
    assert "n = 5 against 5" in ended["result"]["conclusion"]
    assert client.post(f"/api/learning/experiments/{e['id']}/end").status_code == 409
    assert client.post("/api/learning/experiments", json=body).status_code == 200  # the next one may start


def test_strategy_only_from_groups_of_five(client):
    for i in range(5):
        seed(client, "split", 900 + i, category="funny")
        seed(client, "full", 100 + i, category="skill")
    recs = client.get("/api/learning").json()["strategy"]
    texts = {r["text"] for r in recs}
    assert "Make more Shorts with category “funny”." in texts and "Make more Shorts with layout “split”." in texts
    assert not any("“full”" in x or "“skill”" in x for x in texts)  # the mirror image of the same finding
    assert all(r["n"] >= 5 and r["rest_n"] >= 5 and lr.CAUTION in r["evidence"] for r in recs)
