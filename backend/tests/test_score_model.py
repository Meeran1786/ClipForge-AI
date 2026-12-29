"""Score model v2 (Phase 12, Stage 5), exactly as approved in docs/PHASE12_PLAN.md section 7, with the owner's
safeguards: the saved weights are never overwritten, missing parts are left out (never zero), activity is
only a supporting part and is left out when the motion data is unreliable, and v1 stays the default and can
always be gone back to."""

from __future__ import annotations

import pytest

from clipforge import moments as m
from clipforge.moment_quality import activity_score
from clipforge.models import Moment, Project, Setting
from clipforge.pipelines import WEIGHTS_KEY, WEIGHTS_V2_KEY, load_weights, load_weights_v2, score_model

from .test_analytics import client  # noqa: F401  (fixture)

OWNER = {"entertainment": 0.1628, "emotion": 0.1008, "surprise": 0.1008, "retention": 0.2171, "context": 0.0775,
         "replay": 0.0775, "standalone": 0.0698, "hook": 0.1163, "audio_quality": 0.0388, "visual_quality": 0.0388}
AI = {"entertainment": 8, "emotion": 7, "surprise": 7, "retention": 8, "context": 7, "replay": 6, "standalone": 8,
      "hook": 9}
MEASURED = {"audio_quality": 7, "visual_quality": 9}


def exact(model, subscores, weights, measured, flags=None):
    parts = m.parts_for(model, subscores, measured, flags)
    return round(sum(weights[k] * v for k, v in parts.items()) / sum(weights[k] for k in parts) * 10, 2)


def test_the_section_7_example_with_the_owners_weights():
    v2w = m.v2_weights_from(OWNER)
    assert v2w["payoff"] == 0.08 and v2w["dialogue"] == 0.04 and v2w["activity"] == 0.03
    assert v2w["retention"] == 0.1845 and v2w["entertainment"] == 0.1384  # the plan's table
    assert exact("v1", AI, OWNER, MEASURED) == 76.82 and m.moment_score("v1", AI, OWNER, MEASURED) == 77
    # a moment scored before the change (no new parts): the 0.85 cancels out
    assert exact("v2", AI, v2w, MEASURED) == 76.82
    full = {**AI, "payoff": 8, "dialogue": 6}
    with_activity = {**MEASURED, "activity": 7}
    assert exact("v2", full, v2w, with_activity) == 76.20 and m.moment_score("v2", full, v2w, with_activity) == 76
    no_speech = exact("v2", full, v2w, with_activity, {"no_dialogue": True})
    assert no_speech == 76.87 and m.moment_score("v2", full, v2w, with_activity, {"no_dialogue": True}) == 77
    weak = {**full, "payoff": 3}
    assert exact("v2", weak, v2w, with_activity) == 72.20


def test_missing_dialogue_is_left_out_not_counted_as_zero():
    v2w = m.v2_weights_from(OWNER)
    full = {**AI, "payoff": 8, "dialogue": 6}
    parts = m.score_parts_v2(full, MEASURED, {"no_dialogue": True})
    assert "dialogue" not in parts
    left_out = m.moment_score("v2", full, v2w, MEASURED, {"no_dialogue": True})
    as_zero = m.moment_score("v2", {**full, "dialogue": 0}, v2w, MEASURED)
    assert left_out > as_zero
    # a moment the AI gave no payoff or dialogue for (scored before v2) simply lacks them
    assert set(m.score_parts_v2(AI, MEASURED)) == set(m.SCORE_KEYS)


@pytest.mark.parametrize(("ratio", "expected"), [(1, 5), (2, 8), (4, 10), (0.5, 3), (0.25, 0), (8, 10)])
def test_activity_formula(ratio, expected):
    curve = [0.1] * 200  # median 0.1
    window = [0.1 * ratio] * 10
    motion = curve[:50] + window + curve[60:]
    assert activity_score(motion, 0.5, 25.0, 30.0) == expected


