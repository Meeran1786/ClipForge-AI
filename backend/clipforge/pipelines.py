"""Job pipelines.

`ingest_local` - a video file on this computer: read its facts, grab a poster
                 frame, make a 360p preview copy, extract 16 kHz mono audio.
`ingest_url`   - a link: look the video up, download it (only with a rights
                 record), then the same four stages.
`selftest`     - checks the machine can do what the app needs: FFmpeg present, a
             captioned vertical render works, storage is writable. Its last two
             stages only wait, so progress, cancel and resume-after-kill can be
             seen without a real video.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import shutil
import tempfile
from pathlib import Path

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from .ai import make_reasoner
from .analysis.audio_signals import analyse_audio
from .analysis.transcript import (
    make_transcriber,
    model_is_downloaded,
    offset_segments,
    plan_chunks,
    read_audio,
    tighten,
    transcribe_span,
    unworded,
)
from .analysis.video_signals import analyse_video
from .ingest import PLATFORM_LABELS, IngestRefused, source_for
from .jobs.engine import Pipeline, StageContext, StageDef
from . import brand as brand_mod
from . import caption_emoji as emoji_mod
from . import scene as scene_mod
from . import clip_edits as edits_mod
from . import timeline as timeline_mod
from . import director as director_mod
from .measure import Measured
from . import analytics
from .cleanup import original_needed
from . import hooks as hooks_mod
from . import learning as learning_mod
from . import metadata as md
from . import moment_quality
from . import qc
from . import youtube as yt
from .ai.base import AIError
from . import story as story_mod
from . import title_overlay as title_mod
from . import motion_text as text_mod
from .captions import (build_captions, clip_words, credit_tag_text, label_size, part_label_text, tag_size, to_ass,
                       unworded_check)
from .duration import ClipPlan, Context, DurationSettings, Word, plan_moment
from .framing import (
    LAYOUT_LABELS,
    Box,
    OUT_H,
    OUT_W,
    FramePlan,
    decode_size,
    drawer,
    faces_in_output,
    find_facecam,
    letterbox,
    make_detector,
    place_text,
    plan_clip,
    samples_from_json,
    scan_has_mouth,
    samples_to_json,
    scan_faces,
    snap_to_overlay,
    spread_frames,
)
from .media import (
    MediaError,
    MixSpec,
    extract_audio,
    hardware_encoder,
    make_proxy,
    make_thumbnail,
    measure_loudness,
    probe_media,
    read_frames,
    render_framed,
    replace_audio,
    render_music_stem,
    render_ranges,
    run,
    tool_version,
)
from .media import _filter_path
from datetime import timedelta

from . import outreach
from . import schedule as schedule_mod
from .models import Clip, ClipRevision, Job, Moment, Project, Setting, Streamer, Track, TranscriptSegment, iso, utcnow
from .music import (
    MIN_GAP_DB,
    TrackInfo,
    choose_track,
    clip_windows,
    is_plain_conversation,
    level_in_windows,
    licence_problems,
    merge_ranges,
    plan_mix,
    preferred_moods,
    requires_attribution,
    silence_gaps,
    to_clip_time,
    write_envelope,
)
from .schemas import ProjectOptions, normalise_options
from .moments import (SCORE_MODELS, Line, clean_weights, clean_weights_v2, clean_weights_v3, detect_moments,
                      v2_weights_from, v3_weights_from)
from .moments import select as pick_selected
from .rights import download_blocker, publish_refusal, publish_status, write_rights_file


log = logging.getLogger("clipforge.pipelines")

def default_link_title(kind: str) -> str:
    """Placeholder name for a link project until the platform tells us the real title."""
    return f"{PLATFORM_LABELS.get(kind, kind.capitalize())} video"

# ---- ingest -----------------------------------------------------------------

MIN_FREE_BYTES = 2 * 1024**3  # keep this much free after a download


def _source_file(ctx: StageContext) -> Path:
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        if project is None or not project.source_path:
            raise MediaError("This project has no video file yet")
        path = Path(project.source_path)
    if not path.is_file():
        raise MediaError(f"The video file is missing: {path}")
    return path


def _media_info(ctx: StageContext) -> dict:
    info = ctx.results.get("probe")
    if info:
        return info
    with ctx.session() as s:
        return dict(s.get(Project, ctx.project_id).media or {})


def _metadata(ctx: StageContext) -> dict:
    """Look the link up on its platform. Nothing is downloaded here."""
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        url, kind = project.source_url, project.source_kind
        blocker = download_blocker(project.rights_status, project.creator, project.rights_note)
    # The same check runs when the project is created; it is repeated here so no
    # code path can reach the download without a rights record.
    if blocker:
        raise IngestRefused(blocker, "rights", hint=False)
    source = source_for(url or "")
    if source is None:
        raise IngestRefused("This link is not from a supported platform.", "unsupported")

    ctx.report(0.1, f"Asking {source.label} about this video")
    meta = source.fetch_metadata(url, ctx.settings)

    free = shutil.disk_usage(ctx.settings.data_dir).free
    est = meta.est_bytes or 0
    with ctx.session() as s:
        opts = s.get(Project, ctx.project_id).options or {}
    start, end = opts.get("source_start"), opts.get("source_end")
    if est and meta.duration and (start is not None or end is not None):
        # only the chosen part is downloaded: size the check for that part, not the whole video
        part = max(0.0, min(float(end or meta.duration), meta.duration) - float(start or 0))
        est = int(est * part / meta.duration)
    need = int(est * 1.4) + MIN_FREE_BYTES
    if free < need:
        raise IngestRefused(
            f"Not enough disk space: this video needs about {need / 1024**3:.1f} GB free "
            f"and the data drive has {free / 1024**3:.1f} GB.",
            "disk", hint=False,
        )

    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        project.source_meta = meta.to_dict()
        if meta.title and project.title == default_link_title(kind):
            project.title = meta.title[:300]
        refusal = _permission_mismatch(s, project, meta)
        if refusal:
            project.rights_status, project.permission_id = "unverified", None
            project.rights_note = refusal
            write_rights_file(ctx.settings, project)
        s.commit()
    ctx.publish_project()
    if refusal:
        raise IngestRefused(refusal, "rights", hint=False)
    return meta.to_dict()


def _permission_mismatch(s, project: Project, meta) -> str | None:
    """A permission recorded for one streamer must not cover someone else's video."""
    if project.permission_id is None:
        return None
    streamer = s.get(Streamer, project.permission_id)
    who = (streamer.name or streamer.handle) if streamer else "that streamer"
    if streamer is None or streamer.status != "approved":
        return f"Not downloaded: the permission from {who} is no longer recorded as approved."
    if outreach.belongs_to(streamer, meta.creator, meta.creator_url) is False:
        return (f"Not downloaded: this video is from “{meta.creator or meta.creator_url}”, not from {who}, "
                "whose permission was recorded. Choose the right streamer, or record this creator's permission.")
    return None


def _download(ctx: StageContext) -> dict:
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        url = project.source_url
        blocker = download_blocker(project.rights_status, project.creator, project.rights_note)
        opts = project.options or {}
        start, end = opts.get("source_start"), opts.get("source_end")
        meta_duration = (project.source_meta or {}).get("duration")
    if blocker:
        raise IngestRefused(blocker, "rights", hint=False)
    source = source_for(url or "")
    if source is None:
        raise IngestRefused("This link is not from a supported platform.", "unsupported")
    section = None
    if start is not None or end is not None:
        section = (float(start or 0), float(end or meta_duration or 10**7))
        clock = lambda x: f"{int(x) // 60}:{int(x) % 60:02d}"
        ctx.report(0.02, f"Downloading only {clock(section[0])} to {clock(section[1])} (minutes:seconds)"
                   if end else f"Downloading from {clock(section[0])} (minutes:seconds)")

    dest_dir = ctx.settings.project_dir(ctx.project_id)
    path = source.download(url, dest_dir, ctx.settings, ctx.report, section=section)
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        project.source_path = str(path)
        s.commit()
    ctx.publish_project()
    return {"path": str(path), "bytes": path.stat().st_size}


def _download_again(ctx: StageContext) -> dict:
    """Fetch an original that was deleted to save space, and make sure it is still the same video."""
    with ctx.session() as s:
        before = dict(s.get(Project, ctx.project_id).media or {})
    result = _download(ctx)
    path = Path(result["path"])
    info = probe_media(ctx.settings, path)
    if abs((info.get("duration") or 0) - (before.get("duration") or 0)) > 2.0:
        path.unlink(missing_ok=True)  # every cut and caption is timed on the old one
        raise IngestRefused("The video at this link is no longer the same length, so it does not fit this project's "
                            "clips. Make a new project from it instead.", "changed", hint=False)
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        project.media, project.original = info, None
        s.commit()
    ctx.publish_project()
    return result


def _original_again_finished(s: Session, job: Job) -> None:
    """However it ends, the project is as usable as before."""
    project = s.get(Project, job.project_id) if job.project_id else None
    if project is not None:
        project.status = "ready"
        project.status_detail = (f"The original was not downloaded again: {job.error}" if job.status == "failed"
                                 else None)


def _probe(ctx: StageContext) -> dict:
    path = _source_file(ctx)
    ctx.report(0.1, "Reading video information")
    info = probe_media(ctx.settings, path)
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        project.media = info
        s.commit()
        write_rights_file(ctx.settings, project)
    ctx.publish_project()
    return info


def _thumbnail(ctx: StageContext) -> dict:
    path = _source_file(ctx)
    duration = _media_info(ctx).get("duration") or 0
    at = min(duration * 0.1, 30.0) if duration else 0.0
    ctx.report(0.2, "Grabbing a poster frame")
    dest = ctx.settings.project_dir(ctx.project_id) / "thumbnail.jpg"
    make_thumbnail(ctx.settings, path, dest, at)
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        project.thumbnail = str(dest)
        s.commit()
    ctx.publish_project()
    return {"thumbnail": str(dest)}


def _proxy(ctx: StageContext) -> dict:
    path = _source_file(ctx)
    info = _media_info(ctx)
    dest = ctx.settings.project_dir(ctx.project_id) / "proxy.mp4"
    make_proxy(ctx.settings, path, dest, info, lambda f: ctx.report(f, "Making a small preview copy"))
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        project.proxy_path = str(dest)
        s.commit()
    ctx.publish_project()
    ctx.report(1.0, f"Preview copy: {dest.stat().st_size / 1e6:.0f} MB")
    return {"proxy": str(dest), "bytes": dest.stat().st_size}


def _audio(ctx: StageContext) -> dict:
    path = _source_file(ctx)
    info = _media_info(ctx)
    if not info.get("has_audio"):
        ctx.report(1.0, "This video has no sound, so there is no audio to extract")
        return {"audio": None}
    dest = ctx.settings.project_dir(ctx.project_id) / "audio.wav"
    extract_audio(ctx.settings, path, dest, info, lambda f: ctx.report(f, "Extracting the audio track"))
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        project.audio_path = str(dest)
        s.commit()
    ctx.publish_project()
    ctx.report(1.0, f"Audio: {dest.stat().st_size / 1e6:.0f} MB")
    return {"audio": str(dest), "bytes": dest.stat().st_size}


# ---- analysis ---------------------------------------------------------------


