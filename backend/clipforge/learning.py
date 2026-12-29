"""What the published Shorts have taught so far (Phase 12, Stages 6 and 7). Code only: no AI, no change by itself.

* **Decision records.** For every Short on the channel, the choices that made it, from what is already
  stored (category, score and its parts, opening, first three seconds said, length, layout, caption preset,
  music, opening title, Story mode, quality score), joined with YouTube's figures at 7 and 28 days after it
  went public. A figure YouTube did not give is missing, never zero.
* **Group reports.** For each choice, the Shorts are grouped and compared by their median views at that
  age, with the range and the counts. A group is compared only with at least `MIN_INSIGHT` (5) Shorts, and
  the wording is always "have had", with n, and "correlation, not cause".
* **Suggestions.** With at least `MIN_SUGGEST` (10) Shorts on each side, a change to a score weight or a
  project default is offered as a before and after. Nothing is applied until the owner presses Apply;
  each change, and each revert, is kept in a history with the evidence it was based on.
* **Strategy and experiments (Stage 7).** Make more or fewer of a category, creator or layout, from the
  same groups; and one experiment at a time, whose result is read from the Shorts published while it ran.
"""

from __future__ import annotations

import hashlib
import json
import statistics
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Clip, Moment, Project, Setting, VideoStat, iso, utcnow
from .moments import MODEL_KEYS, SCORE_MODELS, clean_for, clean_weights, parts_for  # noqa: F401  (clean_weights: used by callers)
from .performance import _parse, public_since

MIN_INSIGHT = 5  # Shorts per group before a group is compared (owner's decision 7)
MIN_SUGGEST = 10  # Shorts per side before a change is suggested (owner's decision 7)
MIN_CORRELATION = 10  # Shorts before a score part is compared with the results
WINDOWS = {"d7": (7, 3), "d28": (28, 7)}  # days after going public, and how many days late a reading may be
WINDOW_LABEL = {"d7": "7 days", "d28": "28 days"}
OUTCOME_METRICS = ["views", "engagedViews", "averageViewPercentage", "averageViewDuration", "likes",
                   "subscribersGained", "retention3s"]
METRIC_LABEL = {"views": "views", "averageViewPercentage": "average percentage viewed",
                "retention3s": "share still watching at 3 seconds"}
CAUTION = "Correlation, not cause: other things differ between these Shorts too."
HISTORY_KEY = "learning_history"
EXPLANATION_KEY = "learning_explanation"
EXPERIMENTS_KEY = "experiments"
WEIGHT_STEP = 1.25  # a suggested weight change: up by a quarter, or down by a fifth
MIN_RHO = 0.3  # how clearly a part must go with the results before a weight change is suggested
STRATEGY_RATIO = 1.25  # a group's median against the others' before "make more" (or 1/ratio for "fewer")
EXPERIMENT_DAYS = (7, 60)


# ---- decision records ---------------------------------------------------------------------------------

def _length_band(seconds: float | None) -> str | None:
    if seconds is None:
        return None
    return "under 20 s" if seconds < 20 else ("20–40 s" if seconds <= 40 else "over 40 s")


def _score_band(score: int | None) -> str | None:
    if score is None:
        return None
    return "under 60" if score < 60 else ("60–74" if score < 75 else "75 and over")


def first_words(clip: Clip, seconds: float = 3.0) -> str:
    """What is said in the Short's first seconds, from its captions (times are from the clip's start)."""
    words = [w for ln in (clip.captions or {}).get("lines") or [] for w in ln.get("words") or []]
    return " ".join(w["w"] for w in words if w.get("s", 99) < seconds)


