"""Suggest hooks (Phase 12, Stage 5): one AI request per press, links removed, no clickbait titles, edges
placed by Smart Duration, nothing applied until the owner chooses, owner edits kept, and no AI call while
cutting or rendering."""

from __future__ import annotations

from clipforge import hooks as hk
from clipforge.duration import Context, DurationSettings, Word
from clipforge.models import Moment

from .conftest import wait_for
from .test_qc_export import client, wait_ready  # noqa: F401  (fixture)


def cut_project(client, sample_video):
    body = {"source": "local", "path": str(sample_video), "rights_status": "own",
            "options": {"min_score": 0, "target_duration": 10}}
    project = wait_ready(client, client.post("/api/projects", json=body).json()["id"])
    clips = client.get(f"/api/projects/{project['id']}/clips").json()
    return project, clips


def suggest(client, project_id, clip_ids):
    r = client.post(f"/api/projects/{project_id}/suggest-hooks", json={"clip_ids": clip_ids})
    assert r.status_code == 200, r.text
    return wait_for(lambda: (j := client.get(f"/api/jobs/{r.json()['id']}").json())["status"]
                    in ("done", "failed") and j, timeout=60)


def test_clickbait_check():
    said = "we got 3 kills and then chat went wild"
    assert hk.clickbait_problems("Three kills, then chat goes wild", said) == []
    assert hk.clickbait_problems("3 kills in a row", said) == []
    assert "the number 100 is not said in the clip" in hk.clickbait_problems("100 kills in a row", said)
    assert any("bait phrase" in p for p in hk.clickbait_problems("You won't believe this", said))
    assert "mostly capital letters" in hk.clickbait_problems("CHAT GOES WILD NOW", said)
    assert "stacked punctuation" in hk.clickbait_problems("Chat goes wild!!", said)


def test_one_request_suggestions_only_and_nothing_applied(client, sample_video, fake_ai):
    project, clips = cut_project(client, sample_video)
    before = {c["id"]: (c["meta"], c["title_overlay"]) for c in clips}
    job = suggest(client, project["id"], [c["id"] for c in clips])
    assert job["status"] == "done", job
    assert len(fake_ai.hook_tasks) == 1  # one request for every clip
    after = client.get(f"/api/projects/{project['id']}/clips").json()
    for c in after:
        sug = c["suggestions"]
        assert sug["hooks"] and len(sug["captions"]) == 2 and sug["by"] == "fake-ai"
        assert sug["titles"] == ["Chat gets a warm hello", "Hello see"]  # the link is taken out of the third
        assert [r["text"] for r in sug["refused_titles"]] == ["You won't believe this hello!!!"]
        assert "http" not in str(sug) and "spam.test" not in sug["summary"]
        assert (c["meta"], c["title_overlay"]) == before[c["id"]]  # nothing applied by itself
    assert client.get(f"/api/projects/{project['id']}").json()["status"] == "ready"


def test_the_owner_edits_and_chooses(client, sample_video, fake_ai):
    project, [clip, *_] = cut_project(client, sample_video)
    suggest(client, project["id"], [clip["id"]])
    base = f"/api/projects/{project['id']}/clips/{clip['id']}/suggestions"
    edited = client.patch(base, json={"hooks": ["My own hook https://x.test"], "summary": "Mine"}).json()["suggestions"]
    assert edited["hooks"] == ["My own hook"] and edited["summary"] == "Mine" and edited["edited"]
    r = client.post(base + "/use", json={"kind": "hook", "text": "My own hook"}).json()
    assert r["title_overlay"]["text"] == "My own hook" and r["title_overlay"]["enabled"]
    r = client.post(base + "/use", json={"kind": "title", "text": "Chat gets a warm hello"}).json()
    assert "no text yet" in r["note"]  # kept for when the text is written
    # the final render writes the text: the chosen title is used, the credits are still written by code
    client.patch(f"/api/projects/{project['id']}/clips/{clip['id']}", json={"review": "approved"})
    client.post(f"/api/projects/{project['id']}/render-final", json={"clip_ids": [clip["id"]]})
    wait_ready(client, project["id"])
    done = next(c for c in client.get(f"/api/projects/{project['id']}/clips").json() if c["id"] == clip["id"])
    assert done["meta"]["title"] == "Chat gets a warm hello"
    # asking again keeps the owner's choices: their opening title and title are not touched
    suggest(client, project["id"], [clip["id"]])
    again = next(c for c in client.get(f"/api/projects/{project['id']}/clips").json() if c["id"] == clip["id"])
    assert again["title_overlay"]["text"] == "My own hook" and again["meta"]["title"] == "Chat gets a warm hello"