def _clock(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _note_analysis(ctx: StageContext, key: str, value: dict) -> None:
    """Merge one stage's summary into Project.analysis."""
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        project.analysis = {**(project.analysis or {}), key: value}
        s.commit()
    ctx.publish_project()


def _audio_signals(ctx: StageContext) -> dict:
    with ctx.session() as s:
        audio = s.get(Project, ctx.project_id).audio_path
    if not audio or not Path(audio).is_file():
        ctx.report(1.0, "This video has no sound to analyse")
        return {"skipped": True}
    data = analyse_audio(Path(audio), lambda f: ctx.report(f, "Measuring loudness and silences"))
    out = ctx.settings.project_dir(ctx.project_id) / "audio_signals.json"
    out.write_text(json.dumps(data), encoding="utf-8")
    summary = {
        "events": len(data["events"]),
        "silences": len(data["silences"]),
        "silence_seconds": data.get("stats", {}).get("silence_seconds", 0),
    }
    _note_analysis(ctx, "audio", summary)
    ctx.report(1.0, f"{summary['events']} sudden loud moments, {_clock(summary['silence_seconds'])} of silence")
    return summary


def _video_signals(ctx: StageContext) -> dict:
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        proxy, duration = project.proxy_path, (project.media or {}).get("duration")
    if not proxy or not Path(proxy).is_file():
        raise MediaError("The preview copy is missing; prepare the video again")
    data = analyse_video(ctx.settings, Path(proxy), duration, lambda f: ctx.report(f, "Looking for scene changes"))
    out = ctx.settings.project_dir(ctx.project_id) / "video_signals.json"
    out.write_text(json.dumps(data), encoding="utf-8")
    summary = {"cuts": len(data["cuts"]), "fades": len(data["fades"]), "camera_moves": len(data["camera_moves"])}
    _note_analysis(ctx, "video", summary)
    _note_analysis(ctx, "scene", {**summary, "source": "measured", "seen_in": "sampled frames"})
    ctx.report(1.0, f"{summary['cuts']} scene changes, {summary['fades']} fades, "
                    f"{summary['camera_moves']} sudden camera moves")
    return summary


def _transcript(ctx: StageContext) -> dict:
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        audio = project.audio_path
        state = dict((project.analysis or {}).get("transcript") or {})
    if not audio or not Path(audio).is_file():
        ctx.report(1.0, "This video has no sound to transcribe")
        return {"skipped": True}

    signals_file = ctx.settings.project_dir(ctx.project_id) / "audio_signals.json"
    signals = json.loads(signals_file.read_text(encoding="utf-8")) if signals_file.is_file() else {}
    silences = signals.get("silences") or []
    plan = [tuple(c) for c in state.get("plan") or []]
    if not plan:
        duration = signals.get("duration") or _media_info(ctx).get("duration") or 0
        plan = plan_chunks(
            duration, signals.get("loudness") or [], signals.get("hop") or 0.5,
            float(ctx.settings.transcript_chunk_seconds),
        )
    total = plan[-1][1] if plan else 0.0
    done = int(state.get("chunks_done", 0))
    language = state.get("language") or (None if ctx.settings.language == "auto" else ctx.settings.language)

    if done < len(plan):
        if not model_is_downloaded(ctx.settings):
            ctx.report(0.0, "Downloading the speech model (first time only, about 500 MB)")
        else:
            ctx.report(plan[done][0] / total if total else 0.0, "Loading the speech model")
        transcriber = make_transcriber(ctx.settings)
        loudness, hop = signals.get("loudness") or [], float(signals.get("hop") or 0.5)
        try:
            for i, (a, b) in enumerate(plan):
                if i < done:
                    continue  # saved before an earlier interruption

                def tick(fraction: float, a: float = a, b: float = b) -> None:
                    at = a + (b - a) * fraction
                    ctx.report(min(0.99, at / total), f"Transcribing: {_clock(at)} of {_clock(total)}")

                def split(x: float, y: float, mid: float) -> None:
                    ctx.report(min(0.99, x / total), f"Low on memory: transcribing {_clock(x)}-{_clock(y)} in smaller parts")

                tick(0.0)
                # runs out of memory? the stretch is done in halves (see transcribe_span)
                rows, heard = transcribe_span(transcriber, audio, a, b, language, tick, total, loudness, hop, split)
                language = language or heard
                rows = tighten(rows, silences)
                missed = _unworded_speech(transcriber, audio, a, b, rows)
                with ctx.session() as s:
                    project = s.get(Project, ctx.project_id)
                    s.add_all(
                        TranscriptSegment(project_id=project.id, chunk=i, start=r["start"], end=r["end"],
                                          text=r["text"], words=r["words"])
                        for r in rows
                    )
                    lines = int(state.get("lines", 0)) + len(rows)
                    state = {
                        "plan": [list(c) for c in plan], "chunks_done": i + 1, "lines": lines,
                        "language": language, "model": transcriber.name, "done": i + 1 == len(plan),
                        "unworded": list(state.get("unworded") or []) + missed,
                    }
                    # the chunk's lines and the "chunk finished" mark are saved together
                    project.analysis = {**(project.analysis or {}), "transcript": state}
                    s.commit()
                ctx.publish_project()
        finally:
            # Whatever happened, give the model's memory back before the stage ends or is retried.
            release = getattr(transcriber, "close", None)
            if callable(release):
                release()

    if not plan:
        _note_analysis(ctx, "transcript", {"plan": [], "chunks_done": 0, "lines": 0, "language": language,
                                           "model": None, "done": True})
    lines = int(state.get("lines", 0))
    ctx.report(1.0, f"{lines} spoken lines" + (f", language: {language}" if language else ""))
    return {"lines": lines, "language": language}


def _unworded_speech(transcriber, audio: str, a: float, b: float, rows: list[dict]) -> list[list[float]]:
    """Stretches of [a, b] where a voice is heard but the speech model wrote no words (see `unworded`).

    Only a check: if it cannot run (a stand-in model, low memory), the transcript is kept without it.
    """
    heard_speech = getattr(transcriber, "heard_speech", None)
    if not callable(heard_speech):
        return []
    try:
        return unworded(heard_speech(read_audio(audio, a, b), a), rows)
    except Exception as exc:  # noqa: BLE001 - the transcript itself is fine
        reason = str(exc)
    log.warning("Could not check %.0f-%.0f s for speech without words: %s", a, b, reason)
    return []


WEIGHTS_KEY = "score_weights"  # model v1: the owner's weights, never rewritten by an upgrade
WEIGHTS_V2_KEY = "score_weights_v2"  # model v2: made once from the v1 weights by the 0.85 rule, then the owner's
WEIGHTS_V3_KEY = "score_weights_v3"  # model v3: made once from the v2 weights by the 0.97 rule, then the owner's
MODEL_KEY = "score_model"  # which model scores moments; "v1" until the owner switches


def load_weights(s: Session) -> dict[str, float]:
    row = s.get(Setting, WEIGHTS_KEY)
    return clean_weights(row.value if row else None)


def load_weights_v2(s: Session) -> dict[str, float]:
    """The v2 weights. The first time, they are made from the saved v1 weights by the approved rule and
    stored with a record of how; the v1 weights are left exactly as they are."""
    row = s.get(Setting, WEIGHTS_V2_KEY)
    if row is not None and isinstance(row.value, dict) and row.value.get("weights"):
        return clean_weights_v2(row.value["weights"])
    v1_row = s.get(Setting, WEIGHTS_KEY)
    weights = v2_weights_from(v1_row.value if v1_row else None)
    s.add(Setting(key=WEIGHTS_V2_KEY, value={
        "weights": weights, "made_at": iso(utcnow()),
        "made_from": dict(v1_row.value) if v1_row and isinstance(v1_row.value, dict) else "defaults",
        "rule": "each v1 weight x 0.85, plus payoff 0.08, dialogue 0.04, activity 0.03 (approved 2026-12-08)",
    }))
    s.flush()
    return weights


def load_weights_v3(s: Session) -> dict[str, float]:
    """The v3 weights. The first time, they are made from the v2 weights (themselves made from v1 if need be)
    by the approved rule and stored with a record of how; the v1 and v2 weights are left exactly as they are."""
    row = s.get(Setting, WEIGHTS_V3_KEY)
    if row is not None and isinstance(row.value, dict) and row.value.get("weights"):
        return clean_weights_v3(row.value["weights"])
    v2 = load_weights_v2(s)
    weights = v3_weights_from(v2)
    s.add(Setting(key=WEIGHTS_V3_KEY, value={
        "weights": weights, "made_at": iso(utcnow()), "made_from": dict(v2),
        "rule": "each v2 weight x 0.97, plus pace 0.03 (approved 2026-12-09)",
    }))
    s.flush()
    return weights


def load_weights_for(s: Session, model: str) -> dict[str, float]:
    return {"v2": load_weights_v2, "v3": load_weights_v3}.get(model, load_weights)(s)


def weights_row_key(model: str) -> str:
    return {"v2": WEIGHTS_V2_KEY, "v3": WEIGHTS_V3_KEY}.get(model, WEIGHTS_KEY)


def backfill_pace(settings, s: Session) -> int:
    """Measure pace for stored moments that do not have it, from each project's stored video signals (no AI,
    nothing re-read from the video). Moments of a video analysed before fades and camera moves existed are
    left without it."""
    from . import moment_quality

    done = 0
    cache: dict[int, dict] = {}
    for m in s.scalars(select(Moment)).all():
        if (m.measured or {}).get("pace") is not None:
            continue
        if m.project_id not in cache:
            f = settings.project_dir(m.project_id) / "video_signals.json"
            cache[m.project_id] = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
        pace = moment_quality.pace_score(cache[m.project_id], m.start, m.end)
        if pace is not None:
            m.measured = {**(m.measured or {}), "pace": pace}
            done += 1
    s.flush()
    return done


def score_model(s: Session) -> str:
    row = s.get(Setting, MODEL_KEY)
    value = row.value if row is not None else None
    return value if value in SCORE_MODELS else "v1"


def active_weights(s: Session) -> tuple[str, dict[str, float]]:
    model = score_model(s)
    return model, load_weights_for(s, model)


def _moments(ctx: StageContext) -> dict:
    """Pick and score the moments worth clipping. Needs an AI provider."""
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        options = dict(project.options or {})
        proxy = Path(project.proxy_path) if project.proxy_path else None
        duration = float((project.media or {}).get("duration") or 0)
        model, weights = active_weights(s)
        s.commit()  # the v2 weights, if they were just made
        rows = s.scalars(
            select(TranscriptSegment)
            .where(TranscriptSegment.project_id == ctx.project_id)
            .order_by(TranscriptSegment.start, TranscriptSegment.id)
        ).all()
        lines = [Line(i, r.start, r.end, r.text) for i, r in enumerate(rows, start=1)]
    signals_file = ctx.settings.project_dir(ctx.project_id) / "audio_signals.json"
    events = json.loads(signals_file.read_text(encoding="utf-8")).get("events", []) if signals_file.is_file() else []
    video_file = ctx.settings.project_dir(ctx.project_id) / "video_signals.json"
    video_signals = json.loads(video_file.read_text(encoding="utf-8")) if video_file.is_file() else {}
    motion, motion_hop = list(video_signals.get("motion") or []), float(video_signals.get("hop") or 0)
    with ctx.session() as s:
        audio_path = s.get(Project, ctx.project_id).audio_path
    audio = Path(audio_path) if audio_path else None

    def measure(c) -> dict:
        out = moment_quality.measure(ctx.settings, audio, proxy, motion, motion_hop, c.start, c.end)
        pace = moment_quality.pace_score(video_signals, c.start, c.end)
        if pace is not None:
            out["pace"] = pace  # used only by score model v3
        return out

    if not lines and not events:
        with ctx.session() as s:
            s.execute(delete(Moment).where(Moment.project_id == ctx.project_id))
            s.commit()
        _note_analysis(ctx, "moments", {"found": 0, "selected": 0, "note": "no speech and no loud moments"})
        ctx.report(1.0, "No speech and no loud moments in this video, so there is nothing to pick from")
        return {"found": 0}

    ctx.report(0.0, "Connecting to the AI")
    reasoner = make_reasoner(ctx.settings)
    ranked, notes = detect_moments(
        reasoner, ctx.settings,
        lines=lines, events=events, duration=duration, proxy=proxy, options=options, weights=weights, model=model,
        work_dir=ctx.settings.project_dir(ctx.project_id) / "sheets",
        report=ctx.report, check=ctx.check, motion=motion, motion_hop=motion_hop, measure=measure,
        cuts=[float(x) for x in video_signals.get("cuts") or []],
    )
    shutil.rmtree(ctx.settings.project_dir(ctx.project_id) / "sheets", ignore_errors=True)

    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        s.execute(delete(Moment).where(Moment.project_id == ctx.project_id))
        s.add_all(
            Moment(
                project_id=ctx.project_id, start=c.start, end=c.end, peak=c.peak, category=c.category,
                score=c.score, subscores=c.subscores, reason=c.reason, excerpt=c.excerpt, visual=c.visual,
                visual_checked=c.visual_checked, source=c.source, rank=c.rank, selected=c.selected,
                core_start=c.core_start, core_end=c.core_end, measured=c.measured or None, flags=c.flags or None,
            )
            for c in ranked
        )
        project.analysis = {**(project.analysis or {}), "moments": notes}
        s.commit()
    ctx.publish_project()

    message = f"{notes['found']} moments found, {notes['selected']} selected"
    if notes["visual_failed"]:
        message += f" ({notes['visual_failed']} picture check(s) failed; those scores come from the words alone)"
    ctx.report(1.0, message)
    return notes


CLIP_OVERLAP_LIMIT = 0.5  # two clips sharing more than this much of the shorter one show the same event


def _clip_dir(settings, project_id: int) -> Path:
    return settings.project_dir(project_id) / "clips"


STUDIO_RANK = 100  # Shorts made by Agent Studio are numbered from 101, clear of the moments' own ranks


def studio_clips(s: Session, project_id: int) -> list[Clip]:
    """The Shorts Agent Studio made from an instruction; they belong to no moment."""
    return [c for c in s.scalars(select(Clip).where(Clip.project_id == project_id, Clip.rank > STUDIO_RANK)
                                 .order_by(Clip.rank)).all() if c.moment_id is None]


def clear_clips(s: Session, settings, project_id: int, keep_studio: bool = False) -> None:
    kept = studio_clips(s, project_id) if keep_studio else []
    if kept:
        s.execute(delete(Clip).where(Clip.project_id == project_id, Clip.id.not_in([c.id for c in kept])))
        files = {Path(f) for c in kept for f in (c.preview, c.vertical) if f}
        for path in _clip_dir(settings, project_id).glob("*"):
            if path.is_file() and path not in files:
                path.unlink(missing_ok=True)
        return
    s.execute(delete(Clip).where(Clip.project_id == project_id))
    shutil.rmtree(_clip_dir(settings, project_id), ignore_errors=True)


def _plan_without_speech(start: float, end: float, st: DurationSettings, total: float) -> ClipPlan:
    """A moment nobody speaks in (found by sound alone) is cut by time: there are no sentences to respect."""
    end = min(end, start + st.high, total) if total else min(end, start + st.high)
    length = round(end - start, 2)
    return ClipPlan(round(start, 2), round(end, 2), [(round(start, 2), round(end, 2))], length, length >= 3.0, {
        "requested_seconds": st.target, "actual_seconds": length, "mode": st.mode,
        "first_word": None, "last_word": None, "sentence_complete": None,
        "question_answered": True, "event_complete": None, "speakers_overlap_at_end": False,
        "ending_quality": None, "start_quality": None, "last_word_fully_inside": True,
        "setup_sentences_dropped": 0, "dead_air_removed": 0,
        "reasons": ["Nobody speaks in this stretch, so it is cut by time around the loud moment."],
        "problems": [],
    })


def _clips(ctx: StageContext) -> dict:
    """Place each selected moment's exact cut with the Smart Duration engine and render a preview. No AI."""
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        options = ProjectOptions(**normalise_options(project.options))
        proxy = Path(project.proxy_path) if project.proxy_path else None
        media = dict(project.media or {})
        chosen = s.scalars(
            select(Moment).where(Moment.project_id == ctx.project_id, Moment.selected.is_(True)).order_by(Moment.rank)
        ).all()
        moments = [
            {"id": m.id, "rank": m.rank, "category": m.category, "score": m.score, "peak": m.peak,
             "start": m.core_start if m.core_start is not None else m.start,
             "end": m.core_end if m.core_end is not None else m.end}
            for m in chosen
        ]
        rows = s.scalars(
            select(TranscriptSegment)
            .where(TranscriptSegment.project_id == ctx.project_id)
            .order_by(TranscriptSegment.start, TranscriptSegment.id)
        ).all()
        words = sorted(
            (Word(float(w["s"]), float(w["e"]), str(w["w"]), line_end=k == len(line) - 1)
             for r in rows for line in [[w for w in (r.words or []) if w.get("w")]] for k, w in enumerate(line)),
            key=lambda w: (w.s, w.e),
        )
    folder = ctx.settings.project_dir(ctx.project_id)

    def load(name: str) -> dict:
        path = folder / name
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    audio, video = load("audio_signals.json"), load("video_signals.json")
    total = float(media.get("duration") or audio.get("duration") or 0)
    context = Context(
        words=words,
        silences=[(float(a), float(b)) for a, b in audio.get("silences") or []],
        cuts=[float(t) for t in video.get("cuts") or []],
        events=[float(e["t"]) for e in audio.get("events") or []],
        duration=total,
    )
    st = options.duration_settings()

    planned: list[tuple[dict, ClipPlan]] = []
    accepted: list[ClipPlan] = []
    duplicates = 0
    for moment in moments:
        ctx.check()
        spoken = any(moment["start"] - 1.0 <= w.s <= moment["end"] + 1.0 for w in words)
        plans = (
            plan_moment(context, moment["start"], moment["end"], moment["peak"], st)
            if spoken else [_plan_without_speech(moment["start"], moment["end"], st, total)]
        )
        # two moments can be refined onto the same stretch: keep the better-ranked one
        clash = any(
            min(p.end, a.end) - max(p.start, a.start) > CLIP_OVERLAP_LIMIT * min(p.end - p.start, a.end - a.start)
            for p in plans if p.valid for a in accepted
        )
        if clash:
            duplicates += 1
            continue
        accepted += [p for p in plans if p.valid]
        planned += [(moment, p) for p in plans]

    with ctx.session() as s:
        # 11.5: the owner's edits are kept for the same moment and part; the clip ids change, so the
        # revisions are moved to the new clip. Edits on a moment no longer picked cannot be kept.
        # Shorts made by Agent Studio come from an instruction, not a moment, so they stay as they are.
        kept_edits = {(c.moment_id, c.part or 1): (c.id, dict(c.edits))
                      for c in s.scalars(select(Clip).where(Clip.project_id == ctx.project_id)).all()
                      if c.edits and c.moment_id is not None}
        kept_timelines = {(c.moment_id, c.part or 1): c.timeline
                          for c in s.scalars(select(Clip).where(Clip.project_id == ctx.project_id)).all() if c.timeline}
        clear_clips(s, ctx.settings, ctx.project_id, keep_studio=True)
        s.commit()

    out_dir = _clip_dir(ctx.settings, ctx.project_id)
    made = 0
    records: list[Clip] = []
    for n, (moment, plan) in enumerate(planned):
        ctx.report(n / max(len(planned), 1), f"Cutting clip {n + 1} of {len(planned)}")
        preview = None
        segments, start, end, length = [list(seg) for seg in plan.segments], plan.start, plan.end, plan.duration
        edits = None
        timeline_state = kept_timelines.get((moment["id"], plan.part))
        if (moment["id"], plan.part) in kept_edits:
            old_id, edits = kept_edits.pop((moment["id"], plan.part))
            layer, _bad = edits_mod.parse(edits)
            edits = {**edits, "ai": {"start": start, "end": end, "segments": segments, "duration": length},
                     "previous_clip": old_id}
            doc = timeline_mod.state(timeline_state)["doc"] if edits.get("timeline") else None
            if doc:  # an Agent Studio timeline keeps its exact pieces (they need not follow the AI's ranges)
                segments = timeline_mod.segments(timeline_mod.Timeline(**doc))
                start, end = min(a for a, _ in segments), max(b for _, b in segments)
                length = edits_mod.length(segments)
            elif layer is not None:
                segments = edits_mod.segments_for(segments, layer.start, layer.end)
                start, end, length = segments[0][0], segments[-1][1], edits_mod.length(segments)
        if proxy and proxy.is_file() and length >= 1.0:
            dest = out_dir / f"clip_{moment['rank']:02d}_part{plan.part}.mp4"
            render_ranges(ctx.settings, proxy, dest, segments, has_audio=bool(media.get("has_audio", True)))
            preview = str(dest)
        made += plan.valid
        records.append(Clip(
            project_id=ctx.project_id, status="cut", moment_id=moment["id"], rank=moment["rank"],
            part=plan.part, parts=plan.parts, start=start, end=end,
            segments=segments, duration=length,
            category=moment["category"], score=moment["score"], valid=plan.valid, report=plan.report,
            preview=preview, review="pending", overridden=False, edits=edits,
            timeline=timeline_state if edits and edits.get("timeline") else None,
        ))

    summary = {
        "made": made,
        "not_valid": len(records) - made,
        "duplicates_dropped": duplicates,
        "multi_part_moments": len({r.moment_id for r in records if (r.parts or 1) > 1}),
        "target_seconds": st.target, "mode": st.mode, "split": st.split,
        "edits_kept": sum(1 for r in records if r.edits), "edits_dropped": len(kept_edits),
    }
    with ctx.session() as s:
        s.add_all(records)
        s.flush()
        for r in records:  # the kept edits' history follows them to the new clip
            if r.edits and r.edits.get("previous_clip"):
                s.execute(update(ClipRevision).where(ClipRevision.clip_id == r.edits["previous_clip"])
                          .values(clip_id=r.id))
        project = s.get(Project, ctx.project_id)
        project.analysis = {**(project.analysis or {}), "clips": summary}
        s.commit()
    ctx.publish_project()

    message = f"{made} clip(s) cut"
    if summary["not_valid"]:
        message += f", {summary['not_valid']} could not be cut cleanly"
    if duplicates:
        message += f", {duplicates} dropped as repeats of a better clip"
    if summary["edits_kept"]:
        message += f"; your edits kept on {summary['edits_kept']}"
    if kept_edits:
        message += (f"; your edits on {len(kept_edits)} clip(s) could not be kept: their moment is no longer "
                    "picked (their revisions are still saved)")
    ctx.report(1.0, message)
    return summary


def _edit_cut(ctx: StageContext) -> dict:
    """Cut the preview again for the clips the owner edited (their segments are already set). No AI."""
    ids = {int(i) for i in (ctx.params.get("clip_ids") or [])}
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        proxy = Path(project.proxy_path) if project.proxy_path else None
        has_audio = bool((project.media or {}).get("has_audio", True))
        rows = [(c.id, c.rank or 0, c.part or 1, [list(x) for x in c.segments or []])
                for c in s.scalars(select(Clip).where(Clip.project_id == ctx.project_id)).all() if c.id in ids]
    if not proxy or not proxy.is_file():
        raise MediaError("The preview copy is missing; prepare the video again")
    out_dir = _clip_dir(ctx.settings, ctx.project_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    for n, (cid, rank, part, segments) in enumerate(rows):
        ctx.report(n / max(len(rows), 1), f"Cutting edited clip {n + 1} of {len(rows)}")
        dest = out_dir / f"clip_{rank:02d}_part{part}.mp4"
        render_ranges(ctx.settings, proxy, dest, segments, has_audio=has_audio)
        with ctx.session() as s:
            clip = s.get(Clip, cid)
            if clip is not None:
                clip.preview, clip.vertical, clip.final, clip.status = str(dest), None, None, "cut"
                s.commit()
    ctx.report(1.0, f"{len(rows)} edited clip(s) cut")
    return {"clips": len(rows)}


def track_info(t: Track) -> TrackInfo:
    """A library track as the music engine sees it, with whatever still stops it being usable."""
    problems = licence_problems(t.source, t.licence_name, t.licence_url, t.licence_note, t.attribution)
    if not t.file or not Path(t.file).is_file():
        problems = [*problems, "The track's file is missing from the music folder."]
    return TrackInfo(
        id=t.id, title=t.title, file=t.file, duration=float(t.duration or 0),
        loudness_db=float(t.loudness_db if t.loudness_db is not None else -20.0), moods=list(t.moods or []),
        usable=not problems, problems=problems, bpm=t.bpm, beats=list(t.beats or []),
        phase=int(t.phase or 0), regularity=float(t.regularity or 0.0),
        licence_name=t.licence_name, source=t.source, attribution=t.attribution, channels=int(t.channels or 2),
    )


def load_track_infos(s: Session) -> list[TrackInfo]:
    return [track_info(t) for t in s.scalars(select(Track).order_by(Track.id)).all()]


def plan_project_music(
    s: Session, settings, project_id: int, only_keys: set | None = None, forced: dict | None = None
) -> dict[int, dict]:
    """Decide the music for each moment's clips: {clip id: record}. Parts of one moment share one track.

    `forced` maps a moment key to the owner's choice ({"mode": "none"} or {"mode": "track", "track_id": n}).
    """
    project = s.get(Project, project_id)
    options = ProjectOptions(**normalise_options(project.options))
    clips = list(s.scalars(select(Clip).where(Clip.project_id == project_id).order_by(Clip.rank, Clip.part, Clip.id)).all())
    tracks = {t.id: t for t in load_track_infos(s)}
    moments = {m.id: m for m in s.scalars(select(Moment).where(Moment.project_id == project_id)).all()}
    rows = s.scalars(
        select(TranscriptSegment).where(TranscriptSegment.project_id == project_id)
        .order_by(TranscriptSegment.start, TranscriptSegment.id)
    ).all()
    words = [w for r in rows for w in (r.words or []) if w.get("w")]
    signals = settings.project_dir(project_id) / "audio_signals.json"
    events = [float(e["t"]) for e in json.loads(signals.read_text(encoding="utf-8")).get("events", [])] if signals.is_file() else []
    audio = Path(project.audio_path) if project.audio_path and Path(project.audio_path).is_file() else None

    groups: dict[int, list[Clip]] = {}
    for c in clips:
        groups.setdefault(c.moment_id if c.moment_id is not None else -c.id, []).append(c)
    out: dict[int, dict] = {}
    uses: dict[int, int] = {}
    for key, group in groups.items():
        if only_keys is not None and key not in only_keys:
            continue
        group.sort(key=lambda c: (c.part or 1, c.id))
        choice = (forced or {}).get(key)
        category = group[0].category
        windows: list[tuple[float, float]] = []
        for c in group:
            windows += clip_windows(words, c.segments or [])
        total_len = sum(float(c.duration or 0) for c in group)
        speech_time = sum(b - a for a, b in merge_ranges(windows, 0.0))
        coverage = speech_time / total_len if total_len else 0.0
        has_event = any(a <= e <= b for c in group for a, b in (c.segments or []) for e in events)

        track, manual = None, choice is not None
        if choice and choice.get("mode") == "none":
            reason = "You chose no music for this clip."
        elif choice and choice.get("mode") == "track":
            track = tracks.get(choice.get("track_id"))
            if track is None or not track.usable:
                reason = "That track cannot be used" + (": " + " ".join(track.problems) if track else ": it is not in the library.")
                track = None
            else:
                reason = f"You chose â€œ{track.title}â€."
        elif options.music_mode == "off":
            reason = "Music is turned off for this project."
        elif options.music_mode == "auto" and is_plain_conversation(coverage, has_event):
            reason = (f"Plain conversation: talking fills {coverage:.0%} of the clip with nothing else happening, "
                      "so music would only get in the way.")
        else:
            track, reason = choose_track(list(tracks.values()), category, max(float(c.duration or 0) for c in group), uses)

        if track is None:
            for c in group:
                out[c.id] = {"used": False, "mode": "manual" if manual else "auto", "reason": reason}
            continue
        uses[track.id] = uses.get(track.id, 0) + 1
        matched = next((m for m in preferred_moods(category) if m in track.moods), None)
        prev_end = None
        for c in group:
            segs = [tuple(x) for x in (c.segments or [])]
            moment = moments.get(c.moment_id)
            anchor = to_clip_time(moment.peak, segs) if moment else None
            spoken = clip_windows(words, segs)
            speech_db = level_in_windows(audio, spoken) if audio and spoken else None
            overall = level_in_windows(audio, segs) if audio else None
            gap = edits_mod.gap_for(c.edits, options.music_gap_db)  # 11.5: the owner's per-clip level
            mix = plan_mix(track, float(c.duration or 0), anchor, speech_db,
                           overall if overall is not None else -30.0, gap, continue_from=prev_end)
            prev_end = mix["ends_at"]
            out[c.id] = {
                "used": True, "mode": "manual" if manual else "auto", "track_id": track.id, "title": track.title,
                "mood": matched, "reason": reason, "speech_db": None if speech_db is None else round(speech_db, 1),
                "gap_db": gap, "gap_own": gap != options.music_gap_db, **mix,
                "licence_name": track.licence_name, "source": track.source,
                "credit": track.attribution if requires_attribution(track.licence_name) else None,
            }
    return out


def _music(ctx: StageContext) -> dict:
    """Choose each clip's background music (or none) and where in the track it starts. No AI."""
    ctx.report(0.0, "Choosing music")
    with ctx.session() as s:
        plans = plan_project_music(s, ctx.settings, ctx.project_id)
        for c in s.scalars(select(Clip).where(Clip.project_id == ctx.project_id)).all():
            if c.id in plans:
                c.music = plans[c.id]
        project = s.get(Project, ctx.project_id)
        mode = ProjectOptions(**normalise_options(project.options)).music_mode
        used = sum(1 for p in plans.values() if p.get("used"))
        summary = {"mode": mode, "with_music": used, "without_music": len(plans) - used}
        project.analysis = {**(project.analysis or {}), "music": summary}
        s.commit()
    ctx.publish_project()
    ctx.report(1.0, f"{used} clip(s) with music, {len(plans) - used} without" if plans else "No clips to score")
    return summary


def _prepare_mix(settings, out_dir: Path, stem: str, music: dict | None, tracks: dict[int, TrackInfo],
                 speech: list[tuple[float, float]], length: float) -> tuple[MixSpec | None, dict | None]:
    """The mix to render for a clip, and its record (which changes if the track can no longer be used)."""
    if not music or not music.get("used"):
        return None, music
    track = tracks.get(music.get("track_id"))
    if track is None or not track.usable:
        why = ("The chosen track is no longer in the library." if track is None
               else "The chosen track no longer has complete licence details.")
        return None, {**music, "used": False, "reason": why}
    envelope = write_envelope(out_dir / f"{stem}_duck.wav", speech, length)
    return MixSpec(Path(track.file), float(music["offset"]), bool(music["loop"]), float(music["gain_db"]),
                   float(music["fade_in"]), float(music["fade_out"]), envelope, track.channels), music


def _measure_mix(settings, out_dir: Path, stem: str, spec: MixSpec, music: dict,
                 speech: list[tuple[float, float]], length: float) -> dict:
    """How far under the speech the music really is, measured on the music as mixed."""
    stem_wav = render_music_stem(settings, spec, length, out_dir / f"{stem}_music.wav")
    try:
        in_speech = level_in_windows(stem_wav, speech)
        open_level = level_in_windows(stem_wav, silence_gaps(speech, length))
    finally:
        stem_wav.unlink(missing_ok=True)
    speech_db = music.get("speech_db")
    gap = None if in_speech is None or speech_db is None else round(speech_db - in_speech, 1)
    return {
        "speech_db": speech_db,
        "music_in_speech_db": None if in_speech is None else round(in_speech, 1),
        "music_open_db": None if open_level is None else round(open_level, 1),
        "gap_db": gap, "required_gap_db": MIN_GAP_DB, "ok": gap is None or gap >= MIN_GAP_DB,
    }


def _render_source(ctx: StageContext) -> tuple[Path, int, int, float, dict]:
    """The video frames are taken from, its size and frame rate, and the project's media facts.

    The original when it is still there: the 360p copy is too soft for a 9:16 crop.
    """
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        media = dict(project.media or {})
        source = Path(project.source_path) if project.source_path else None
        proxy = Path(project.proxy_path) if project.proxy_path else None
    if source and source.is_file() and media.get("width") and media.get("height"):
        return source, int(media["width"]), int(media["height"]), float(media.get("fps") or 30.0), media
    if proxy and proxy.is_file():
        info = probe_media(ctx.settings, proxy)
        return proxy, int(info["width"]), int(info["height"]), float(info.get("fps") or 30.0), media
    raise MediaError("Neither the original video nor its preview copy is available")


def _framing_dir(settings, project_id: int) -> Path:
    return settings.project_dir(project_id) / "framing"


def _faces_file(settings, project_id: int, video: Path, segments: list) -> Path:
    """Face samples are kept per stretch of video, so cutting again with the same ranges does not rescan."""
    key = hashlib.sha1(json.dumps([str(video), [[round(a, 3), round(b, 3)] for a, b in segments]]).encode())
    return _framing_dir(settings, project_id) / f"faces_{key.hexdigest()[:16]}.json"


def _clip_cuts(cuts: list[float], segments: list) -> list[float]:
    """Scene changes inside the clip, and the joins where dead air was cut out, on the clip's clock."""
    out = [c for c in (to_clip_time(t, segments) for t in cuts) if c is not None]
    acc = 0.0
    for a, b in segments[:-1]:
        acc += b - a
        out.append(round(acc, 3))
    return sorted(set(out))


def _framing(ctx: StageContext) -> dict:
    """Find faces in each clip, choose its layout and plan the camera. No AI; the face model runs locally."""
    only = {int(i) for i in (ctx.params.get("clip_ids") or [])}
    video, W, H, _fps, _media = _render_source(ctx)
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        options = ProjectOptions(**normalise_options(project.options))
        moments = {m.id: m.peak for m in s.scalars(select(Moment).where(Moment.project_id == ctx.project_id)).all()}
        words = _words(s, ctx.project_id)
        clips = [
            (c.id, [tuple(seg) for seg in (c.segments or [])], c.moment_id, (c.framing or {}).get("requested"))
            for c in s.scalars(
                select(Clip).where(Clip.project_id == ctx.project_id).order_by(Clip.rank, Clip.part, Clip.id)
            ).all()
        ]
    signals = ctx.settings.project_dir(ctx.project_id) / "video_signals.json"
    cuts = [float(t) for t in json.loads(signals.read_text(encoding="utf-8")).get("cuts", [])] if signals.is_file() else []
    detector = make_detector(ctx.settings)
    _framing_dir(ctx.settings, ctx.project_id).mkdir(parents=True, exist_ok=True)

    # Faces first, for every clip (a scan is kept, so only new stretches of video are read) ...
    clips = [c for c in clips if c[1]]
    found: dict[int, tuple[Path, list]] = {}
    for n, (clip_id, segments, _m, _r) in enumerate(clips):
        ctx.report(0.9 * n / max(len(clips), 1), f"Finding faces in clip {n + 1} of {len(clips)}")
        faces_path = _faces_file(ctx.settings, ctx.project_id, video, segments)
        stored = json.loads(faces_path.read_text(encoding="utf-8")) if faces_path.is_file() else None
        if stored is not None and (detector is None or scan_has_mouth(stored)):
            samples = samples_from_json(stored)
        elif detector is not None:  # not scanned yet, or scanned before mouth movement was measured: once more
            samples = scan_faces(ctx.settings, detector, video, (W, H), segments, ctx.check)
            faces_path.write_text(json.dumps(samples_to_json(samples)), encoding="utf-8")
        else:
            samples = []
        found[clip_id] = (faces_path, samples)
    # ... then the facecam, which stays in one place for the whole video, from all of them together ...
    facecam = find_facecam([x for _, samples in found.values() for x in samples], W, H)
    if facecam is not None and facecam.facecam is not None:
        ctx.report(0.9, "Finding the facecam's edges")
        frames = spread_frames(ctx.settings, video, (W, H), [seg for c in clips for seg in c[1]])
        facecam.facecam, sides = snap_to_overlay(frames, facecam.facecam, W, H, facecam.core)
        if sides:
            facecam.note += f" Its {', '.join(sides)} edge{'s' if len(sides) > 1 else ''} lined up with the overlay."

    # ... then each clip's layout and camera.
    todo = [c for c in clips if not only or c[0] in only]
    for n, (clip_id, segments, moment_id, requested) in enumerate(todo):
        ctx.report(0.9 + 0.1 * n / max(len(todo), 1), f"Framing clip {n + 1} of {len(todo)}")
        faces_path, samples = found[clip_id]
        peak = moments.get(moment_id)
        anchor = to_clip_time(peak, segments) if peak is not None else None
        bars = letterbox(spread_frames(ctx.settings, video, (W, H), segments, count=12), H)
        plan, subject, reason = plan_clip(samples, W, H, requested or options.layout, anchor,
                                          _clip_cuts(cuts, segments), zoom=options.zoom,
                                          facecam=facecam.facecam if facecam else None,
                                          video_checked=detector is not None, bars=bars,
                                          speech=[(w.s, w.e) for w in clip_words(words, [list(x) for x in segments])])
        if detector is None:
            subject.note = "The face model is not installed (tools\\models), so the centre of the picture is kept."
        record = {
            "requested": requested, "layout": plan.layout, "layout_label": LAYOUT_LABELS[plan.layout],
            "reason": reason, "subject": subject.to_dict(), "plan": plan.to_dict(), "faces_file": faces_path.name,
            "samples": len(samples), "detector": detector is not None,
            "tracks": [{k: v for k, v in t.items() if k not in ("path", "mouth")} for t in scene_mod.track_faces(samples)],
        }
        with ctx.session() as s:
            clip = s.get(Clip, clip_id)
            if clip is not None:
                clip.framing = record
                s.commit()

    with ctx.session() as s:
        rows = [c.framing or {} for c in s.scalars(select(Clip).where(Clip.project_id == ctx.project_id)).all()]
        layouts: dict[str, int] = {}
        for r in rows:
            if r.get("layout"):
                layouts[r["layout"]] = layouts.get(r["layout"], 0) + 1
        summary = {"layout": options.layout, "layouts": layouts, "detector": detector is not None,
                   "facecam": facecam.to_dict() if facecam else None,
                   "facecam_clips": sum(1 for r in rows if (r.get("subject") or {}).get("kind") == "facecam"),
                   "face_clips": sum(1 for r in rows if (r.get("subject") or {}).get("kind") == "face")}
        project = s.get(Project, ctx.project_id)
        project.analysis = {**(project.analysis or {}), "framing": summary}
        s.commit()
    ctx.publish_project()
    ctx.report(1.0, ", ".join(f"{n} {LAYOUT_LABELS[k].lower()}" for k, n in layouts.items()) or "No clips to frame")
    return summary


def _clip_plan(settings, project_id: int, framing: dict | None, W: int, H: int) -> tuple[FramePlan, list]:
    """The stored framing of a clip, or a plain centre frame when it has none yet."""
    if framing and framing.get("plan"):
        plan = FramePlan.from_dict(framing["plan"])
        scale = W / plan.src_w
        # planned on the original and rendered from the preview copy after the original was deleted, or the
        # other way round: the same picture at another size
        if abs(plan.src_h * scale - H) <= max(2.0, 0.01 * H):
            path = _framing_dir(settings, project_id) / str(framing.get("faces_file") or "")
            samples = samples_from_json(json.loads(path.read_text(encoding="utf-8"))) if path.is_file() else []
            if (plan.src_w, plan.src_h) != (W, H):
                plan, samples = plan.resized(W, H), [x.scaled(scale) for x in samples]
            return plan, samples
    return FramePlan("full", W, H, {"t": [0.0], "x": [W / 2], "y": [H / 2], "cuts": []}, zoom=False), []


def _render_clip(ctx: StageContext, c: dict, words: list, tracks: dict, options: ProjectOptions,
                 src: tuple[Path, int, int, float, dict], dest: Path, final: bool,
                 on_progress=None, credit: str | None = None, unworded: list | None = None) -> dict:
    """Frame, caption and mix one clip into `dest`. Returns what was decided and measured.

    `credit` is the creator to show on screen (someone else's video), or None. `unworded` are the
    stretches where speech was heard but no words were written (from the transcript stage).
    """
    video, W, H, src_fps, media = src
    segments, length = c["segments"], c["duration"]
    out_dir = dest.parent
    stem = dest.stem.removesuffix("_vertical")  # clip_01_part1.ass beside clip_01_part1_vertical.mp4
    with ctx.session() as s:
        brand = brand_mod.profile_for(s, options)
    o = _overlays(ctx.settings, ctx.project_id, c, words, options, W, H, credit, brand)
    plan, placement, result, story, ass_text = o["plan"], o["placement"], o["result"], o["story"], o["ass"]
    style_in, nearby, title_layout = o["style_in"], o["nearby"], o["title"]
    missing = unworded_check(unworded or [], [list(seg) for seg in segments]) if style_in.enabled else None
    if missing is not None:
        result.checks.append(missing)
    ass_path = None
    if ass_text:
        ass_path = out_dir / f"{stem}.ass"
        ass_path.write_text(ass_text, encoding="utf-8")
    speech = [(w.s, w.e) for w in clip_words(nearby, [list(seg) for seg in segments])]
    # the music ducks under the owner's narration as it does under the speech
    narration = story_mod.windows(story)
    spec, music = _prepare_mix(ctx.settings, out_dir, stem, c["music"], tracks, sorted(speech + narration), length)
    voice = story_mod.build_voice(ctx.settings, story, length, out_dir, stem)
    has_audio = bool(media.get("has_audio", True))
    channels = int(media.get("audio_channels") or 2)
    width = OUT_W if final else 540
    fps = min(src_fps or 30.0, 60.0 if final else 30.0)
    size, scale = decode_size(W, H, width)
    loudness = None
    try:
        gain = limit = None
        if final and (has_audio or spec is not None):
            before = measure_loudness(ctx.settings, video, segments, has_audio=has_audio, music=spec,
                                      audio_channels=channels, voice=voice)
            if before and before.get("lufs") is not None:
                gain = max(-20.0, min(MAX_BOOST_DB, TARGET_LUFS - before["lufs"]))
            limit = PEAK_CEILING
            loudness = {"before_lufs": (before or {}).get("lufs"), "before_true_peak": (before or {}).get("true_peak"),
                        "gain_db": None if gain is None else round(gain, 2), "target_lufs": TARGET_LUFS}
        draw = brand_mod.with_watermark(title_mod.with_logo(drawer(plan, width, scale), title_layout, o["logo"], width),
                                        o["watermark"], o["mark"], width)
        draw = emoji_mod.with_emoji(draw, o["emoji"]["picks"], o["emoji"]["images"], o["emoji"]["y"], width)
        render_framed(ctx.settings, video, dest, segments, draw, size, ass_path,
                      width=width, fps=fps, has_audio=has_audio, music=spec, audio_channels=channels, final=final,
                      gain_db=gain, peak_limit=limit, check=ctx.check, on_progress=on_progress, voice=voice,
                      transition=edits_mod.transition_for(c.get("edits"), len(segments)))
        if loudness is not None:
            # AAC can push a dense, loud mix up to 2 dB over the limiter's ceiling. If the encoded file
            # peaks too high, encode its sound again with the ceiling lowered by the overshoot.
            ceiling_db = 20 * math.log10(limit)
            for _ in range(2):
                tp = (measure_loudness(ctx.settings, dest, [], whole_file=True) or {}).get("true_peak")
                if tp is None or tp <= MAX_TRUE_PEAK:
                    break
                ceiling_db -= tp - MAX_TRUE_PEAK + 0.2
                replace_audio(ctx.settings, dest, video, segments, has_audio=has_audio, music=spec,
                              audio_channels=channels, gain_db=gain, peak_limit=10 ** (ceiling_db / 20), voice=voice)
            loudness["ceiling_db"] = round(ceiling_db, 2)
        if spec is not None and music is not None and not final:
            music = {**music, "measured": _measure_mix(ctx.settings, out_dir, stem, spec, music, speech, length)}
    finally:
        if spec is not None and spec.envelope is not None:
            spec.envelope.unlink(missing_ok=True)
        if voice is not None:
            voice.stem.unlink(missing_ok=True)
            voice.duck.unlink(missing_ok=True)
        if final and ass_path is not None:
            ass_path.unlink(missing_ok=True)
    return {"result": result, "music": music, "placement": placement, "plan": plan, "style": style_in,
            "loudness": loudness, "fps": fps, "gain": gain, "channels": channels,
            # the streamer's speech, less where the owner narrates over it (the clip's sound is lowered there)
            "speech": [(a, b) for a, b in speech if not any(a < ne + 0.2 and b > ns - 0.2 for ns, ne in narration)],
            "has_audio": has_audio, "music_used": spec is not None, "voice_used": voice is not None,
            "story": story_mod.contribution(story, length), "narration": narration,
            "title": title_layout.summary() if title_layout else None, "watermark": o["watermark"], "texts": o["texts"],
            "edited_words": o["edited_words"],
            "emoji": {"shown": o["emoji"]["picks"], "missing": o["emoji"]["missing"]} if style_in.emoji else None}


def _overlays(settings, project_id: int, c: dict, words: list, options: ProjectOptions, W: int, H: int,
              credit: str | None, brand: tuple | None = None) -> dict:
    """Everything drawn over a clip's picture: captions, PART label, credit, Story-mode items and the
    opening title, laid out together so none covers another. Shared by the render and the title preview."""
    segments, length = c["segments"], c["duration"]
    layer, _unreadable = edits_mod.parse(c.get("edits"))
    words, edited_words = edits_mod.apply_words(words, layer.words if layer else None)  # the owner's word fixes
    plan, samples = _clip_plan(settings, project_id, c["framing"], W, H)
    plan = edits_mod.apply_camera(plan, c.get("edits"), [list(x) for x in segments])  # the owner's camera
    style_in = edits_mod.style_for(c.get("edits"), options.caption_style)  # 11.5: a clip's own style
    style = style_in.resolve()
    label_text = part_label_text(c["part"], c["parts"]) if options.part_labels else ""
    tag_text = credit_tag_text(credit) if options.credit_tag else ""
    placement = place_text(plan, samples, style.position, style.size, style.outline,
                           (label_text, *label_size(label_text)) if label_text else None,
                           (tag_text, *tag_size(tag_text)) if tag_text else None)
    lo, hi = min(a for a, _ in segments), max(b for _, b in segments)  # a teaser may come first
    nearby = [w for w in words if float(w["e"]) > lo and float(w["s"]) < hi]
    result = build_captions(nearby, [list(seg) for seg in segments], length, style_in,
                            position=placement["caption_position"], label=placement["label"],
                            tag=placement["tag"], key_words=c.get("key_words"), translation=c.get("translation"))
    # emoji beside the captions, only when the style asks for them; chosen by code from a fixed word list
    emoji = {"picks": [], "images": {}, "missing": [], "y": 0.0}
    if style_in.enabled and style_in.emoji:
        picks = emoji_mod.pick(result.lines, length)
        images, missing = emoji_mod.load(settings.emoji_dir, picks)
        emoji = {"picks": [x for x in picks if x["code"] in images], "images": images, "missing": missing,
                 "y": emoji_mod.anchor_y(placement["caption_position"], style.size, style.outline)}
    emoji_block = ([title_mod.Obstacle(Box(OUT_W / 2 - emoji_mod.SIZE / 2, emoji["y"] - emoji_mod.SIZE / 2,
                                           emoji_mod.SIZE, emoji_mod.SIZE), "emoji")] if emoji["picks"] else [])
    story = story_mod.normalise(c.get("story"))
    ass_text = result.ass
    if story["lines"] or story["cards"] or story["stickers"]:
        cap = placement.get("caption_position")
        ass_text = story_mod.add_to_ass(ass_text or to_ass([], style), story, length,
                                        caption_y=(float(cap) / 100 if cap is not None else None))
    spec = title_mod.spec_of(c.get("title"))
    layout, logo = None, None
    if spec.active():
        if spec.logo:
            logo = title_mod.load_logo(title_mod.logo_dir(settings, project_id) / Path(spec.logo).name)
        blockers = title_mod.obstacles(placement, style.size, style.outline, result.lines if style_in.enabled else [],
                                       story, min(spec.seconds, length))
        blockers += [b for b in emoji_block if any(x["start"] < spec.seconds for x in emoji["picks"])]
        layout = title_mod.place(spec, length, blockers, faces_in_output(plan, samples, spec.seconds),
                                 title_mod.logo_aspect(logo))
        ass_text = title_mod.add_to_ass(ass_text or to_ass([], style), layout)
    texts = []  # Agent Studio's animated texts (A6), clear of everything above for the seconds each one shows
    if layer is not None and layer.texts:
        around = [(0.0, layout.seconds, title_mod.Obstacle(layout.box, "opening title"))] if layout is not None else []
        around += [(x["start"], x["end"], b) for x in emoji["picks"] for b in emoji_block]
        faces = [(smp.t, boxes) for smp, boxes in zip(samples, faces_in_output(plan, samples))]
        texts = text_mod.layouts([x.model_dump() for x in layer.texts], length, placement, style.size, style.outline,
                                 result.lines if style_in.enabled else [], story, faces, around)
        ass_text = text_mod.add_to_ass(ass_text or to_ass([], style), texts)
    watermark, mark = None, None
    row, profile = brand or (None, None)
    if profile is not None and profile.watermark.enabled:  # the brand logo, clear of everything above
        blockers = title_mod.obstacles(placement, style.size, style.outline,
                                       result.lines if style_in.enabled else [], story, length)
        blockers += emoji_block
        if layout is not None:
            blockers.append(title_mod.Obstacle(layout.box, "opening title"))
        blockers += [title_mod.Obstacle(ly.box, "a text") for _at, _kind, ly in texts]
        watermark, mark = brand_mod.watermark_for(settings, row, profile, blockers,
                                                  faces_in_output(plan, samples, None))
    return {"plan": plan, "placement": placement, "result": result, "story": story, "ass": ass_text,
            "edited_words": edited_words,
            "style_in": style_in, "nearby": nearby, "title": layout, "logo": logo, "watermark": watermark,
            "texts": text_mod.summary(texts),
            "mark": mark, "emoji": emoji}


def title_still(settings, s: Session, project_id: int, clip_id: int, spec: dict, at: float, dest: Path,
                width: int = 540) -> dict:
    """One frame of the Short at clip time `at`, with captions and the given (unsaved) title, as a PNG.

    Built by the same compositor and caption renderer as the Short itself, so it shows what the
    render will show. No AI.
    """
    import cv2

    project, clip = s.get(Project, project_id), s.get(Clip, clip_id)
    if project is None or clip is None or clip.project_id != project_id:
        raise MediaError("Clip not found")
    options = ProjectOptions(**normalise_options(project.options))
    [c] = [r for r in _clip_rows(s, project_id) if r["id"] == clip_id]
    c["title"] = spec
    media = dict(project.media or {})
    source = Path(project.source_path) if project.source_path else None
    proxy = Path(project.proxy_path) if project.proxy_path else None
    if source and source.is_file() and media.get("width") and media.get("height"):
        video, W, H = source, int(media["width"]), int(media["height"])
    elif proxy and proxy.is_file():
        info = probe_media(settings, proxy)
        video, W, H = proxy, int(info["width"]), int(info["height"])
    else:
        raise MediaError("Neither the original video nor its preview copy is available")
    segments = c["segments"]
    if not segments:
        raise MediaError("This clip has no cut yet")
    at = min(max(0.0, at), max(0.0, c["duration"] - 0.05))
    o = _overlays(settings, project_id, c, _words(s, project_id), options, W, H, _credit(project),
                  brand_mod.profile_for(s, options))
    acc, src_t = 0.0, float(segments[0][0])
    for a, b in segments:  # clip time back to the video's clock
        if at <= acc + (b - a):
            src_t = a + (at - acc)
            break
        acc += b - a
    size, scale = decode_size(W, H, width)
    frame = next(iter(read_frames(settings, video, src_t, src_t + 0.2, 10.0, size)), None)
    if frame is None:
        raise MediaError("Could not read a frame from the video")
    draw = brand_mod.with_watermark(title_mod.with_logo(drawer(o["plan"], width, scale), o["title"], o["logo"], width),
                                    o["watermark"], o["mark"], width)
    draw = emoji_mod.with_emoji(draw, o["emoji"]["picks"], o["emoji"]["images"], o["emoji"]["y"], width)
    dest.parent.mkdir(parents=True, exist_ok=True)
    plain = dest.with_name(dest.stem + "_plain.png")
    ok, buf = cv2.imencode(".png", draw(frame, at))
    if not ok:
        raise MediaError("Could not draw the frame")
    plain.write_bytes(buf.tobytes())
    ass = dest.with_suffix(".ass")
    cmd = [settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-loop", "1", "-framerate", "25",
           "-i", str(plain)]
    if o["ass"]:
        ass.write_text(o["ass"], encoding="utf-8")
        look = (f"setpts=PTS+{at:.3f}/TB,ass={_filter_path(ass)}:fontsdir={_filter_path(settings.fonts_dir)}")
        cmd += ["-vf", look]
    try:
        run(cmd + ["-frames:v", "1", str(dest)], timeout=60)
    finally:
        plain.unlink(missing_ok=True)
        ass.unlink(missing_ok=True)
    return {"title": o["title"].summary() if o["title"] else None, "at": round(at, 2)}


def _credit(project: Project) -> str | None:
    """Who to credit on screen and in the description: anyone's video but the owner's own."""
    if project.rights_status == "own":
        return None
    return project.creator or (project.source_meta or {}).get("creator")


KEPT_CAPTION_KEYS = ("chosen_key_words", "translation")  # set by the owner or a consented job, not by captioning


def _clip_rows(s: Session, project_id: int) -> list[dict]:
    return [
        {"id": c.id, "rank": c.rank or 0, "part": c.part or 1, "parts": c.parts or 1, "review": c.review,
         "segments": [tuple(seg) for seg in (c.segments or [])], "duration": float(c.duration or 0),
         "music": dict(c.music) if c.music else None, "framing": dict(c.framing) if c.framing else None,
         "story": dict(c.story) if c.story else None,
         "title": dict(c.title_overlay) if c.title_overlay else None,
         # 11.3: the owner's key words and a stored translation (kept when the captions are made again)
         "key_words": list((c.captions or {}).get("chosen_key_words") or []),
         "translation": (c.captions or {}).get("translation"),
         # 11.5: the owner's edit layer (word fixes are applied when the captions are built)
         "edits": dict(c.edits) if c.edits else None}
        for c in s.scalars(select(Clip).where(Clip.project_id == project_id).order_by(Clip.rank, Clip.part, Clip.id)).all()
    ]


def _words(s: Session, project_id: int) -> list[dict]:
    rows = s.scalars(
        select(TranscriptSegment).where(TranscriptSegment.project_id == project_id)
        .order_by(TranscriptSegment.start, TranscriptSegment.id)
    ).all()
    return [w for r in rows for w in (r.words or []) if w.get("w")]


def _captions(ctx: StageContext) -> dict:
    """Build captions for each clip, mix in its music, and render the framed vertical preview. No AI.

    With `clip_ids` in the job's parameters only those clips are rendered again.
    """
    only = {int(i) for i in (ctx.params.get("clip_ids") or [])}
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        options = ProjectOptions(**normalise_options(project.options))
        clips = _clip_rows(s, ctx.project_id)
        words = _words(s, ctx.project_id)
        missed = ((project.analysis or {}).get("transcript") or {}).get("unworded") or []
        tracks = {t.id: t for t in load_track_infos(s)}
        credit = _credit(project)
    src = _render_source(ctx)
    out_dir = _clip_dir(ctx.settings, ctx.project_id)
    out_dir.mkdir(parents=True, exist_ok=True)

    todo = [c for c in clips if not only or c["id"] in only]
    for n, c in enumerate(todo):
        ctx.report(n / max(len(todo), 1), f"Rendering clip {n + 1} of {len(todo)}")
        if not c["segments"] or c["duration"] < 1.0:
            continue
        dest = out_dir / f"clip_{c['rank']:02d}_part{c['part']}_vertical.mp4"
        done = _render_clip(ctx, c, words, tracks, options, src, dest, final=False, credit=credit,
                            unworded=missed)
        result, placement = done["result"], done["placement"]
        with ctx.session() as s:
            clip = s.get(Clip, c["id"])
            if clip is not None:
                clip.vertical = str(dest)
                clip.music = done["music"]
                kept = {k: v for k, v in (clip.captions or {}).items() if k in KEPT_CAPTION_KEYS}
                clip.captions = {**kept, **result.report(), "lines": result.lines, "style": done["style"].model_dump(),
                                 "position": placement["caption_position"], "moved": placement["caption_note"],
                                 "face_share": placement["caption_face_share"], "label": placement["label"],
                                 "tag": placement["tag"], "title": done.get("title"), "texts": done.get("texts") or [],
                                 "edited_words": done.get("edited_words") or [], "emoji": done.get("emoji")}
                s.commit()

    with ctx.session() as s:  # the summary covers every clip, not just the ones rendered this time
        done = [c for c in s.scalars(select(Clip).where(Clip.project_id == ctx.project_id)).all() if c.vertical]
        made = len(done)
        passed = sum(1 for c in done if (c.captions or {}).get("passed"))
        flagged = sum(len((c.captions or {}).get("flagged_words") or []) for c in done)
        summary = {"made": made, "passed": passed, "flagged_words": flagged,
                   "preset": options.caption_style.preset, "enabled": options.caption_style.enabled}
        project = s.get(Project, ctx.project_id)
        project.analysis = {**(project.analysis or {}), "captions": summary}
        s.commit()
    ctx.publish_project()
    message = f"{len(todo)} clip(s) rendered"
    if made - passed:
        message += f", {made - passed} with a caption check to look at"
    if flagged:
        message += f", {flagged} word(s) the speech model was unsure of"
    ctx.report(1.0, message)
    return summary


TARGET_LUFS = -14.0  # YouTube plays Shorts back at about this loudness
MAX_BOOST_DB = 15.0
PEAK_CEILING = 10 ** (-2.0 / 20)  # peak ceiling after the gain; leaves room for AAC to stay under -1 dBTP
MAX_TRUE_PEAK = -1.0  # dBTP in the delivered file
FINAL_TOLERANCE_LU = 1.0


def _safe_name(text: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in " -_" else " " for ch in text).strip()
    return "_".join(cleaned.split())[:60] or "clip"


def _write_text(ctx: StageContext) -> dict:
    """Write each Short's title, description, hashtags and pinned comment. One AI request for all of them.

    The final render writes text only for clips that have none; "Write again" (`force`) rewrites the
    named clips, including text the owner edited. Without an AI, plain text is made from the clip.
    """
    wanted = {int(i) for i in (ctx.params.get("clip_ids") or [])}
    force = bool(ctx.params.get("force"))
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        rows = [c for c in s.scalars(select(Clip).where(Clip.project_id == ctx.project_id)
                                     .order_by(Clip.rank, Clip.part, Clip.id)).all()
                if (c.id in wanted if wanted else c.review == "approved")]
        rows = [c for c in rows if force or not c.meta]
        moments = {m.id: m for m in s.scalars(select(Moment).where(Moment.project_id == ctx.project_id)).all()}
        meta = project.source_meta or {}
        source = md.Source(
            title=project.title, original_title=meta.get("title"), creator=project.creator,
            channel=meta.get("creator"), platform=project.source_kind, url=project.source_url,
            rights_status=project.rights_status, language=((project.analysis or {}).get("transcript") or {}).get("language"),
            required_hashtags=list((project.options or {}).get("required_hashtags") or []),
            channel_url=meta.get("creator_url"),
            tone=(brand_mod.profile_for(s, ProjectOptions(**normalise_options(project.options)))[1]
                  or brand_mod.Profile(name="-")).title_tone or None,
        )
        clips = [
            md.ClipText(
                id=c.id, category=c.category, reason=(moments.get(c.moment_id).reason if moments.get(c.moment_id) else None),
                said=" ".join(ln["text"] for ln in (c.captions or {}).get("lines") or []) or " ".join(
                    w.text for w in clip_words(_words(s, ctx.project_id), [list(x) for x in c.segments or []])),
                duration=float(c.duration or 0), part=c.part or 1, parts=c.parts or 1,
            )
            for c in rows
        ]
        credits = {c.id: (c.music or {}).get("credit") if (c.music or {}).get("used") else None for c in rows}
    if not clips:
        ctx.report(1.0, "Every clip already has its text")
        return {"written": 0}
    ctx.report(0.1, f"Writing titles and descriptions for {len(clips)} clip(s)")
    try:
        reasoner = make_reasoner(ctx.settings)
    except AIError:
        reasoner = None
    written = md.write(reasoner, clips, source, credits, check=ctx.check)
    with ctx.session() as s:
        for cid, w in written.items():
            clip = s.get(Clip, cid)
            if clip is not None:
                chosen = (clip.suggestions or {}).get("chosen_title")
                if chosen:  # the owner picked this title from "Suggest hooks"
                    w.title = md.clean_title(chosen, clip.part or 1, clip.parts or 1)
                clip.meta = {"title": w.title, "description": w.description, "hashtags": w.hashtags,
                             "pinned_comment": w.pinned_comment, "by": w.by, "notes": w.notes,
                             "written_at": iso(utcnow()), "edited": False}
        s.commit()
    ctx.publish_project()
    plain = sum(1 for w in written.values() if w.by == "plain")
    ctx.report(1.0, f"Text written for {len(written)} clip(s)" + (f", {plain} without the AI" if plain else ""))
    return {"written": len(written), "plain": plain, "usage": getattr(reasoner, "last_usage", None)}


def smart_inputs(s: Session, settings, project: Project) -> tuple[list[Word], Context, DurationSettings]:
    """The transcript words, the Smart Duration context and the project's length settings, as the cut uses them."""
    rows = s.scalars(select(TranscriptSegment).where(TranscriptSegment.project_id == project.id)
                     .order_by(TranscriptSegment.start, TranscriptSegment.id)).all()
    words = sorted(
        (Word(float(w["s"]), float(w["e"]), str(w["w"]), line_end=k == len(line) - 1)
         for r in rows for line in [[w for w in (r.words or []) if w.get("w")]] for k, w in enumerate(line)),
        key=lambda w: (w.s, w.e),
    )
    folder = settings.project_dir(project.id)

    def load(name: str) -> dict:
        path = folder / name
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    audio, video = load("audio_signals.json"), load("video_signals.json")
    context = Context(
        words=words,
        silences=[(float(a), float(b)) for a, b in audio.get("silences") or []],
        cuts=[float(t) for t in video.get("cuts") or []],
        events=[float(e["t"]) for e in audio.get("events") or []],
        duration=float((project.media or {}).get("duration") or audio.get("duration") or 0),
    )
    st = ProjectOptions(**normalise_options(project.options)).duration_settings()
    return words, context, st


def _names_known(project: Project) -> str:
    """Text besides the clip's own words that a title may take names from (see hooks.clickbait_problems)."""
    meta = project.source_meta or {}
    return " ".join(str(x) for x in (project.title, meta.get("title"), meta.get("creator"), meta.get("uploader"),
                                     project.creator) if x)


def _suggest_hooks(ctx: StageContext) -> dict:
    """"Suggest hooks" for the named clips: one AI request for all of them. Only stores suggestions;
    the owner chooses what to use. Edges are placed by Smart Duration, never taken from the AI as they are."""
    wanted = [int(i) for i in (ctx.params.get("clip_ids") or [])]
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        rows = [c for c in s.scalars(select(Clip).where(Clip.project_id == ctx.project_id, Clip.id.in_(wanted)))]
        moments = {m.id: m for m in s.scalars(select(Moment).where(Moment.project_id == ctx.project_id))}
        words, context, st = smart_inputs(s, ctx.settings, project)
        language = ((project.analysis or {}).get("transcript") or {}).get("language")
        clips, peaks = [], {}
        for c in rows:
            if c.start is None or c.end is None:
                continue
            m = moments.get(c.moment_id)
            said = " ".join(ln["text"] for ln in (c.captions or {}).get("lines") or []) or " ".join(
                w.t for a, b in (c.segments or [[c.start, c.end]]) for w in words if a <= w.s <= b)
            clips.append(hooks_mod.HookClip(
                id=c.id, category=c.category, reason=m.reason if m else None, said=said,
                duration=float(c.duration or (c.end - c.start)), words=hooks_mod.number_words(words, c.start, c.end),
                clip_start=c.start, clip_end=c.end, known=_names_known(project)))
            if m is not None:
                peaks[c.id] = m.peak
    if not clips:
        ctx.report(1.0, "No clips to suggest for")
        return {"suggested": 0}
    ctx.report(0.1, f"Asking the AI for hooks for {len(clips)} clip(s)")
    reasoner = make_reasoner(ctx.settings)  # an AIError fails the job: there is nothing to suggest without an AI
    out = hooks_mod.suggest(reasoner, clips, language, context=context, st=st, peaks=peaks, check=ctx.check)
    with ctx.session() as s:
        for cid, sug in out.items():
            clip = s.get(Clip, cid)
            if clip is not None:
                clip.suggestions = {**sug, "made_at": iso(utcnow())}
        s.commit()
    ctx.publish_project()
    ctx.report(1.0, f"Suggestions for {len(out)} clip(s)")
    return {"suggested": len(out)}


def _director(ctx: StageContext) -> dict:
    """Agent Studio's Director: one AI request for one clip, or for a new Short (no clip yet). Stores a proposal."""
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        new = ctx.params.get("clip_id") is None
        clip = None if new else s.get(Clip, int(ctx.params["clip_id"]))
        if not new and (clip is None or clip.project_id != ctx.project_id):
            raise MediaError("The clip is gone; choose another one")
        if (refusal := publish_refusal(publish_status(project))) is not None:  # checked again, as for uploads
            raise MediaError(refusal)
        rows = s.scalars(select(TranscriptSegment).where(TranscriptSegment.project_id == project.id)
                         .order_by(TranscriptSegment.start, TranscriptSegment.id)).all()
        events = ctx.settings.project_dir(project.id) / "audio_signals.json"
        signals = json.loads(events.read_text(encoding="utf-8")) if events.is_file() else {}
        material = director_mod.Material(
            title=project.title or "", total=float((project.media or {}).get("duration") or 0) or None,
            words=_words(s, project.id), lines=[(float(r.start), float(r.end), r.text or "") for r in rows],
            moments=[{"start": m.start, "end": m.end, "category": m.category, "reason": m.reason, "visual": m.visual}
                     for m in s.scalars(select(Moment).where(Moment.project_id == project.id).order_by(Moment.rank))],
            events=[float(e["t"]) for e in signals.get("events") or []])
        tl = timeline_mod.Timeline() if new else timeline_mod.current(clip.timeline, clip.segments, clip.edits)
        style = ProjectOptions(**normalise_options(project.options)).caption_style.model_dump()
    ctx.report(0.1, "The Director is planning the edit")
    plan = director_mod.plan(make_reasoner(ctx.settings), str(ctx.params.get("instruction") or ""),
                             ctx.params.get("preset"), material, tl, style, check=ctx.check)
    n = len(plan["pieces"])
    ctx.report(1.0, f"Plan ready: {n} piece(s), {plan['duration']:.1f} s" if plan["ok"]
               else "The plan cannot be applied; see why")
    return plan


class StudioStopped(MediaError):
    """An Agent Studio run that cannot go on; trying the same step again would end the same way."""
    no_retry = True


def _studio_check(ctx: StageContext) -> dict:
    """The Analysis agent of a run: what is already known about the video is used again, never measured twice."""
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        if (refusal := publish_refusal(publish_status(project))) is not None:
            raise StudioStopped(refusal)
        count = {t: len(s.scalars(select(t.id).where(t.project_id == project.id)).all()) for t in (TranscriptSegment, Moment)}
        proxy = project.proxy_path
    if not any(count.values()):
        raise StudioStopped("The Director needs the video's transcript or its moments. Analyse the video first.")
    if not proxy or not Path(proxy).is_file():
        raise StudioStopped("The preview copy is missing; prepare the video again")
    ctx.report(1.0, f"Already analysed: {count[TranscriptSegment]} spoken line(s), {count[Moment]} moment(s)")
    return {"lines": count[TranscriptSegment], "moments": count[Moment]}


def _studio_new_clip(ctx: StageContext) -> dict:
    """Make a new Short from the plan. No existing clip is changed. No AI."""
    plan = ctx.results["director"]
    if not plan["ok"]:
        raise StudioStopped("The plan cannot be used: " + "; ".join(r["reason"] for r in plan["refused"]))
    if plan["problems"]:  # only the owner may cut through a word
        raise StudioStopped("The plan cuts through a word, so no Short was made. " + " ".join(plan["problems"]))
    with ctx.session() as s:
        made = next((c for c in studio_clips(s, ctx.project_id)
                     if ((c.report or {}).get("studio") or {}).get("job_id") == ctx.job_id), None)
        if made is None:  # else: the app stopped right after making it
            doc = plan["timeline"]
            segs = timeline_mod.segments(timeline_mod.Timeline(**doc))
            start, end, length = min(a for a, _ in segs), max(b for _, b in segs), edits_mod.length(segs)
            layer, segs = timeline_mod.to_layer(doc, None, {"start": start, "end": end, "segments": segs, "duration": length})
            valid, report = director_mod.short_report(segs, _words(s, ctx.project_id), plan.get("target_seconds") or 0,
                                                      {"job_id": ctx.job_id, "instruction": plan["instruction"]})
            rank = max([STUDIO_RANK, *(c.rank for c in studio_clips(s, ctx.project_id))]) + 1
            made = Clip(project_id=ctx.project_id, status="cut", rank=rank, part=1, parts=1, start=start, end=end,
                        segments=segs, duration=length, valid=valid, report=report, review="pending", overridden=False,
                        edits=layer)
            s.add(made)
            s.flush()
            rev = ClipRevision(clip_id=made.id, kind="timeline", segments=segs, note="director: a new Short",
                               edits={**layer, "doc": doc, "ops": plan["ops"], "by": "director"})
            s.add(rev)
            s.flush()
            made.timeline = timeline_mod.pushed(None, doc, rev.id)
        job = s.get(Job, ctx.job_id)
        job.params = {**(job.params or {}), "clip_id": made.id}
        s.commit()
        clip_id, pieces, length = made.id, len(plan["pieces"]), made.duration
    ctx.publish_project()
    ctx.report(1.0, f"New Short: {pieces} piece(s), {length:.1f} s")
    return {"clip_id": clip_id}


def _in_run(fn):
    """A stage as one step of an Agent Studio run: it works on the run's own Short, and what it used is measured."""
    def step(ctx: StageContext) -> dict:
        if "studio_clip" in ctx.results:
            ctx.params = {**ctx.params, "clip_ids": [ctx.results["studio_clip"]["clip_id"]]}
        with Measured() as m:
            result = fn(ctx)
        return {**(result or {}), "measured": m.result()}

    return step


def _studio_finished(s: Session, job: Job) -> None:
    """However a run ends, the project itself is as usable as before."""
    project = s.get(Project, job.project_id) if job.project_id else None
    if project is not None:
        project.status = "ready"
        project.status_detail = None if job.status != "failed" else f"The Agent Studio run stopped: {job.error}"


TRANSLATE_SCHEMA = {
    "type": "object",
    "properties": {"clips": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "integer"}, "lines": {"type": "array", "items": {"type": "string"}}},
        "required": ["id", "lines"]}}},
    "required": ["clips"],
}


