"""Two owner-approved additions (2026-12-09).

Score model v3: model v2 plus "pace", measured from the stored cuts, fades and sudden camera moves. It is made
once from the owner's v2 weights (each × 0.97, plus pace 0.03); v1 and v2 are never changed, v1 stays the
default, a missing pace is left out (never zero), and switching measures pace from stored signals without the
AI and is reversible exactly.

Emoji beside the captions: off by default, chosen by code from a fixed word list, at most one per line and
GAP seconds apart, drawn as a picture above the line; the caption words and the subtitle file are unchanged.
"""

from __future__ import annotations

import json

import numpy as np
import pytest

from clipforge import caption_emoji as ce
from clipforge import moments as m
from clipforge.captions import CaptionStyle, build_captions
from clipforge.moment_quality import pace_score
from clipforge.models import Moment, Project, Setting
from clipforge.pipelines import WEIGHTS_KEY, WEIGHTS_V2_KEY, WEIGHTS_V3_KEY, load_weights_v2, load_weights_v3

from .test_analytics import client  # noqa: F401  (fixture)
from .test_score_model import AI, MEASURED, OWNER

# ---- pace and model v3 ------------------------------------------------------------------------------


def signals(cuts, fades=(), moves=(), seconds=600.0, measured=True):
    out = {"fps": 10.0, "frames": int(seconds * 10), "cuts": list(cuts), "hop": 0.5, "motion": []}
    if measured:
        out["fades"] = [{"kind": "fade_in", "start": t, "end": t + 1} for t in fades]
        out["camera_moves"] = [{"start": t, "end": t + 0.3} for t in moves]
    return out


def test_pace_compares_the_moment_with_the_rest_of_the_video():
    # 60 changes in 600 s, one every 10 s: cuts, fades and camera moves all count
    sig = signals([i * 30.0 + 5 for i in range(20)], fades=[i * 30.0 + 15 for i in range(20)],
                  moves=[i * 30.0 + 25 for i in range(20)])
    assert pace_score(sig, 0, 30) == 5 and pace_score(sig, 300, 330) == 5  # the video's own rate
    busy = signals([100 + i for i in range(20)] + [i * 30.0 for i in range(20)], fades=[], moves=[])
    assert pace_score(busy, 100, 120) == 10  # a change every second against one every ~15 s
    assert pace_score(busy, 400, 420) <= 3  # nothing changes in it
    # left out, never guessed: a video analysed before fades and camera moves, or with too few changes
    assert pace_score(signals([10, 20, 30], measured=False), 0, 30) is None
    assert pace_score(signals([10, 20]), 0, 30) is None


def test_v3_is_made_from_the_owners_v2_weights_and_changes_nothing_else(client):
    with client.app.state.ctx.session() as s:
        s.add(Setting(key=WEIGHTS_KEY, value=dict(OWNER)))
        s.commit()
        mine = {**m.v2_weights_from(OWNER), "payoff": 0.2}  # the owner's own v2 edit
        s.add(Setting(key=WEIGHTS_V2_KEY, value={"weights": mine, "made_from": OWNER, "rule": "x"}))
        s.commit()
        v3 = load_weights_v3(s)
        s.commit()
        assert s.get(Setting, WEIGHTS_KEY).value == OWNER  # v1 exactly as saved
        assert s.get(Setting, WEIGHTS_V2_KEY).value["weights"] == mine  # v2 exactly as saved
        assert v3 == m.v3_weights_from(mine) and v3["pace"] == pytest.approx(0.03, abs=0.001)
        v2 = load_weights_v2(s)
        for k in m.V2_KEYS:  # the v2 parts keep their ratios
            assert v3[k] / v3["entertainment"] == pytest.approx(v2[k] / v2["entertainment"], rel=0.01)
        record = s.get(Setting, WEIGHTS_V3_KEY).value
        assert "0.97" in record["rule"] and record["made_from"] == v2
        s.get(Setting, WEIGHTS_V2_KEY).value = {"weights": {**mine, "hook": 0.4}}
        s.commit()
        assert load_weights_v3(s) == v3  # made once: never remade over the owner's set