def test_edges_go_through_smart_duration_and_cutting_asks_no_ai(client, sample_video, fake_ai):
    project, [clip, *_] = cut_project(client, sample_video)

    def answer(ids, task):
        import re

        nums = [int(n) for n in re.findall(r"\[(\d+)\]", task)]
        return {"suggestions": [{"id": i, "hooks": ["h"], "titles": ["A title"], "captions": [], "summary": "s",
                                 "ending": "e", "why_watch": "w", "start_word": nums[0], "end_word": nums[-1]}
                                for i in ids]}

    fake_ai.hook_answer = answer
    suggest(client, project["id"], [clip["id"]])
    clip = next(c for c in client.get(f"/api/projects/{project['id']}/clips").json() if c["id"] == clip["id"])
    edges = clip["suggestions"]["edges"]
    assert edges is not None and "usable" in edges
    if edges["usable"]:
        assert {"start", "end", "core_start", "core_end"} <= set(edges)
    else:
        assert edges["why"]  # an edge that cannot be used says why
    base = f"/api/projects/{project['id']}/clips/{clip['id']}/suggestions/use"
    if edges["usable"]:
        r = client.post(base, json={"kind": "edges"}).json()
        assert "Cut again" in r["note"]
        with client.app.state.ctx.session() as s:
            m = s.get(Moment, clip["moment_id"])
            assert (m.core_start, m.core_end) == (edges["core_start"], edges["core_end"])
        tasks = len(fake_ai.hook_tasks) + len(fake_ai.text_tasks) + len(fake_ai.meta_tasks)
        assert client.post(f"/api/projects/{project['id']}/cut").status_code == 200
        wait_ready(client, project["id"])
        assert len(fake_ai.hook_tasks) + len(fake_ai.text_tasks) + len(fake_ai.meta_tasks) == tasks
    else:
        assert client.post(base, json={"kind": "edges"}).status_code == 409


def test_edges_preview_is_placed_by_smart_duration_not_copied():
    words = [Word(i * 0.5, i * 0.5 + 0.4, w) for i, w in enumerate(
        "so I jump. and then I land. chat goes wild. what a play. okay next.".split())]
    c = hk.HookClip(id=1, category="funny", reason=None, said="", duration=5, words=hk.number_words(words, 0, 8),
                    clip_start=0.0, clip_end=8.0)
    st = DurationSettings(target=4, mode="flexible")
    p = hk.edges_preview(c, {"start_word": 1, "end_word": 9}, Context(words=words, duration=10), st, None)
    assert p["core_start"] == 0.5 and p["core_end"] == 4.9
    # the cut itself is Smart Duration's: on whole sentences, so it starts at "so", not mid-sentence at "I"
    sentence_starts = [0.0, 1.5, 3.5, 5.0, 6.5]  # "so", "and", "chat", "what", "okay"
    assert min(abs(p["start"] - s) for s in sentence_starts) < 0.3 and p["start"] != p["core_start"]
    assert hk.edges_preview(c, {"start_word": 9, "end_word": 1}, Context(words=words), st, None)["usable"] is False
    assert hk.edges_preview(c, {"start_word": 999, "end_word": 1000}, Context(words=words), st, None)["usable"] is False
    assert hk.edges_preview(c, {"start_word": None, "end_word": None}, Context(words=words), st, None) is None