def translate_task(language: str, clips: list[tuple[int, list[str]]]) -> str:
    blocks = "\n\n".join(f"Clip {cid}:\n" + "\n".join(f"{n + 1}. {t}" for n, t in enumerate(lines))
                         for cid, lines in clips)
    return f"""Translate the caption lines of these YouTube Shorts into {language}.
Translate each numbered line on its own, so it can be shown at the same time as the original line. Keep the
meaning and the speaker's register (slang stays slang). Do not add, explain, censor or drop anything; no emoji,
no links. Give exactly as many lines as each clip has, in the same order.

{blocks}

Return JSON: one entry per clip with its id and its translated lines."""


def _translate(ctx: StageContext) -> dict:
    """Translate the named clips' caption lines, one AI request for all of them. Asked only by the owner,
    with consent. The original captions are kept; a clip whose answer does not fit keeps only them."""
    language = str(ctx.params["language"])
    wanted = {int(i) for i in ctx.params.get("clip_ids") or []}
    with ctx.session() as s:
        rows = [c for c in s.scalars(select(Clip).where(Clip.project_id == ctx.project_id))
                if (not wanted or c.id in wanted) and (c.captions or {}).get("lines")]
        clips = [(c.id, [ln["text"] for ln in c.captions["lines"]],
                  [(ln["start"], ln["end"]) for ln in c.captions["lines"]]) for c in rows]
    if not clips:
        ctx.report(1.0, "No captions to translate")
        return {"translated": 0}
    ctx.report(0.1, f"Asking the AI to translate {len(clips)} clip(s) into {language}")
    reasoner = make_reasoner(ctx.settings)
    reply = reasoner.ask_json(translate_task(language, [(cid, lines) for cid, lines, _t in clips]),
                              TRANSLATE_SCHEMA, check=ctx.check)
    answers = {int(a["id"]): a for a in reply.get("clips") or [] if isinstance(a, dict) and "id" in a}
    done, skipped = 0, []
    with ctx.session() as s:
        for cid, lines, times in clips:
            got = [hooks_mod.no_links(str(x), 300) for x in (answers.get(cid) or {}).get("lines") or []]
            clip = s.get(Clip, cid)
            if clip is None:
                continue
            if len(got) != len(lines) or not all(got):
                skipped.append(cid)
                continue
            clip.captions = {**clip.captions, "translation": {
                "language": language, "by": getattr(reasoner, "name", "ai"), "at": iso(utcnow()),
                "lines": [{"start": a, "end": b, "text": t} for (a, b), t in zip(times, got)],
                "original": lines}}
            done += 1
        s.commit()
    ctx.publish_project()
    note = f"Translated {done} clip(s)" + (f"; {len(skipped)} kept their original captions (the answer did "
                                           "not match their lines)" if skipped else "")
    ctx.report(1.0, note)
    return {"translated": done, "skipped": skipped}