def test_missing_pace_is_left_out_and_v3_is_reversible_without_the_ai(client, fake_ai, settings):
    ctx = client.app.state.ctx
    with ctx.session() as s:
        p = Project(title="t", source_kind="local", rights_status="own", analysis={"moments": {"found": 2}})
        s.add(p)
        s.flush()
        sub = {**AI, "payoff": 6, "dialogue": 6}
        for start in (100.0, 400.0):
            s.add(Moment(project_id=p.id, start=start, end=start + 20, peak=start + 5, category="funny", reason="r",
                         subscores=sub, measured={**MEASURED, "activity": 5}, score=0))
        s.commit()
        pid = p.id
    sig = signals([100 + i for i in range(20)] + [i * 30.0 for i in range(20)])
    folder = ctx.settings.project_dir(pid)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "video_signals.json").write_text(json.dumps(sig), encoding="utf-8")

    assert m.parts_for("v3", sub, MEASURED).get("pace") is None  # not measured: left out, not zero
    assert client.put("/api/settings/score-model", json={"model": "v2"}).status_code == 200
    with ctx.session() as s:
        v2_scores = [x.score for x in s.query(Moment).order_by(Moment.start)]
    asked = len(fake_ai.text_tasks) + len(fake_ai.visual_tasks)
    r = client.put("/api/settings/score-model", json={"model": "v3"})
    assert r.status_code == 200 and r.json()["model"] == "v3" and set(r.json()["v3"]["weights"]) == set(m.V3_KEYS)
    with ctx.session() as s:
        rows = s.query(Moment).order_by(Moment.start).all()
        assert [x.measured["pace"] for x in rows] == [10, pace_score(sig, 400, 420)]  # measured from stored signals
        v3_scores = [x.score for x in rows]
    assert v3_scores[0] >= v2_scores[0] and v3_scores[1] <= v2_scores[1]
    moments = client.get(f"/api/projects/{pid}/moments").json()
    assert "pace" in moments[0]["parts"] and moments[0]["score_model"] == "v3"
    client.put("/api/settings/score-model", json={"model": "v2"})
    with ctx.session() as s:
        assert [x.score for x in s.query(Moment).order_by(Moment.start)] == v2_scores  # back exactly
    assert len(fake_ai.text_tasks) + len(fake_ai.visual_tasks) == asked  # the AI was never asked
    body = {**m.DEFAULT_WEIGHTS_V3, "pace": 0.2}
    saved = client.put("/api/settings/weights?model=v3", json=body).json()
    assert saved["v3"]["weights"]["pace"] > 0.15 and saved["model"] == "v2"


# ---- emoji beside the captions ------------------------------------------------------------------------------

WORDS = [{"s": 0.2, "e": 0.6, "w": "That's", "p": 0.9}, {"s": 0.6, "e": 1.0, "w": "so", "p": 0.9},
         {"s": 1.0, "e": 1.5, "w": "funny!", "p": 0.9}, {"s": 1.6, "e": 2.0, "w": "Money", "p": 0.9},
         {"s": 2.0, "e": 2.4, "w": "money", "p": 0.9}, {"s": 3.5, "e": 4.0, "w": "cars", "p": 0.9},
         {"s": 4.0, "e": 4.4, "w": "everywhere.", "p": 0.9}]


def test_emoji_are_chosen_by_code_and_spaced_out():
    assert ce.code_for("Laughing!") == "1f602" and ce.code_for("cars") == "1f697" and ce.code_for("the") is None
    lines = build_captions(WORDS, [[0, 5]], 5.0, CaptionStyle(preset="viral", words_per_line=3)).lines
    picks = ce.pick(lines, 5.0)
    assert [(p["code"], p["word"]) for p in picks] == [("1f602", "funny!"), ("1f697", "cars")]  # money: too soon
    assert all(b["start"] - a["start"] >= ce.GAP for a, b in zip(picks, picks[1:]))
    assert all(p["end"] - p["start"] >= ce.MIN_SHOW - 1e-6 for p in picks)


def test_emoji_never_change_the_words():
    plain = build_captions(WORDS, [[0, 5]], 5.0, CaptionStyle(preset="viral"))
    with_emoji = build_captions(WORDS, [[0, 5]], 5.0, CaptionStyle(preset="viral", emoji=True))
    assert with_emoji.ass == plain.ass and with_emoji.lines == plain.lines and with_emoji.word_count == len(WORDS)
    assert CaptionStyle().emoji is False  # off unless the owner turns it on


def test_the_emoji_is_drawn_above_the_line_only_while_it_shows(tmp_path):
    import cv2

    red = np.zeros((128, 128, 4), np.uint8)
    cv2.circle(red, (64, 64), 60, (0, 0, 255, 255), -1)
    cv2.imwrite(str(tmp_path / "emoji_u1f602.png"), red)
    picks = [{"start": 1.0, "end": 2.0, "code": "1f602", "word": "funny"},
             {"start": 3.0, "end": 4.0, "code": "1f697", "word": "cars"}]  # its picture is missing
    images, missing = ce.load(tmp_path, picks)
    assert set(images) == {"1f602"} and missing == ["1f697"]
    y = ce.anchor_y(60, 88, 7)
    assert y < 1920 * 0.6 - 88 * 0.7  # above the caption line
    draw = ce.with_emoji(lambda f, t: f.copy(), picks, images, y, 540)
    blank = np.zeros((960, 540, 3), np.uint8)
    k = 540 / 1080
    at = (int(y * k), 270)
    assert draw(blank, 0.5)[at].tolist() == [0, 0, 0]  # not yet
    assert draw(blank, 1.5)[at][2] > 200  # red, centred above the line
    assert draw(blank, 2.5)[at].tolist() == [0, 0, 0]  # gone
    assert draw(blank, 3.5).max() == 0  # a missing picture is skipped, never replaced
    assert ce.with_emoji(lambda f, t: f, [], {}, y, 540)(blank, 1.5) is blank


def test_the_downloaded_pictures_cover_the_list(settings):
    folder = settings.emoji_dir
    if not folder.is_dir():
        pytest.skip("tools\\emoji is not installed on this machine")
    have = {p.name for p in folder.glob("emoji_u*.png")}
    assert {ce.image_path(folder, c).name for c in ce.EMOJI} <= have
