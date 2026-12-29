"""Scene understanding (11.2), from local signals only: no AI is asked.

- People: faces in each sampled frame (the framing scan, YuNet), followed from sample to sample as tracks, and
  how many people are on screen over time.
- Speaker guess: during each stretch of speech, the face whose mouth moved most (mouth movement is measured in
  the framing scan, compared with the upper face so a moving head does not count).
- Transitions: hard cuts, fades to and from black, and sudden camera moves (`analysis/video_signals.py`).

Everything here is "seen in sampled frames": a face that turns away, or something that happens between two
samples, is missed. Every event carries its source and a confidence. Nothing here claims to understand what the
video is about.
"""

from __future__ import annotations

import math
from typing import Any

from .framing import Box, Sample

MATCH = 0.9  # a face is the same person if it is within this many face widths of where the track was heading
SIZE_RATIO = 1.8  # ... and no more than this many times bigger or smaller
GAP = 2  # samples a track may miss (a blink of the detector) before it ends
MIN_SAMPLES = 2  # a track seen once is not reported
# speaker guess
SPEECH_JOIN = 0.6  # words closer than this (seconds) are one stretch of speech
SPEECH_PAD = 0.15  # a sample this close to a word counts as during speech
MIN_SEEN = 0.5  # a face must be seen in at least this share of a stretch's samples to be a candidate
MIN_ACTIVITY = 0.004  # mean mouth movement (share of full brightness) below which no mouth is moving
WINDOW = 1.6  # speech is judged in pieces no longer than this, so a quick change of speaker is not lost
UNCLEAR = 0.3  # below this confidence the stretch is reported as unclear, not given to anyone


def _predict(track: dict, ahead: int) -> Box:
    """Where the track's face should be `ahead` samples after its last one: moving as it last moved."""
    last = track["boxes"][-1]
    if len(track["boxes"]) < 2:
        return last
    prev = track["boxes"][-2]
    steps = max(1, track["idx"][-1] - track["idx"][-2])
    vx, vy = (last.x - prev.x) / steps, (last.y - prev.y) / steps
    return Box(last.x + vx * ahead, last.y + vy * ahead, last.w, last.h)


def _cost(track: dict, face: Box, ahead: int) -> float | None:
    """How far a face is from where the track was heading, in face widths; None if it cannot be the same person."""
    guess = _predict(track, ahead)
    if max(face.w, guess.w) / max(1e-6, min(face.w, guess.w)) > SIZE_RATIO:
        return None
    dist = math.hypot(face.cx - guess.cx, face.cy - guess.cy) / max(guess.w, face.w, 1e-6)
    return dist if dist <= MATCH * ahead else None


def track_faces(samples: list[Sample]) -> list[dict[str, Any]]:
    """Follow faces across samples. Each face goes to the track whose predicted position it is closest to, the
    closest pairs first, so two faces that cross keep their own tracks while they move steadily."""
    tracks: list[dict] = []
    for i, sample in enumerate(samples):
        live = [t for t in tracks if i - t["idx"][-1] <= GAP + 1]
        pairs = []
        for ti, t in enumerate(live):
            for fi, face in enumerate(sample.faces):
                c = _cost(t, face, i - t["idx"][-1])
                if c is not None:
                    pairs.append((c, ti, fi))
        used_t: set[int] = set()
        used_f: set[int] = set()
        for _c, ti, fi in sorted(pairs):
            if ti in used_t or fi in used_f:
                continue
            used_t.add(ti)
            used_f.add(fi)
            live[ti]["idx"].append(i)
            live[ti]["boxes"].append(sample.faces[fi])
            live[ti]["t"].append(sample.t)
            live[ti]["mouth"].append(sample.mouth[fi] if sample.mouth and fi < len(sample.mouth) else None)
        for fi, face in enumerate(sample.faces):
            if fi not in used_f:
                tracks.append({"idx": [i], "boxes": [face], "t": [sample.t],
                               "mouth": [sample.mouth[fi] if sample.mouth and fi < len(sample.mouth) else None]})
    out = []
    for t in tracks:
        if len(t["idx"]) < MIN_SAMPLES:
            continue
        n = len(t["boxes"])
        mean = Box(sum(b.x for b in t["boxes"]) / n, sum(b.y for b in t["boxes"]) / n,
                   sum(b.w for b in t["boxes"]) / n, sum(b.h for b in t["boxes"]) / n)
        out.append({"start": round(t["t"][0], 2), "end": round(t["t"][-1], 2), "samples": n,
                    "box": mean.to_list(), "path": [[round(tt, 2), *b.to_list()] for tt, b in zip(t["t"], t["boxes"])],
                    "mouth": t["mouth"]})
    out.sort(key=lambda t: (t["start"], t["box"][0]))
    for n, t in enumerate(out, 1):
        t["id"] = n
    return out