def explain_text(s: Session, window: str, metric: str) -> tuple[dict, str]:
    """What "Explain Performance" sends: built the same way for the preview and for the request."""
    model, _w = active_weights(s)
    recs = learning_mod.records(s, None, model)
    payload = learning_mod.explain_payload(recs, learning_mod.reports(recs, window, metric))
    return payload, learning_mod.explain_task(payload)


def _explain(ctx: StageContext) -> dict:
    """"Explain Performance": rebuild the text, check it is exactly what the owner agreed to send, ask once
    and keep the answer. Only reached through the consent check in the API."""
    p = ctx.params
    with ctx.session() as s:
        _payload, text = explain_text(s, p.get("window", "d7"), p.get("metric", "views"))
    if learning_mod.explain_hash(text) != p.get("hash"):
        raise RuntimeError("The figures changed after you agreed to send them; nothing was sent.")
    ctx.report(0.1, "Asking the AI to describe the patterns")
    reasoner = make_reasoner(ctx.settings)
    answer = reasoner.ask_json(text, learning_mod.EXPLAIN_SCHEMA, check=ctx.check)
    with ctx.session() as s:
        value = {**learning_mod.clean_explanation(answer), "by": getattr(reasoner, "name", "ai"),
                 "made_at": iso(utcnow()), "hash": p.get("hash"), "window": p.get("window", "d7"),
                 "metric": p.get("metric", "views"), "sent": text}
        row = s.get(Setting, learning_mod.EXPLANATION_KEY)
        if row is None:
            s.add(Setting(key=learning_mod.EXPLANATION_KEY, value=value))
        else:
            row.value = value
        s.commit()
    ctx.report(1.0, "Explanation ready")
    return {"patterns": len(value["patterns"])}