def test_without_an_ai_nothing_is_suggested_and_the_project_is_unchanged(client, sample_video, fake_ai):
    from clipforge.ai.base import AIError

    project, [clip, *_] = cut_project(client, sample_video)

    def fail(ids, task):
        raise AIError("no provider")

    fake_ai.hook_answer = fail
    job = suggest(client, project["id"], [clip["id"]])
    assert job["status"] == "failed" and "no provider" in job["error"]
    p = client.get(f"/api/projects/{project['id']}").json()
    assert p["status"] == "ready"
    assert next(c for c in client.get(f"/api/projects/{project['id']}/clips").json()
                if c["id"] == clip["id"])["suggestions"] is None


def test_using_and_undoing_suggested_edges(client, sample_video, fake_ai):
    from clipforge.models import Clip

    project, [clip, *_] = cut_project(client, sample_video)
    with client.app.state.ctx.session() as s:
        m = s.get(Moment, clip["moment_id"])
        original = (m.core_start, m.core_end)
        c = s.get(Clip, clip["id"])
        c.suggestions = {"hooks": [], "titles": [], "edges": {"usable": True, "core_start": 0.2, "core_end": 1.6,
                                                              "start": 0.1, "end": 1.8}}
        s.commit()
    base = f"/api/projects/{project['id']}/clips/{clip['id']}/suggestions/use"
    assert "Cut again" in client.post(base, json={"kind": "edges"}).json()["note"]
    with client.app.state.ctx.session() as s:
        assert (s.get(Moment, clip["moment_id"]).core_start, s.get(Moment, clip["moment_id"]).core_end) == (0.2, 1.6)
    assert "back as it was" in client.post(base, json={"kind": "edges_undo"}).json()["note"]
    with client.app.state.ctx.session() as s:
        m = s.get(Moment, clip["moment_id"])
        assert (m.core_start, m.core_end) == original and "core_before_hooks" not in (m.flags or {})
    asked = len(fake_ai.text_tasks) + len(fake_ai.meta_tasks) + len(getattr(fake_ai, "hook_tasks", []))
    assert client.post(f"/api/projects/{project['id']}/cut").status_code == 200
    wait_ready(client, project["id"])
    assert len(fake_ai.text_tasks) + len(fake_ai.meta_tasks) + len(getattr(fake_ai, "hook_tasks", [])) == asked


def test_names_not_heard_in_the_clip_are_refused():
    said = "we got 3 kills and then chat went wild, gg Ninja"
    assert hk.clickbait_problems("Ninja gets three kills", said) == []  # the first word, and heard
    assert hk.clickbait_problems("Then Ninja's chat went wild", said) == []
    assert "the name “Shroud” is not said in the clip" in hk.clickbait_problems("Then Shroud joins the chat", said)
    assert hk.clickbait_problems("Then Shroud joins the chat", said, known="Shroud plays Valorant") == []
    assert hk.clickbait_problems("Chat Goes Wild After Three Kills", said) == []  # Title Case: not read as names


def test_an_ai_title_naming_someone_unheard_is_not_used():
    from clipforge import metadata as md

    class Reasoner:
        name = "fake"

        def ask_json(self, task, schema, check=None):
            return {"clips": [{"id": 1, "title": "Then Shroud stole the win", "description": "d", "hashtags": [],
                               "pinned_comment": "q"}]}

    src = md.Source(title="t", original_title=None, creator=None, channel=None, platform="local", url=None,
                    rights_status="own")
    out = md.write(Reasoner(), [md.ClipText(1, "funny", None, "and then he stole the win", 20.0)], src, {})
    assert "Shroud" not in out[1].title and "not said in the clip" in out[1].notes[0]
    src.original_title = "Shroud plays ranked"
    assert md.write(Reasoner(), [md.ClipText(1, "funny", None, "and then he stole the win", 20.0)], src,
                    {})[1].title == "Then Shroud stole the win"
