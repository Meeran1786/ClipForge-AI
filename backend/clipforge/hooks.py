"""Suggest hooks (Phase 12, Stage 5): ideas for a Short's opening, title and story, from one AI request
the owner asks for. Nothing is applied by itself.

For each selected clip the AI is asked, in a single request for all of them, for three opening hooks,
three titles, two caption approaches, a one-line story summary, a suggested ending, "why keep watching",
and, optionally, better edges given as word numbers. Code then:

* removes links everywhere, and keeps credits out (they are written by `metadata.py` alone);
* passes titles through `metadata.clean_title` and a no-clickbait check: a title that claims what the
  clip does not show (bait phrases, a number nobody says, ALL CAPS, stacked "!!!") is not offered;
* turns suggested edges into times and lets the Smart Duration engine place the real cut (whole
  sentences, the project's length settings); an edge is never taken straight from the AI.

The owner edits any suggestion and chooses what to use: a title becomes the Short's title, a hook the
opening title's text, edges the moment's span for the next "Cut again". Cutting, captioning, framing and
rendering never call the AI.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable

from . import metadata as md
from .duration import Context, DurationSettings, plan_moment

SCHEMA = {
    "type": "object",
    "properties": {
        "suggestions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "hooks": {"type": "array", "items": {"type": "string"}},
                    "titles": {"type": "array", "items": {"type": "string"}},
                    "key_words": {"type": "array", "items": {"type": "string"}},
                    "captions": {"type": "array", "items": {
                        "type": "object", "properties": {"name": {"type": "string"}, "how": {"type": "string"}},
                        "required": ["name", "how"]}},
                    "summary": {"type": "string"},
                    "ending": {"type": "string"},
                    "why_watch": {"type": "string"},
                    "start_word": {"type": ["integer", "null"]},
                    "end_word": {"type": ["integer", "null"]},
                },
                "required": ["id", "hooks", "titles", "captions", "summary", "ending", "why_watch"],
            },
        }
    },
    "required": ["suggestions"],
}

WORD_WINDOW = 12.0  # seconds of speech offered either side of the clip, for better edges
MAX_WORDS = 400
HOOK_MAX = 90
TEXT_MAX = 300

BAIT = ["you won't believe", "you wont believe", "won't believe", "shocking", "gone wrong", "must see", "must-see",
        "insane", "unbelievable", "mind blowing", "mind-blowing", "jaw dropping", "jaw-dropping", "100%",
        "not clickbait", "watch till the end", "watch until the end", "wait for it", "secret they",
        "doctors hate", "breaking"]
_URL = re.compile(r"(https?://|www\.)\S+", re.I)
_NUMBER = re.compile(r"\d[\d,.]*")
_WORD = re.compile(r"[^\W\d_][\w'’-]*", re.UNICODE)
TITLES = 5


@dataclass
class HookClip:
    id: int
    category: str | None
    reason: str | None
    said: str
    duration: float
    words: list[tuple[int, float, float, str]]  # (number, start, end, word) around the clip
    clip_start: float
    clip_end: float
    known: str = ""  # other text a title may take names from: the source video's title, the creator


def no_links(text: Any, limit: int = TEXT_MAX) -> str:
    out = " ".join(_URL.sub("", str(text or "")).split())
    return out[:limit].strip()


def _unheard_names(title: str, heard: str) -> list[str]:
    """Capitalised words inside the title (names, places, games) that are not heard in the clip or found in
    `heard`. A title written in Title Case says nothing about names, so it is not checked this way."""
    words = _WORD.findall(title)
    inner = words[1:]
    if not inner or sum(w[0].isupper() for w in inner) / len(inner) > 0.5:
        return []
    known = {w.lower().strip("'’") for w in _WORD.findall(heard)}
    out = []
    for w in inner:
        base = w.lower().strip("'’")
        for end in ("'s", "’s"):
            base = base.removesuffix(end)
        if w[0].isupper() and len(w) > 2 and not w.isupper() and base not in known and w not in out:
            out.append(w)
    return out


def clickbait_problems(title: str, said: str, known: str = "") -> list[str]:
    """Why this title would claim more than the clip shows, or []. `known` is other text the title may draw
    names from (the source video's title, the creator)."""
    low = title.lower()
    problems = [f"bait phrase “{p}”" for p in BAIT if p in low]
    letters = [c for c in title if c.isalpha()]
    if len(letters) > 6 and sum(c.isupper() for c in letters) / len(letters) > 0.6:
        problems.append("mostly capital letters")
    if "!!" in title or "??" in title:
        problems.append("stacked punctuation")
    heard = {n.replace(",", "") for n in _NUMBER.findall(said)}
    for n in _NUMBER.findall(title):
        if n.replace(",", "") not in heard:
            problems.append(f"the number {n} is not said in the clip")
    for name in _unheard_names(title, f"{said} {known}"):
        problems.append(f"the name “{name}” is not said in the clip")
    return problems


def task(clips: list[HookClip], language: str | None) -> str:
    lang = language or "the language the clip is spoken in"
    blocks = []
    for c in clips:
        said = c.said if len(c.said) <= md.EXCERPT_CHARS else c.said[:md.EXCERPT_CHARS].rsplit(" ", 1)[0] + " …"
        words = " ".join(f"[{n}]{w}" for n, _s, _e, w in c.words)
        blocks.append(
            f"Clip {c.id}: {c.duration:.0f} seconds, category {c.category or 'unknown'}.\n"
            f"Why it was picked: {c.reason or 'not given'}\n"
            f"What is said in the clip (speech-to-text, may contain mistakes): \"{said or '(nobody speaks)'}\"\n"
            f"Numbered words around the clip (for edges): {words or '(none)'}"
        )
    return f"""You help a creator make a YouTube Short more watchable, without changing what happened.
Everything you write is a suggestion the creator edits. Write in {lang}.

For each clip below give:
- hooks: 3 different opening lines (at most {HOOK_MAX} characters) for an on-screen title in the first seconds:
  a question, a tease of the payoff, or the situation. Only what the clip really shows.
- titles: {TITLES} YouTube titles, at most {md.TITLE_AIM} characters, most interesting words first, without giving away
  the punchline. No clickbait: no claims, numbers or names the clip does not contain, no ALL CAPS, no "!!!".
- captions: 2 caption approaches, each with a short name and one sentence on how (for example word-by-word with
  the key word highlighted, or whole sentences).
- summary: the story of the clip in one sentence.
- ending: one sentence on where the clip should end so it lands (the result, the punchline or the reaction).
- why_watch: one sentence on what keeps a viewer watching to the end.
- key_words: up to 4 single words, exactly as said in the clip, worth emphasising in the captions.
- start_word, end_word: if better edges would help, the numbers of the first and last words to keep (from the
  numbered words); otherwise null.
Do not include links, credits, hashtags or part numbers; those are added separately. Do not say anything is
official, licensed or approved.

{chr(10).join(blocks)}

Return JSON with one entry per clip, using the clip numbers given."""


def edges_preview(c: HookClip, answer: dict[str, Any], context: Context | None, st: DurationSettings | None,
                  peak: float | None) -> dict[str, Any] | None:
    """The cut Smart Duration would make from the suggested word numbers, or None without a usable suggestion."""
    a, b = answer.get("start_word"), answer.get("end_word")
    by_n = {n: (s, e) for n, s, e, _w in c.words}
    if a is None or b is None or context is None or st is None:
        return None
    try:
        a, b = int(a), int(b)
    except (TypeError, ValueError):
        return {"usable": False, "why": "The suggested edges were not word numbers."}
    if a not in by_n or b not in by_n or a > b:
        return {"usable": False, "why": "The suggested edges are not words around this clip."}
    core_start, core_end = by_n[a][0], by_n[b][1]
    if core_end - core_start < 1.0:
        return {"usable": False, "why": "The suggested span is under a second."}
    p = peak if peak is not None and core_start <= peak <= core_end else (core_start + core_end) / 2
    plan = plan_moment(context, core_start, core_end, p, st)[0]
    return {"usable": bool(plan.valid), "core_start": round(core_start, 2), "core_end": round(core_end, 2),
            "start": round(plan.start, 2), "end": round(plan.end, 2), "duration": round(plan.duration, 1),
            "why": None if plan.valid else (plan.report.get("no_fit") or "Smart Duration could not cut it cleanly."),
            "before": {"start": c.clip_start, "end": c.clip_end}}


def clean(c: HookClip, answer: dict[str, Any], *, edges: dict[str, Any] | None, by: str) -> dict[str, Any]:
    hooks = [h for h in (no_links(x, HOOK_MAX) for x in (answer.get("hooks") or [])) if h][:3]
    titles, refused = [], []
    for raw in (answer.get("titles") or [])[:TITLES]:
        t = md.clean_title(no_links(raw, md.TITLE_MAX), 1, 1)
        why = clickbait_problems(t, c.said, c.known)
        (refused if why else titles).append({"text": t, "problems": why} if why else t)
    captions = []
    for cap in (answer.get("captions") or [])[:2]:
        if isinstance(cap, dict) and cap.get("name"):
            captions.append({"name": no_links(cap["name"], 60), "how": no_links(cap.get("how"), 200)})
    from .captions import clean_key_words

    return {
        "hooks": hooks, "titles": titles, "refused_titles": refused, "captions": captions,
        "key_words": clean_key_words([str(w) for w in (answer.get("key_words") or [])][:8], c.said),
        "summary": no_links(answer.get("summary")), "ending": no_links(answer.get("ending")),
        "why_watch": no_links(answer.get("why_watch")), "edges": edges, "by": by, "edited": False,
    }


def suggest(reasoner, clips: list[HookClip], language: str | None, *, context: Context | None = None,
            st: DurationSettings | None = None, peaks: dict[int, float] | None = None,
            check: Callable[[], None] | None = None) -> dict[int, dict[str, Any]]:
    """One AI request for every clip. Raises the AI's error: with no AI there is nothing to suggest."""
    if not clips:
        return {}
    reply = reasoner.ask_json(task(clips, language), SCHEMA, check=check)
    answers = {int(a["id"]): a for a in reply.get("suggestions", []) if isinstance(a, dict) and "id" in a}
    out = {}
    for c in clips:
        a = answers.get(c.id)
        if a is None:
            continue
        edges = edges_preview(c, a, context, st, (peaks or {}).get(c.id))
        out[c.id] = clean(c, a, edges=edges, by=getattr(reasoner, "name", "ai"))
    return out


def number_words(words, start: float, end: float) -> list[tuple[int, float, float, str]]:
    """The words from WORD_WINDOW before the clip to WORD_WINDOW after it, numbered from 0."""
    near = [w for w in words if start - WORD_WINDOW <= w.s <= end + WORD_WINDOW][:MAX_WORDS]
    return [(n, w.s, w.e, w.t) for n, w in enumerate(near)]