YOUTUBE_DEFAULTS_KEY = "youtube_defaults"
YOUTUBE_DEFAULTS = {"category_id": "20", "made_for_kids": False}


def youtube_defaults(s: Session) -> dict:
    row = s.get(Setting, YOUTUBE_DEFAULTS_KEY)
    return {**YOUTUBE_DEFAULTS, **(row.value if row and isinstance(row.value, dict) else {})}


def _upload(ctx: StageContext) -> dict:
    """Upload the named clips to the owner's channel as private videos. Never public: that is a separate,
    confirmed step. The rights and the clip are checked again here, right before anything is sent."""
    ids = [int(i) for i in (ctx.params.get("clip_ids") or [])]
    override = bool(ctx.params.get("override"))
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        rights = publish_status(project)  # expired, invalid, pending or refused permission blocks the upload
        defaults = youtube_defaults(s)
        language = (((project.analysis or {}).get("transcript") or {}).get("language") or "").split("-")[0] or None
    http = yt.make_http()
    done = 0
    try:
        for n, clip_id in enumerate(ids):
            with ctx.session() as s:
                clip = s.get(Clip, clip_id)
                if clip is None or clip.project_id != ctx.project_id:
                    continue
                if (clip.youtube or {}).get("video_id"):
                    continue  # already on the channel: never upload the same Short twice
                why = yt.publish_blocker(rights, clip, override)
                if why:
                    raise yt.Refused(why)
                file = Path(clip.final["file"])
                planned = (clip.youtube or {}).get("publish_at")
                publish_at = None
                if planned:
                    at = schedule_mod._parse(planned)
                    if at <= utcnow() + timedelta(minutes=5):
                        raise yt.Refused("Its publish time has passed; schedule it again.")
                    publish_at = schedule_mod.to_api(at)
                body = yt.video_body(clip.meta, defaults["category_id"], defaults["made_for_kids"], publish_at,
                                     language=language)
                session_url = (clip.youtube or {}).get("session")

            def keep_session(url: str, clip_id: int = clip_id) -> None:
                with ctx.session() as s2:
                    c = s2.get(Clip, clip_id)
                    c.youtube = {**(c.youtube or {}), "session": url, "state": "uploading"}
                    s2.commit()

            def tick(f: float, n: int = n) -> None:
                ctx.report((n + f) / len(ids), f"Uploading Short {n + 1} of {len(ids)}: {f:.0%}")

            tick(0.0)
            video = yt.upload(ctx.settings, http, file, body, session=session_url, on_session=keep_session,
                              on_progress=tick, check=ctx.check)
            token = yt.load_token(ctx.settings) or {}
            kept = (video.get("status") or {}).get("publishAt")
            with ctx.session() as s:
                clip = s.get(Clip, clip_id)
                planned = (clip.youtube or {}).get("publish_at")
                schedule_note = None
                if planned and not kept:
                    schedule_note = ("YouTube did not keep the publish time, so this Short stays private. Videos from "
                                     "a Google Cloud project YouTube has not audited stay private; publish it in "
                                     "YouTube Studio, or apply for the audit.")
                clip.youtube = {
                    "publish_at": planned if kept or not planned else None, "planned_publish_at": planned,
                    "schedule_note": schedule_note, "scheduled_by": (clip.youtube or {}).get("scheduled_by"),
                    "video_id": video["id"], "url": yt.shorts_url(video["id"]), "studio_url": yt.studio_url(video["id"]),
                    "privacy": (video.get("status") or {}).get("privacyStatus", "private"),
                    "upload_status": (video.get("status") or {}).get("uploadStatus"),
                    "channel": (token.get("channel") or {}).get("title"), "title": body["snippet"]["title"],
                    "description_sent": (clip.meta or {}).get("description"),
                    "uploaded_at": iso(utcnow()), "uploaded_anyway": bool(override and not (clip.final.get("qc") or {}).get("passed", True)),
                    "state": "uploaded",
                }
                s.commit()
            done += 1
            ctx.publish_project()
    finally:
        http.close()
    ctx.report(1.0, f"{done} Short(s) uploaded as private")
    return {"uploaded": done}