def decision(clip: Clip, project: Project, moment: Moment | None, model: str) -> dict[str, Any]:
    options = project.options or {}
    style = options.get("caption_style") or {}
    final = clip.final or {}
    music = clip.music or {}
    overlay = clip.title_overlay or {}
    sug = clip.suggestions or {}
    duration = final.get("duration") or clip.duration
    parts = parts_for(model, moment.subscores or {}, moment.measured or {}, moment.flags or {}) if moment else {}
    return {
        "category": clip.category,
        "creator": project.creator or ("your own video" if project.rights_status == "own" else None),
        "score": clip.score, "score_band": _score_band(clip.score), "parts": parts,
        "hook": options.get("hook", "auto"),
        "opening_title": "on" if overlay.get("enabled") and overlay.get("text") else "off",
        "from_suggestion": "yes" if sug.get("chosen_title") or sug.get("chosen_hook") else "no",
        "first_words": first_words(clip),
        "duration": round(float(duration), 1) if duration else None, "length": _length_band(duration),
        "layout": final.get("layout") or (clip.framing or {}).get("layout"),
        "caption_preset": (style.get("preset") or "viral") if style.get("enabled", True) else "off",
        "music": "on" if music.get("used") else "off",
        "story": "on" if (clip.story or {}).get("lines") else "off",
        "quality": final.get("score"),
        "part": "part of a series" if (clip.parts or 1) > 1 else "single",
    }


def _reading(rows: list[VideoStat], since: datetime, window: str) -> dict[str, Any] | None:
    """The first figures fetched at least N days after the Short went public, if fetched soon enough."""
    days, late = WINDOWS[window]
    lo, hi = (since + timedelta(days=days)).date().isoformat(), (since + timedelta(days=days + late)).date().isoformat()
    for r in sorted(rows, key=lambda r: r.day):
        if lo <= r.day <= hi:
            metrics = {k: r.metrics.get(k) for k in OUTCOME_METRICS if (r.sources or {}).get(k) == "actual"}
            return {"day": r.day, "metrics": metrics}
    return None


def records(s: Session, now: datetime | None = None, model: str = "v1") -> list[dict[str, Any]]:
    """One record per Short on the channel that has gone public: its decisions and its figures by age."""
    now = now or utcnow()
    stats: dict[str, list[VideoStat]] = {}
    for row in s.scalars(select(VideoStat)):
        stats.setdefault(row.video_id, []).append(row)
    out = []
    for clip, project in s.execute(select(Clip, Project).join(Project, Project.id == Clip.project_id)
                                   .where(Clip.youtube.is_not(None))).all():
        y = clip.youtube or {}
        vid = y.get("video_id")
        since = public_since(y, now) if vid else None
        if since is None:
            continue
        moment = s.get(Moment, clip.moment_id) if clip.moment_id else None
        rows = stats.get(vid, [])
        out.append({
            "clip_id": clip.id, "project_id": project.id, "video_id": vid,
            "title": (clip.meta or {}).get("title") or y.get("title"), "public_since": since.isoformat(),
            "decisions": decision(clip, project, moment, model),
            "outcomes": {w: _reading(rows, since, w) for w in WINDOWS},
        })
    return out


# ---- group reports --------------------------------------------------------------------------------------

DIMENSIONS: dict[str, str] = {
    "category": "category", "creator": "creator", "layout": "layout", "caption_preset": "caption preset",
    "hook": "opening (hook) setting", "opening_title": "opening title", "music": "music",
    "length": "length", "score_band": "Moment Score", "story": "Story mode",
    "from_suggestion": "a suggested hook or title used", "part": "series parts",
}


def _value(rec: dict[str, Any], window: str, metric: str) -> float | None:
    reading = rec["outcomes"].get(window)
    v = (reading or {}).get("metrics", {}).get(metric) if reading else None
    return float(v) if isinstance(v, (int, float)) else None


def _stats(vals: list[float]) -> dict[str, Any]:
    return {"n": len(vals), "median": round(statistics.median(vals), 1) if vals else None,
            "min": min(vals) if vals else None, "max": max(vals) if vals else None}


def _fmt(v: float | None) -> str:
    if v is None:
        return "—"
    return f"{v:,.0f}" if abs(v) >= 100 else f"{v:,.1f}".rstrip("0").rstrip(".")


def sentence(dim: str, value: str, better: bool, mine: dict, rest: dict, window: str, metric: str) -> str:
    what = METRIC_LABEL.get(metric, metric)
    return (f"Shorts with {DIMENSIONS[dim]} “{value}” have had {'higher' if better else 'lower'} median {what} at "
            f"{WINDOW_LABEL[window]} than the others ({_fmt(mine['median'])} against {_fmt(rest['median'])}; "
            f"n = {mine['n']} against {rest['n']}). {CAUTION}")