def people_over_time(samples: list[Sample]) -> list[dict[str, Any]]:
    """How many faces are on screen, as stretches of the same count. A one-sample change is smoothed away
    (the middle of three samples), since a missed detection is likelier than someone popping in for a moment."""
    counts = [len(s.faces) for s in samples]
    smooth = [sorted(counts[max(0, i - 1):i + 2])[len(counts[max(0, i - 1):i + 2]) // 2] for i in range(len(counts))]
    out: list[dict[str, Any]] = []
    for s, c in zip(samples, smooth):
        if out and out[-1]["people"] == c:
            out[-1]["end"] = round(s.t, 2)
        else:
            out.append({"start": round(s.t, 2), "end": round(s.t, 2), "people": c})
    return out


def _stretches(speech: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Speech as stretches: words closer than SPEECH_JOIN seconds belong together."""
    out: list[list[float]] = []
    for a, b in sorted(speech):
        if out and a - out[-1][1] <= SPEECH_JOIN:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    pieces = []
    for a, b in out:  # long stretches in equal pieces of at most WINDOW seconds
        n = max(1, math.ceil((b - a) / WINDOW - 1e-9))
        pieces += [(a + (b - a) * k / n, a + (b - a) * (k + 1) / n) for k in range(n)]
    return pieces


def _join(rows: list[dict]) -> list[dict]:
    """Neighbouring pieces of one stretch of speech with the same result become one row (the lower confidence)."""
    out: list[dict] = []
    for r in rows:
        last = out[-1] if out else None
        if (last and abs(last["end"] - r["start"]) < 0.02 and last["result"] == r["result"]
                and last["track"] == r["track"] and last.get("candidate") == r.get("candidate")):
            last["end"] = r["end"]
            if r["confidence"] is not None:
                last["confidence"] = min(last["confidence"], r["confidence"])
        else:
            out.append(dict(r))
    return out


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def speakers(tracks: list[dict], speech: list[tuple[float, float]]) -> dict[str, Any]:
    """A guess at who is speaking, from mouth movement only: during each stretch of speech, the face whose mouth
    moved most, compared with the other faces and with that face when nobody is speaking. No AI, no voices.

    It cannot tell a voice from off screen, someone talking with their mouth hidden, or a face that only chews or
    smiles in time with someone else's words, so every stretch carries a confidence and an "unclear" result is
    reported as such rather than guessed.
    """
    measured = [t for t in tracks if any(m is not None for m in t.get("mouth") or [])]
    base = {"source": "measured", "method": "mouth movement in sampled frames, matched with when words are heard"}
    if not tracks:
        return {**base, "available": False, "note": "No faces were found in this clip.", "stretches": [], "by_track": []}
    if not measured:
        return {**base, "available": False, "stretches": [], "by_track": [],
                "note": "Mouth movement was not measured for this clip (framed before the speaker guess was added). "
                        "Framing it again measures it."}
    if not speech:
        return {**base, "available": False, "note": "No words were heard in this clip.", "stretches": [], "by_track": []}

    def talking(t: float) -> bool:
        return any(a - SPEECH_PAD <= t <= b + SPEECH_PAD for a, b in speech)

    quiet = {}
    for tr in measured:
        quiet[tr["id"]] = _mean([m for (tt, *_b), m in zip(tr["path"], tr["mouth"]) if m is not None and not talking(tt)])
    out = []
    for a, b in _stretches(speech):
        cands = []
        for tr in measured:
            inside = [m for (tt, *_b), m in zip(tr["path"], tr["mouth"]) if a <= tt <= b and m is not None]
            if len(inside) >= max(1, round((b - a) * 5 * MIN_SEEN)):
                cands.append((sum(inside) / len(inside), tr["id"]))
        row: dict[str, Any] = {"start": round(a, 2), "end": round(b, 2), "track": None, "confidence": None}
        cands.sort(reverse=True)
        if not cands or cands[0][0] < MIN_ACTIVITY:
            row["result"] = "no moving mouth seen" if cands else "no face seen"
        else:
            top, tid = cands[0]
            rival = cands[1][0] if len(cands) > 1 else None
            calm = quiet.get(tid)
            margins = [(top - x) / top for x in (rival, calm) if x is not None]
            conf = max(0.0, min(margins)) if margins else 0.3  # nothing to compare with: a weak guess at most
            row["confidence"] = round(conf, 2)
            row["track"] = tid if conf >= UNCLEAR else None
            row["result"] = "speaking" if conf >= UNCLEAR else "unclear"
            row["candidate"] = tid
        out.append(row)
    out = _join(out)
    total = sum(r["end"] - r["start"] for r in out) or 1.0
    by = []
    for tr in tracks:
        secs = sum(r["end"] - r["start"] for r in out if r["track"] == tr["id"])
        by.append({"track": tr["id"], "seconds": round(secs, 1), "share": round(secs / total, 2)})
    named = sum(1 for r in out if r["track"] is not None)
    return {**base, "available": True, "stretches": out, "by_track": by,
            "note": f"{named} of {len(out)} stretches of speech matched to a face; the rest are unclear or "
                    "have no face with a moving mouth (a voice from off screen, for example)."}


def clip_scene(samples: list[Sample], speech: list[tuple[float, float]] | None = None) -> dict[str, Any]:
    """A clip's people: tracks and counts from its face scan, and (with the clip's word timings) who speaks."""
    tracks = track_faces(samples)
    counts = [len(s.faces) for s in samples]
    people = people_over_time(samples)
    typical = max(set(counts), key=counts.count) if counts else 0
    who = speakers(tracks, speech or [])
    return {"tracks": [{k: v for k, v in t.items() if k != "mouth"} for t in tracks], "people": people,
            "most_people": max(counts, default=0), "usual_people": typical, "speakers": who,
            "samples": len(samples), "source": "measured", "seen_in": "sampled frames"}


def in_range(events: list[dict], start: float, end: float) -> list[dict]:
    return [e for e in events if e["end"] >= start and e["start"] <= end]


def transitions(signals: dict) -> dict[str, Any]:
    """The video's cuts, fades and camera moves, as stored by the video-signals stage."""
    cuts = [{"kind": "cut", "start": c, "end": c, "source": "measured", "confidence": None} for c in signals.get("cuts") or []]
    measured = "fades" in signals
    return {
        "measured": measured,
        "note": None if measured else "Fades and camera moves were not measured for this video (analysed before they "
                                      "were added). “Run analysis again” on the project page measures them; it also "
                                      "asks the AI to pick moments again.",
        "cuts": cuts, "fades": list(signals.get("fades") or []), "camera_moves": list(signals.get("camera_moves") or []),
    }