def loudness_verdict(loud: dict) -> tuple[bool, str] | None:
    """Whether the final loudness is right, and how to say so."""
    if loud.get("lufs") is None:
        return None
    # quieter than the target is accepted when it is the peak limit that held it back (a very loud,
    # dense mix) or the boost limit (a very quiet one); YouTube turns loud Shorts down, never quiet ones up
    boosted_most = (loud.get("gain_db") or 0) >= MAX_BOOST_DB
    held_back = (loud.get("ceiling_db") or 0) < 20 * math.log10(PEAK_CEILING) - 0.01 or boosted_most
    within = abs(loud["lufs"] - TARGET_LUFS) <= FINAL_TOLERANCE_LU
    good = within or (held_back and loud["lufs"] < TARGET_LUFS)
    detail = f"{loud['lufs']:.1f} LUFS (target {TARGET_LUFS:.0f})"
    if good and not within:
        detail += (f", the most it may be raised is {MAX_BOOST_DB:.0f} dB" if boosted_most
                   else ", held back to keep the peaks under the limit")
    return good, detail


def check_final(settings, dest: Path, c: dict, extra: dict, done: dict, src: tuple, rights: str,
                others: list[list[str]]) -> tuple[dict, dict, dict]:
    """Probe, measure and check a rendered Short. Returns (probe facts, loudness, quality report)."""
    video, _W, _H, _fps, media = src
    info = probe_media(settings, dest)
    after = measure_loudness(settings, dest, [], whole_file=True) if info.get("has_audio") else None
    loud = {**(done["loudness"] or {}), "lufs": (after or {}).get("lufs"), "true_peak": (after or {}).get("true_peak")}
    scan = qc.scan_file(settings, dest, float(info.get("duration") or c["duration"]), bool(info.get("has_audio")))
    gap = None
    if info.get("has_audio") and done["has_audio"]:
        gap = qc.music_gap(settings, dest, video, c["segments"], done["speech"], done["gain"] or 0.0,
                           done["channels"])
    quality = qc.run_checks(
        info=info, scan=scan, clip_duration=c["duration"], out_size=(OUT_W, OUT_H), loudness=loud,
        loudness_ok=loudness_verdict(loud), music_used=done["music_used"], gap=gap,
        expect_sound=done["has_audio"] or done["music_used"] or done.get("voice_used", False),
        captions=extra["captions"], report=extra["report"],
        valid=extra["valid"], overridden=extra["overridden"], others=others, rights_status=rights,
        speech=sorted((done.get("speech") or []) + (done.get("narration") or [])), story=done.get("story"),
    )
    if gap is not None:
        quality["music_gap"] = gap
    return info, loud, quality


