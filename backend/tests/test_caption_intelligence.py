"""Caption intelligence (11.3): the new presets, the profanity mask (word count unchanged, flagged), key words
only from what was said, unsure words dimmed, and translated captions that are phrase-timed, labelled,
never mixed with the original and fall back to it. The AI is asked only on the owner's request."""

from __future__ import annotations

import re

from clipforge import captions as cap
from clipforge.captions import CaptionStyle, build_captions, highlighted_at

from .conftest import wait_for
from .test_hooks import cut_project, suggest
from .test_qc_export import client  # noqa: F401  (fixture)

WORDS = [{"s": 0.2, "e": 0.5, "w": "What", "p": 0.9}, {"s": 0.5, "e": 0.8, "w": "the", "p": 0.9},
         {"s": 0.8, "e": 1.2, "w": "fuck,", "p": 0.95}, {"s": 1.3, "e": 1.7, "w": "that", "p": 0.3},
         {"s": 1.7, "e": 2.2, "w": "landed!", "p": 0.9}, {"s": 2.6, "e": 3.0, "w": "Insane", "p": 0.9},
         {"s": 3.0, "e": 3.5, "w": "shot.", "p": 0.9}]


def dialogue(ass: str) -> list[str]:
    return [ln for ln in ass.splitlines() if ln.startswith("Dialogue: 0,")]


def test_the_new_presets():
    for name, label in (("podcast", "Podcast"), ("storytelling", "Storytelling")):
        style = CaptionStyle(preset=name).resolve()
        assert cap.PRESET_LABELS[name] == label and style.uppercase is False and style.animation == "none"
    assert CaptionStyle(preset="storytelling").resolve().emphasis_color == "#FF9F1C"


def test_the_mask_keeps_every_word_and_says_so():
    assert cap.mask("fucking!") == "f******!" and cap.mask("Shit.") == "S***." and cap.mask("shot") == "shot"
    plain = build_captions(WORDS, [[0, 4]], 4.0, CaptionStyle(preset="viral"))
    masked = build_captions(WORDS, [[0, 4]], 4.0, CaptionStyle(preset="viral", profanity_filter=True))
    assert masked.word_count == plain.word_count == len(WORDS)
    shown = " ".join(ln["text"] for ln in masked.lines).split()
    assert len(shown) == len(WORDS) and "F***," in shown  # the same words, one masked
    assert [w["w"] for ln in masked.lines for w in ln["words"]] == [w["w"] for w in WORDS]  # the record is as heard
    assert "FUCK" not in masked.ass and "F***," in masked.ass and "FUCK," in plain.ass
    assert any(c.name == "masked" and "F***" in c.detail.upper() for c in masked.checks)
    assert highlighted_at(masked.lines, 1.0) == highlighted_at(plain.lines, 1.0) == "fuck,"  # timing unchanged


def test_key_words_only_from_what_was_said():
    assert cap.clean_key_words(["Insane", "banana", "insane", "landed"], "What the fuck, that landed! Insane shot.") \
        == ["insane", "landed"]
    out = build_captions(WORDS, [[0, 4]], 4.0, CaptionStyle(preset="viral"), key_words=["insane", "nope"])
    assert out.key_words == ["insane"]
    key = cap._ass_colour(cap.KEY_COLOR)
    hit = [ln for ln in dialogue(out.ass) if f"{{\\c{key}}}INSANE" in ln]
    assert hit, "the key word is drawn in the key colour"
    assert all(f"{{\\c{key}}}" not in ln for ln in dialogue(out.ass) if "INSANE" not in ln)
    assert len(dialogue(out.ass)) == len(dialogue(build_captions(WORDS, [[0, 4]], 4.0, CaptionStyle()).ass))


def test_unsure_words_can_be_dimmed():
    out = build_captions(WORDS, [[0, 4]], 4.0, CaptionStyle(preset="viral", dim_unsure=True))
    assert any("{\\alpha&H70&}THAT{\\alpha&H00&}" in ln for ln in dialogue(out.ass))
    assert out.flagged and out.flagged[0]["word"] == "that"
    assert "\\alpha" not in build_captions(WORDS, [[0, 4]], 4.0, CaptionStyle(preset="viral")).ass