def group_report(recs: list[dict[str, Any]], dim: str, window: str = "d7", metric: str = "views") -> dict[str, Any]:
    """Every value of one choice, with the Shorts that have a figure at that age. Comparisons only for
    groups of at least MIN_INSIGHT, against the rest (also at least MIN_INSIGHT)."""
    by: dict[str, list[float]] = {}
    for r in recs:
        v, x = r["decisions"].get(dim), _value(r, window, metric)
        if v is None or x is None:
            continue
        by.setdefault(str(v), []).append(x)
    groups, findings = [], []
    for value, vals in sorted(by.items(), key=lambda kv: -len(kv[1])):
        mine = _stats(vals)
        rest_vals = [x for k, xs in by.items() if k != value for x in xs]
        rest = _stats(rest_vals)
        enough = mine["n"] >= MIN_INSIGHT and rest["n"] >= MIN_INSIGHT
        if enough:
            needs = None
        elif rest["n"] == 0:
            needs = f"All {mine['n']} Shorts with figures have the same {DIMENSIONS[dim]}: nothing to compare yet."
        else:
            needs = (f"Needs {MIN_INSIGHT} Shorts here and {MIN_INSIGHT} others with figures at "
                     f"{WINDOW_LABEL[window]} (has {mine['n']} and {rest['n']}).")
        g = {"value": value, **mine, "rest": rest, "enough": enough, "needs": needs}
        if enough and mine["median"] != rest["median"]:
            better = mine["median"] > rest["median"]
            g["finding"] = sentence(dim, value, better, mine, rest, window, metric)
            g["ratio"] = round(mine["median"] / rest["median"], 2) if rest["median"] else None
            findings.append(g["finding"])
        groups.append(g)
    if len(by) == 2 and len(findings) == 2:  # two values: one sentence says it, the other is its mirror image
        low = min(groups, key=lambda g: g["median"])
        low["mirror"] = True
        findings = [g["finding"] for g in groups if not g.get("mirror")]
    return {"dimension": dim, "label": DIMENSIONS[dim], "window": window, "metric": metric,
            "with_figures": sum(len(v) for v in by.values()), "groups": groups, "findings": findings}