def _final(ctx: StageContext) -> dict:
    """Render each chosen clip as a finished 1080x1920 Short with captions, music and levelled loudness. No AI.

    `clip_ids` in the job's parameters names the clips; without it every approved clip is rendered.
    """
    wanted = {int(i) for i in (ctx.params.get("clip_ids") or [])}
    with ctx.session() as s:
        project = s.get(Project, ctx.project_id)
        options = ProjectOptions(**normalise_options(project.options))
        title = project.title or f"project_{ctx.project_id}"
        rights = project.rights_status
        credit = _credit(project)
        all_rows = {c.id: c for c in s.scalars(select(Clip).where(Clip.project_id == ctx.project_id)).all()}
        extra = {i: {"captions": dict(r.captions) if r.captions else None, "report": dict(r.report or {}),
                     "valid": bool(r.valid), "overridden": bool(r.overridden), "moment_id": r.moment_id}
                 for i, r in all_rows.items()}
        clips = [c for c in _clip_rows(s, ctx.project_id)
                 if (c["id"] in wanted if wanted else c["review"] == "approved")]
        needed = original_needed(project)
        words = _words(s, ctx.project_id)
        missed = ((project.analysis or {}).get("transcript") or {}).get("unworded") or []
        tracks = {t.id: t for t in load_track_infos(s)}
    if not clips:
        raise MediaError("No clips to render: approve at least one clip first.")
    if needed:  # checked in the API too; never a finished Short made from the 360p copy
        raise IngestRefused(needed, "original", hint=False)
    src = _render_source(ctx)
    out_dir = ctx.settings.project_dir(ctx.project_id) / "final"
    out_dir.mkdir(parents=True, exist_ok=True)
    encoder = "h264_qsv" if hardware_encoder(ctx.settings) else "libx264"

    made = 0
    for n, c in enumerate(clips):
        base = n / len(clips)

        def tick(f: float, base: float = base) -> None:
            ctx.report(base + f / len(clips), f"Rendering Short {n + 1} of {len(clips)}")

        tick(0.0)
        if not c["segments"] or c["duration"] < 1.0:
            continue
        name = f"{_safe_name(title)}_{c['rank']:02d}" + (f"_part{c['part']}of{c['parts']}" if c["parts"] > 1 else "")
        dest = out_dir / f"{name}.mp4"
        done = _render_clip(ctx, c, words, tracks, options, src, dest, final=True, on_progress=tick, credit=credit,
                            unworded=missed)
        ctx.report(base + 0.95 / len(clips), f"Checking Short {n + 1} of {len(clips)}")
        others = [qc.words_of(e["captions"]) for i, e in extra.items()
                  if i != c["id"] and (e["moment_id"] is None or e["moment_id"] != extra[c["id"]]["moment_id"])]
        info, loud, quality = check_final(ctx.settings, dest, c, extra[c["id"]], done, src, rights, others)
        record = {
            "file": str(dest), "name": dest.name, "size_bytes": dest.stat().st_size, "width": info["width"],
            "height": info["height"], "fps": done["fps"], "duration": info.get("duration"), "encoder": encoder,
            "video_codec": info["video_codec"], "audio_codec": info["audio_codec"], "loudness": loud,
            "layout": done["plan"].layout, "caption_position": done["placement"]["caption_position"],
            "label": done["placement"]["label"], "tag": done["placement"]["tag"], "qc": quality,
            "checks": [{"name": x["label"], "ok": x["status"] != "fail", "status": x["status"], "detail": x["detail"]}
                       for x in quality["checks"]],
            "passed": quality["passed"], "score": quality["score"],
            "rights_status": rights, "rendered_at": iso(utcnow()), "story": done.get("story"),
            "title": done.get("title"), "watermark": done.get("watermark"), "texts": done.get("texts") or [],
        }
        made += 1
        with ctx.session() as s:
            clip = s.get(Clip, c["id"])
            if clip is not None:
                clip.final = record
                clip.status = "rendered"
                clip.exported = None  # an earlier export is of the previous render
                s.commit()
        ctx.publish_project()

    with ctx.session() as s:
        finals = [c.final for c in s.scalars(select(Clip).where(Clip.project_id == ctx.project_id)).all() if c.final]
        summary = {"made": len(finals), "passed": sum(1 for f in finals if f.get("passed")), "encoder": encoder,
                   "folder": str(out_dir)}
        project = s.get(Project, ctx.project_id)
        project.analysis = {**(project.analysis or {}), "final": summary}
        s.commit()
    ctx.publish_project()
    ctx.report(1.0, f"{made} Short(s) rendered at 1080x1920")
    return summary