def test_unreliable_motion_data_leaves_activity_out():
    assert activity_score([], 0.5, 0, 5) is None  # no curve
    assert activity_score([0.1] * 10, 0.5, 0, 5) is None  # too short a curve for a median
    assert activity_score([0.1] * 100, 0.5, 10, 11) is None  # under 2 s inside the moment
    assert activity_score([0.0] * 100, 0.5, 10, 20) is None  # a video that never moves: no baseline
    assert activity_score([0.1] * 100, 0.0, 10, 20) is None  # no hop
    parts = m.score_parts_v2({**AI, "payoff": 8, "dialogue": 6}, MEASURED)
    assert "activity" not in parts


def test_activity_is_only_a_supporting_part():
    v2w = m.v2_weights_from(OWNER)
    full = {**AI, "payoff": 8, "dialogue": 6}
    low = m.moment_score("v2", full, v2w, {**MEASURED, "activity": 0})
    high = m.moment_score("v2", full, v2w, {**MEASURED, "activity": 10})
    assert high - low <= 3  # at most about 3 points between no movement and the most
    assert v2w["activity"] == min(v2w.values())


def test_the_owners_weights_are_never_overwritten_and_v2_is_made_once(client):
    with client.app.state.ctx.session() as s:
        s.add(Setting(key=WEIGHTS_KEY, value=dict(OWNER)))
        s.commit()
        v2 = load_weights_v2(s)
        s.commit()
        assert s.get(Setting, WEIGHTS_KEY).value == OWNER  # exactly as saved
        assert v2 == m.v2_weights_from(OWNER)
        record = s.get(Setting, WEIGHTS_V2_KEY).value
        assert record["made_from"] == OWNER and "0.85" in record["rule"]
        # made once: a later change to the v1 weights does not remake (overwrite) the v2 set
        s.get(Setting, WEIGHTS_KEY).value = {**OWNER, "hook": 0.5}
        s.commit()
        assert load_weights_v2(s) == v2


def test_v1_is_the_default_and_switching_is_reversible_without_the_ai(client, fake_ai):
    with client.app.state.ctx.session() as s:
        assert score_model(s) == "v1"
        p = Project(title="t", source_kind="local", rights_status="own", analysis={"moments": {"found": 1}})
        s.add(p)
        s.flush()
        s.add(Moment(project_id=p.id, start=0, end=20, peak=5, category="funny", reason="r",
                     subscores={**AI, "payoff": 3, "dialogue": 6}, measured={**MEASURED, "activity": 7},
                     score=m.moment_score("v1", AI, load_weights(s), MEASURED)))
        s.commit()
        before = s.query(Moment).one().score
    view = client.get("/api/settings/weights").json()
    assert view["model"] == "v1" and set(view["v2"]["weights"]) == set(m.V2_KEYS)
    asked = len(fake_ai.text_tasks) + len(fake_ai.visual_tasks)
    r = client.put("/api/settings/score-model", json={"model": "v2"})
    assert r.status_code == 200 and r.json()["model"] == "v2"
    with client.app.state.ctx.session() as s:
        after = s.query(Moment).one().score
    assert after != before  # the weak payoff now counts
    moments = client.get(f"/api/projects/{p.id}/moments").json()
    assert {"payoff", "dialogue", "activity"} <= set(moments[0]["parts"]) and moments[0]["score_model"] == "v2"
    client.put("/api/settings/score-model", json={"model": "v1"})
    with client.app.state.ctx.session() as s:
        assert s.query(Moment).one().score == before  # back exactly
    assert len(fake_ai.text_tasks) + len(fake_ai.visual_tasks) == asked
    assert client.put("/api/settings/score-model", json={"model": "v9"}).status_code == 422


def test_editing_v2_weights_leaves_v1_alone(client):
    with client.app.state.ctx.session() as s:
        s.add(Setting(key=WEIGHTS_KEY, value=dict(OWNER)))
        s.commit()
    body = {**m.DEFAULT_WEIGHTS_V2, "payoff": 0.2}
    r = client.put("/api/settings/weights?model=v2", json=body).json()
    assert r["v2"]["weights"]["payoff"] > 0.15 and r["weights"] == m.clean_weights(OWNER)
    with client.app.state.ctx.session() as s:
        assert s.get(Setting, WEIGHTS_KEY).value == OWNER