def _ranks(xs: list[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 3 or len(set(xs)) < 2 or len(set(ys)) < 2:
        return None
    rx, ry = _ranks(xs), _ranks(ys)
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return round(num / den, 2) if den else None


def correlations(recs: list[dict[str, Any]], window: str = "d7", metric: str = "views") -> list[dict[str, Any]]:
    """How each score part (and the score) has gone with the results: a rank correlation, only with at
    least MIN_CORRELATION Shorts that have both. A part a Short lacks is left out for that Short."""
    keys = ["score", *dict.fromkeys(k for r in recs for k in r["decisions"]["parts"])]
    out = []
    for key in keys:
        pairs = []
        for r in recs:
            y = _value(r, window, metric)
            x = r["decisions"]["score"] if key == "score" else r["decisions"]["parts"].get(key)
            if x is not None and y is not None:
                pairs.append((float(x), y))
        enough = len(pairs) >= MIN_CORRELATION
        rho = spearman([p[0] for p in pairs], [p[1] for p in pairs]) if enough else None
        if not enough:
            needs = f"Needs {MIN_CORRELATION} Shorts with figures at {WINDOW_LABEL[window]} (has {len(pairs)})."
        elif rho is None:
            needs = "Every Short has the same mark here, so there is nothing to compare."
        else:
            needs = None
        out.append({"part": key, "n": len(pairs), "rho": rho, "enough": enough, "needs": needs})
    return out


def reports(recs: list[dict[str, Any]], window: str = "d7", metric: str = "views") -> dict[str, Any]:
    with_figures = [r for r in recs if _value(r, window, metric) is not None]
    return {
        "window": window, "metric": metric, "published": len(recs), "with_figures": len(with_figures),
        "thresholds": {"insight": MIN_INSIGHT, "suggest": MIN_SUGGEST, "correlation": MIN_CORRELATION},
        "groups": [group_report(recs, d, window, metric) for d in DIMENSIONS],
        "correlations": correlations(recs, window, metric),
        "caution": CAUTION,
    }


# ---- suggestions (applied only by the owner) ------------------------------------------------------------

# which project default each choice maps to, and how a group's value becomes that default's value
DEFAULT_FOR = {
    "layout": ("layout", lambda v: v),
    "caption_preset": ("caption_style.preset", lambda v: None if v == "off" else v),
    "hook": ("hook", lambda v: v),
}


def _sid(*parts: Any) -> str:
    return hashlib.sha1(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:12]


def _get_default(defaults: dict[str, Any], path: str) -> Any:
    cur: Any = defaults
    for p in path.split("."):
        cur = (cur or {}).get(p)
    return cur


def _in_force(past: list[dict[str, Any]]) -> dict[tuple, int]:
    """(kind, key) → the sample size behind the latest applied change still in force."""
    reverted = {e.get("reverts") for e in past if e.get("action") == "reverted"}
    out: dict[tuple, int] = {}
    for e in past:
        if e.get("action") == "applied" and e.get("n") not in reverted:
            out[(e.get("kind"), e.get("key"))] = int((e.get("evidence") or {}).get("n") or 0)
    return out


def suggestions(recs: list[dict[str, Any]], weights: dict[str, float], model: str, defaults: dict[str, Any],
                window: str = "d7", metric: str = "views", past: list[dict[str, Any]] | None = None
                ) -> list[dict[str, Any]]:
    """Changes worth considering, each as before → after with its evidence. None is applied here. A part
    changed before is suggested again only when more Shorts have figures than that change rested on, so the
    same evidence is never applied twice."""
    applied = _in_force(past or [])
    out = []
    keys = MODEL_KEYS.get(model, MODEL_KEYS["v1"])

    def clean(w):
        return clean_for(model, w)
    for c in correlations(recs, window, metric):
        if c["part"] not in keys or c["rho"] is None or c["n"] < MIN_SUGGEST or abs(c["rho"]) < MIN_RHO:
            continue
        if c["n"] <= applied.get(("weight", c["part"]), -1):
            continue
        factor = WEIGHT_STEP if c["rho"] > 0 else 1 / WEIGHT_STEP
        after = clean({**weights, c["part"]: weights.get(c["part"], 0) * factor})
        evidence = (f"Across {c['n']} Shorts, a higher “{c['part']}” mark has gone with "
                    f"{'more' if c['rho'] > 0 else 'fewer'} {METRIC_LABEL.get(metric, metric)} at "
                    f"{WINDOW_LABEL[window]} (rank correlation {c['rho']:+.2f}). {CAUTION}")
        out.append({"id": _sid("weight", model, c["part"], after), "kind": "weight", "model": model,
                    "key": c["part"], "before": weights, "after": after,
                    "change": f"{c['part']} weight (model {model[1:]}): {weights.get(c['part'], 0):.1%} → "
                              f"{after[c['part']]:.1%}",
                    "evidence": {"text": evidence, "n": c["n"], "rho": c["rho"], "window": window,
                                 "metric": metric}})
    for dim, (path, convert) in DEFAULT_FOR.items():
        rep = group_report(recs, dim, window, metric)
        best = max((g for g in rep["groups"] if g.get("finding")), key=lambda g: g["median"], default=None)
        if (best is None or best["n"] < MIN_SUGGEST or best["rest"]["n"] < MIN_SUGGEST
                or not best["median"] or best["median"] <= best["rest"]["median"]):
            continue
        value = convert(best["value"])
        before = _get_default(defaults, path)
        if value is None or value == before:
            continue
        out.append({"id": _sid("default", path, value), "kind": "default", "key": path, "before": before,
                    "after": value, "change": f"Default {DIMENSIONS[dim]}: {before} → {value}",
                    "evidence": {"text": best["finding"], "n": best["n"], "rest_n": best["rest"]["n"],
                                 "median": best["median"], "rest_median": best["rest"]["median"], "window": window,
                                 "metric": metric}})
    return out


def history(s: Session) -> list[dict[str, Any]]:
    row = s.get(Setting, HISTORY_KEY)
    return list(row.value) if row and isinstance(row.value, list) else []


def add_history(s: Session, entry: dict[str, Any]) -> dict[str, Any]:
    items = history(s)
    entry = {"n": len(items) + 1, "at": iso(utcnow()), **entry}
    row = s.get(Setting, HISTORY_KEY)
    if row is None:
        s.add(Setting(key=HISTORY_KEY, value=[entry]))
    else:
        row.value = [*items, entry]
    return entry


def set_default(defaults: dict[str, Any], path: str, value: Any) -> dict[str, Any]:
    out = json.loads(json.dumps(defaults))
    cur = out
    *head, last = path.split(".")
    for p in head:
        cur = cur.setdefault(p, {})
    cur[last] = value
    return out


# ---- Explain Performance: exactly what is sent, and only with consent -------------------------------

EXPLAIN_SCHEMA = {
    "type": "object",
    "properties": {
        "patterns": {"type": "array", "items": {"type": "object", "properties": {
            "text": {"type": "string"}, "based_on": {"type": "string"}}, "required": ["text", "based_on"]}},
        "caveats": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["patterns", "caveats"],
}
SENT_FIELDS = ["category", "layout", "caption_preset", "hook", "opening_title", "music", "length", "score",
               "story", "part"]


def explain_payload(recs: list[dict[str, Any]], rep: dict[str, Any]) -> dict[str, Any]:
    """What would be sent: the group findings and, per Short, its choices and figures at the chosen age.
    No titles, video ids, project names, creators' names, links or account details."""
    window, metric = rep["window"], rep["metric"]
    shorts = []
    for r in recs:
        reading = r["outcomes"].get(window)
        if not reading or not reading["metrics"]:
            continue
        shorts.append({**{k: r["decisions"].get(k) for k in SENT_FIELDS}, "figures": reading["metrics"]})
    findings = [f for g in rep["groups"] for f in g["findings"]]
    corr = [{"part": c["part"], "n": c["n"], "rho": c["rho"]} for c in rep["correlations"] if c["rho"] is not None]
    return {"window": WINDOW_LABEL[window], "metric": metric, "shorts": shorts, "findings": findings,
            "correlations": corr}


def explain_task(payload: dict[str, Any]) -> str:
    return f"""You help a YouTube Shorts creator read their own channel's figures. Below are the choices behind
each of their Shorts and the figures YouTube reported {payload['window']} after it went public, plus the
comparisons their app has already worked out.

Describe at most five patterns the figures show, each with the numbers and sample sizes it rests on (in
"based_on"). Rules: use only the numbers given; say "has gone with" or "have had", never that one thing
caused another; do not predict views, earnings or virality; where a group is small, say so in "caveats".

{json.dumps(payload, ensure_ascii=False, indent=1)}

Return JSON."""


def explain_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def clean_explanation(answer: dict[str, Any]) -> dict[str, Any]:
    from .hooks import no_links

    patterns = [{"text": no_links(p.get("text"), 400), "based_on": no_links(p.get("based_on"), 300)}
                for p in (answer.get("patterns") or [])[:5] if isinstance(p, dict) and p.get("text")]
    caveats = [no_links(c, 300) for c in (answer.get("caveats") or [])[:5] if c]
    return {"patterns": patterns, "caveats": [*caveats, CAUTION]}


# ---- strategy and experiments (Stage 7) --------------------------------------------------------------

STRATEGY_DIMENSIONS = ["category", "creator", "layout"]


def strategy(recs: list[dict[str, Any]], window: str = "d7", metric: str = "views") -> list[dict[str, Any]]:
    """Make more, or fewer, of a category, creator or layout: only from groups of at least MIN_INSIGHT,
    and only where the median differs from the others' by STRATEGY_RATIO or more."""
    out = []
    for dim in STRATEGY_DIMENSIONS:
        for g in group_report(recs, dim, window, metric)["groups"]:
            ratio = g.get("ratio")
            if not g.get("finding") or ratio is None or g.get("mirror"):
                continue
            if ratio >= STRATEGY_RATIO:
                action = "Make more"
            elif ratio <= 1 / STRATEGY_RATIO:
                action = "Make fewer"
            else:
                continue
            out.append({"action": action, "dimension": dim, "label": DIMENSIONS[dim], "value": g["value"],
                        "n": g["n"], "rest_n": g["rest"]["n"], "ratio": ratio, "evidence": g["finding"],
                        "text": f"{action} Shorts with {DIMENSIONS[dim]} “{g['value']}”."})
    out.sort(key=lambda r: -abs(r["ratio"] - 1))
    return out


def experiments(s: Session) -> list[dict[str, Any]]:
    row = s.get(Setting, EXPERIMENTS_KEY)
    return list(row.value) if row and isinstance(row.value, list) else []


def save_experiments(s: Session, items: list[dict[str, Any]]) -> None:
    row = s.get(Setting, EXPERIMENTS_KEY)
    if row is None:
        s.add(Setting(key=EXPERIMENTS_KEY, value=items))
    else:
        row.value = items


def experiment_result(e: dict[str, Any], recs: list[dict[str, Any]], window: str = "d7",
                      metric: str = "views") -> dict[str, Any]:
    """The Shorts that went public while the experiment ran, split by the experiment's choice."""
    start, end = _parse(e["started_at"]), _parse(e.get("ended_at") or e["ends_at"])
    inside = [r for r in recs if start and end and start <= _parse(r["public_since"]) <= end]
    arms = {}
    for arm in ("a", "b"):
        vals = [x for r in inside if str(r["decisions"].get(e["dimension"])) == e[arm]
                for x in [_value(r, window, metric)] if x is not None]
        made = sum(1 for r in inside if str(r["decisions"].get(e["dimension"])) == e[arm])
        arms[arm] = {"value": e[arm], "made": made, **_stats(vals)}
    a, b = arms["a"], arms["b"]
    if a["n"] < MIN_INSIGHT or b["n"] < MIN_INSIGHT:
        conclusion = (f"Too few to tell yet: needs {MIN_INSIGHT} Shorts with figures at {WINDOW_LABEL[window]} on "
                      f"each side (has {a['n']} and {b['n']}).")
    elif a["median"] == b["median"]:
        conclusion = f"No difference in median {metric} (n = {a['n']} and {b['n']})."
    else:
        hi, lo = (a, b) if a["median"] > b["median"] else (b, a)
        conclusion = (f"“{hi['value']}” has had higher median {METRIC_LABEL.get(metric, metric)} at "
                      f"{WINDOW_LABEL[window]} than “{lo['value']}” ({_fmt(hi['median'])} against "
                      f"{_fmt(lo['median'])}; n = {hi['n']} against {lo['n']}). {CAUTION}")
    return {"arms": arms, "shorts": len(inside), "conclusion": conclusion, "window": window, "metric": metric}


def active_experiment(items: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next((e for e in items if e.get("status") == "running"), None)


def overview(s: Session, *, model: str, weights: dict[str, float], defaults: dict[str, Any],
             window: str = "d7", metric: str = "views", now: datetime | None = None) -> dict[str, Any]:
    recs = records(s, now, model)
    rep = reports(recs, window, metric)
    items = experiments(s)
    for e in items:
        e["result"] = e.get("result") if e.get("status") == "ended" else experiment_result(e, recs, window, metric)
    expl = s.get(Setting, EXPLANATION_KEY)
    return {
        **rep,
        "records": recs,
        "suggestions": suggestions(recs, weights, model, defaults, window, metric, history(s)),
        "history": list(reversed(history(s))),
        "strategy": strategy(recs, window, metric),
        "experiments": list(reversed(items)),
        "active_experiment": (active_experiment(items) or {}).get("id"),
        "explanation": expl.value if expl else None,
        "model": model,
        "dimensions": DIMENSIONS,
    }


def window_ok(window: str) -> bool:
    return window in WINDOWS


def model_ok(model: str) -> bool:
    return model in SCORE_MODELS