def reselect(s: Session, project: Project) -> None:
    """Re-rank and re-mark a project's moments after its settings or the weights change. No AI call."""
    rows = list(s.scalars(select(Moment).where(Moment.project_id == project.id)).all())
    pick_selected(rows, project.options or {})
    summary = dict((project.analysis or {}).get("moments") or {})
    if summary:
        summary.update(found=len(rows), selected=sum(r.selected for r in rows))
        project.analysis = {**(project.analysis or {}), "moments": summary}


def reset_analysis(s: Session, settings, project: Project) -> None:
    """Forget a previous analysis so it can be run again from scratch."""
    s.execute(delete(TranscriptSegment).where(TranscriptSegment.project_id == project.id))
    s.execute(delete(Moment).where(Moment.project_id == project.id))
    clear_clips(s, settings, project.id)
    project.analysis = None
    for name in ("audio_signals.json", "video_signals.json"):
        (settings.project_dir(project.id) / name).unlink(missing_ok=True)


def _ingest_finished(s: Session, job: Job) -> None:
    project = s.get(Project, job.project_id) if job.project_id else None
    if project is None:
        return
    if job.status == "done":
        project.status = "ready"
        project.status_detail = None
    elif job.status == "failed":
        failed_stage = next((st.name for st in job.stages if st.status == "failed"), None)
        if failed_stage == "moments":
            # The video is prepared and analysed; only the AI pick is missing.
            project.status = "ready"
            project.status_detail = (
                f"Moments were not picked: {job.error}. The video, timeline and transcript are ready. "
                "Use Retry to try again."
            )
        elif failed_stage == "clips":
            project.status = "ready"
            project.status_detail = (
                f"Clips were not cut: {job.error}. The picked moments are still there. Use Retry to try again."
            )
        elif failed_stage in ("captions", "music", "framing"):
            project.status = "ready"
            project.status_detail = (
                f"The previews were not finished: {job.error}. The clips are cut and can be reviewed. "
                "Use Retry to try again."
            )
        elif failed_stage == "final":
            project.status = "ready"
            project.status_detail = f"The final Shorts were not rendered: {job.error}. Use Retry to try again."
        elif failed_stage == "upload":
            project.status = "ready"
            project.status_detail = f"Not uploaded to YouTube: {job.error}"
        elif failed_stage == "text":
            project.status = "ready"
            project.status_detail = f"The titles and descriptions were not written: {job.error}. Use Retry to try again."
        else:
            project.status = "failed"
            project.status_detail = job.error
    elif job.status == "cancelled":
        project.status = "failed"
        project.status_detail = "Cancelled. Use Resume to continue from where it stopped."


def _ingest_retried(s: Session, job: Job) -> None:
    project = s.get(Project, job.project_id) if job.project_id else None
    if project is not None:
        project.status = "processing"
        project.status_detail = None


_PREPARE = [
    StageDef("probe", "Read video information", _probe),
    StageDef("thumbnail", "Create poster frame", _thumbnail),
    StageDef("proxy", "Make preview copy", _proxy),
    StageDef("audio", "Extract audio", _audio),
]

_ANALYSE = [
    StageDef("audio_signals", "Analyse sound", _audio_signals),
    StageDef("video_signals", "Analyse picture", _video_signals),
    StageDef("transcript", "Transcribe speech", _transcript),
]

_MUSIC = [
    StageDef("music", "Choose music", _music),
]

_FRAME = [
    StageDef("framing", "Frame the shot", _framing),
]

# Rendering is where the framing, captions and music are laid on the clip, so it is one stage.
_CAPTION = [
    StageDef("captions", "Render previews with captions and music", _captions),
]

_CUT = [
    StageDef("clips", "Cut the clips", _clips),
    *_MUSIC,
    *_FRAME,
    *_CAPTION,
]

_DETECT = [
    StageDef("moments", "Find the best moments", _moments),
    *_CUT,
]


# ---- selftest ---------------------------------------------------------------

_TEST_ASS = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: D,Arial,90,&H00FFFFFF,&H00000000,&H80000000,1,1,6,2,2,40,40,420,1

[Events]
Format: Layer, Start, End, Style, Text
Dialogue: 0,0:00:00.00,0:00:01.00,D,SELF {\\c&H00FFFF&}TEST{\\c&HFFFFFF&} OK
"""


def _check_tools(ctx: StageContext) -> dict:
    ffmpeg = tool_version(ctx.settings.ffmpeg)
    ffprobe = tool_version(ctx.settings.ffprobe)
    if not ffmpeg or not ffprobe:
        raise MediaError("FFmpeg or ffprobe is missing from tools\\ffmpeg")
    ctx.report(1.0, f"FFmpeg {ffmpeg}")
    return {"ffmpeg": ffmpeg, "ffprobe": ffprobe}


def _check_render(ctx: StageContext) -> dict:
    """Render one second of 1080x1920 H.264/AAC with a burned-in caption."""
    ctx.settings.tmp_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="selftest_", dir=ctx.settings.tmp_dir))
    try:
        (work / "cap.ass").write_text(_TEST_ASS, encoding="utf-8")
        ctx.report(0.2, "Rendering a test Short")
        # cwd is the work folder so the caption file needs no path escaping
        run(
            [ctx.settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30:d=1",
             "-f", "lavfi", "-i", "sine=f=440:d=1",
             "-vf", "crop=608:1080,scale=1080:1920,ass=cap.ass",
             "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", "-shortest", "out.mp4"],
            timeout=180, cwd=work,
        )
        ctx.report(0.8, "Checking the result")
        info = probe_media(ctx.settings, work / "out.mp4")
        if (info["width"], info["height"]) != (1080, 1920):
            raise MediaError(f"Expected 1080x1920, got {info['width']}x{info['height']}")
        if info["video_codec"] != "h264" or info["audio_codec"] != "aac":
            raise MediaError(f"Unexpected codecs: {info['video_codec']}/{info['audio_codec']}")
        ctx.report(1.0, "1080x1920 H.264/AAC with captions")
        return {"width": info["width"], "height": info["height"]}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _check_storage(ctx: StageContext) -> dict:
    ctx.settings.ensure_dirs()
    probe = ctx.settings.tmp_dir / "write_test.txt"
    probe.write_text("ok", encoding="utf-8")
    if probe.read_text(encoding="utf-8") != "ok":
        raise OSError("Data folder is not readable after writing")
    probe.unlink()
    free_gb = shutil.disk_usage(ctx.settings.data_dir).free / 1024**3
    if free_gb < 2:
        raise OSError(f"Only {free_gb:.1f} GB free on the data drive; at least 2 GB is needed")
    ctx.report(1.0, f"{free_gb:.1f} GB free")
    return {"free_gb": round(free_gb, 1)}


def _wait_stage(label: str):
    def fn(ctx: StageContext) -> dict:
        seconds = float(ctx.params.get("stage_seconds", 6))
        steps = max(1, int(seconds / 0.25))
        for i in range(steps):
            ctx.sleep(seconds / steps)
            ctx.report((i + 1) / steps, f"{label}: {int((i + 1) / steps * 100)}%")
        return {"seconds": seconds}

    return fn


PIPELINES: dict[str, Pipeline] = {
    "ingest_local": Pipeline(
        stages=[*_PREPARE, *_ANALYSE, *_DETECT], on_finish=_ingest_finished, on_retry=_ingest_retried
    ),
    "analyze": Pipeline(
        stages=[*_ANALYSE, *_DETECT], on_finish=_ingest_finished, on_retry=_ingest_retried
    ),
    "detect": Pipeline(stages=list(_DETECT), on_finish=_ingest_finished, on_retry=_ingest_retried),
    # cutting needs no AI, so it is re-run on its own whenever the duration settings change
    "cut": Pipeline(stages=list(_CUT), on_finish=_ingest_finished, on_retry=_ingest_retried),
    # restyling captions re-renders the previews only; the cuts and the music choices stay as they are
    "caption": Pipeline(stages=list(_CAPTION), on_finish=_ingest_finished, on_retry=_ingest_retried),
    # changing the music settings chooses music again and re-renders; the cuts stay as they are
    "remix": Pipeline(stages=[*_MUSIC, *_CAPTION], on_finish=_ingest_finished, on_retry=_ingest_retried),
    # 11.5: the owner's edits (bounds, caption words): cut those clips again, then music, framing and captions
    "edit": Pipeline(stages=[StageDef("edit_cut", "Cut the edited clip", _edit_cut), *_MUSIC, *_FRAME, *_CAPTION],
                     on_finish=_ingest_finished, on_retry=_ingest_retried),
    # changing the layout or zoom plans the framing again (faces already found are reused) and re-renders
    "reframe": Pipeline(stages=[*_FRAME, *_CAPTION], on_finish=_ingest_finished, on_retry=_ingest_retried),
    # the finished 1080x1920 Shorts, for the approved clips or the ones named in the job:
    # their text first (only clips that have none), then the render and its quality checks
    "final": Pipeline(stages=[StageDef("text", "Write titles and descriptions", _write_text),
                              StageDef("final", "Render and check final Shorts", _final)],
                      on_finish=_ingest_finished, on_retry=_ingest_retried),
    # write the text again for the named clips (asks the AI)
    # upload approved, rendered Shorts to the owner's channel as private videos
    "upload": Pipeline(stages=[StageDef("upload", "Upload to YouTube as private", _upload, max_attempts=3)],
                       on_finish=_ingest_finished, on_retry=_ingest_retried),
    # "Suggest hooks": one AI request for the named clips; stores suggestions only
    # (it leaves the project's status alone: a failed suggestion changes nothing about the project)
    "hooks": Pipeline(stages=[StageDef("hooks", "Suggest hooks, titles and story", _suggest_hooks, max_attempts=1)]),
    # Agent Studio A3: one AI request for one clip; stores a proposal, which the owner applies
    "director": Pipeline(stages=[StageDef("director", "Plan the edit (Director)", _director, max_attempts=1)]),
    # Agent Studio A5: one instruction to a finished, checked Short that waits for the owner's approval.
    # It asks the AI for the plan and, like any final render of a clip without text, for the title and description.
    "agent_edit": Pipeline(stages=[StageDef(name, label, _in_run(fn), attempts) for name, label, fn, attempts in (
        ("studio_check", "Check what is known about the video", _studio_check, 1),
        ("director", "Plan the Short (Director)", _director, 1),
        ("studio_clip", "Make the new Short from the plan", _studio_new_clip, 2),
        ("edit_cut", "Cut the pieces", _edit_cut, 2),
        ("music", "Choose music", _music, 2),
        ("framing", "Frame the shot", _framing, 2),
        ("captions", "Render the preview with captions and music", _captions, 2),
        ("text", "Write the title and description", _write_text, 2),
        ("final", "Render and check the final Short", _final, 2),
    )], on_finish=_studio_finished, on_retry=_ingest_retried),
    # 11.3: translate caption lines (asks the AI, only on the owner's request with consent)
    "translate": Pipeline(stages=[StageDef("translate", "Translate captions (sent with your consent)", _translate,
                                           max_attempts=1)]),
    "explain": Pipeline(stages=[StageDef("explain", "Explain performance (sent with your consent)", _explain,
                                         max_attempts=1)]),
    "text": Pipeline(stages=[StageDef("text", "Write titles and descriptions", _write_text)],
                         on_finish=_ingest_finished, on_retry=_ingest_retried),
    "ingest_url": Pipeline(
        stages=[
            StageDef("metadata", "Look up the video", _metadata, max_attempts=3),
            StageDef("download", "Download the video", _download, max_attempts=3),
            *_PREPARE,
            *_ANALYSE,
            *_DETECT,
        ],
        on_finish=_ingest_finished,
        on_retry=_ingest_retried,
    ),
    # an original deleted to save space (cleanup.py), fetched again; nothing is analysed or cut again
    "original_again": Pipeline(stages=[StageDef("metadata", "Look up the video", _metadata, max_attempts=3),
                                       StageDef("download", "Download the original again", _download_again,
                                                max_attempts=3)],
                               on_finish=_original_again_finished, on_retry=_ingest_retried),
    # the owner's own YouTube Analytics figures, fetched only when the owner asks (Phase 12)
    "analytics": Pipeline(stages=[StageDef("analytics_videos", "Read figures for uploaded Shorts",
                                           analytics.stage_videos, max_attempts=2),
                                  StageDef("analytics_channel", "Read channel figures",
                                           analytics.stage_channel, max_attempts=2)],
                          on_finish=analytics.job_finished),
    "selftest": Pipeline(
        stages=[
            StageDef("tools", "Check FFmpeg", _check_tools, max_attempts=1),
            StageDef("render", "Render a captioned test Short", _check_render, max_attempts=1),
            StageDef("storage", "Check storage", _check_storage, max_attempts=1),
            StageDef("wait_a", "Timed stage A (no real work)", _wait_stage("Stage A"), max_attempts=1),
            StageDef("wait_b", "Timed stage B (no real work)", _wait_stage("Stage B"), max_attempts=1),
        ],
    ),
}