def test_a_translation_is_phrase_timed_labelled_and_never_mixed():
    base = build_captions(WORDS, [[0, 4]], 4.0, CaptionStyle(preset="viral"))
    tr = {"language": "French", "by": "fake-ai",
          "lines": [{"start": ln["start"], "end": ln["end"], "text": f"ligne {i}"} for i, ln in enumerate(base.lines)]}
    out = build_captions(WORDS, [[0, 4]], 4.0, CaptionStyle(preset="viral", translated=True), translation=tr)
    rows = dialogue(out.ass)
    assert len(rows) == len(base.lines) and all("LIGNE" in r for r in rows)
    assert not any(w in out.ass for w in ("LANDED", "INSANE"))  # never mixed with the original words
    for r, ln in zip(rows, base.lines):
        assert r.split(",")[1] == cap._ass_time(ln["start"]) and r.split(",")[2] == cap._ass_time(ln["end"])
    assert out.translated == {"language": "French", "by": "fake-ai"} and out.lines == base.lines  # record kept
    stale = {**tr, "lines": tr["lines"][:-1]}
    back = build_captions(WORDS, [[0, 4]], 4.0, CaptionStyle(preset="viral", translated=True), translation=stale)
    assert back.translated is None and "INSANE" in back.ass and any("translate again" in c.detail for c in back.checks)
    off = build_captions(WORDS, [[0, 4]], 4.0, CaptionStyle(preset="viral"), translation=tr)
    assert off.translated is None and "LIGNE" not in off.ass


def test_key_words_and_translation_through_the_app(client, sample_video, fake_ai):  # noqa: F811
    project, clips = cut_project(client, sample_video)
    cid, pid = clips[0]["id"], project["id"]
    job = suggest(client, pid, [cid])
    assert job["status"] == "done", job
    [clip] = [c for c in client.get(f"/api/projects/{pid}/clips").json() if c["id"] == cid]
    assert clip["suggestions"]["key_words"] == ["hello"]  # "banana" is not said in the clip
    r = client.put(f"/api/projects/{pid}/clips/{cid}/key-words", json={"words": ["Hello", "banana"]})
    assert r.status_code == 200 and r.json()["key_words"] == ["hello"] and r.json()["not_said"] == ["banana"]
    wait_for(lambda: client.get(f"/api/jobs/{r.json()['job']['id']}").json()["status"] in ("done", "failed"), timeout=90)
    [clip] = [c for c in client.get(f"/api/projects/{pid}/clips").json() if c["id"] == cid]
    assert clip["captions"]["key_words"] == ["hello"] and clip["captions"]["chosen_key_words"] == ["hello"]

    before = len(getattr(fake_ai, "translate_tasks", []))
    assert client.post(f"/api/projects/{pid}/translate", json={"language": "French", "consent": False}).status_code == 422
    assert len(getattr(fake_ai, "translate_tasks", [])) == before  # nothing sent without consent
    r = client.post(f"/api/projects/{pid}/translate", json={"language": "French", "consent": True, "clip_ids": [cid]})
    assert r.status_code == 200, r.text
    job = wait_for(lambda: (j := client.get(f"/api/jobs/{r.json()['id']}").json())["status"] in ("done", "failed") and j,
                   timeout=60)
    assert job["status"] == "done", job
    [clip] = [c for c in client.get(f"/api/projects/{pid}/clips").json() if c["id"] == cid]
    tr = clip["captions"]["translation"]
    assert tr["language"] == "French" and all(re.match(r"^\[fr\] ", ln["text"]) for ln in tr["lines"])
    assert [ln["start"] for ln in tr["lines"]] == [ln["start"] for ln in clip["captions"]["lines"]]
    assert tr["original"] == [ln["text"] for ln in clip["captions"]["lines"]]  # the original is kept

    fake_ai.translate_answer = lambda task: {"clips": [{"id": cid, "lines": []}]}  # an answer that does not fit
    r = client.post(f"/api/projects/{pid}/translate", json={"language": "German", "consent": True, "clip_ids": [cid]})
    wait_for(lambda: client.get(f"/api/jobs/{r.json()['id']}").json()["status"] in ("done", "failed"), timeout=60)
    [clip] = [c for c in client.get(f"/api/projects/{pid}/clips").json() if c["id"] == cid]
    assert clip["captions"]["translation"]["language"] == "French"  # the earlier translation stays
