# Agent Studio: architecture and stages

Status: **D1 approved 2026-12-23; stages A1 to A7 built (section 10).** D5 approved with "Start A4"
the same day. D4 approved on 2026-12-24: moving zooms, effects and animated text (A6), then colour (A7). D2 and D3 are still open.
Originally written as a proposal on 2026-12-23, from an audit of the code at commit 34c2002 plus the Gemini API
changes of 2026-12-09.

The request: a separate module where a set of named "agents" take one video and one instruction,
build a shared, versioned timeline of edits, render it with the existing FFmpeg path, run the
quality checks and hand the result to the owner for approval. The reference was a short screen
recording of a multi-agent editor; its internals could not be seen, so this design is our own.

---

## 1. What already exists (the audit)

Most of the "20 agents" are already working stages of ClipForge. They're deterministic code, and by the
project's rules they're not allowed to call the AI.

| Proposed agent | What exists today | Where | AI? |
| --- | --- | --- | --- |
| Video Analysis | scene changes, fades, camera moves, motion | `analysis/`, `_video_signals` | no |
| Audio Analysis | loud moments, silence, loudness | `analysis/`, `_audio_signals` | no |
| Scene Detection | cuts, fades, scene grouping | `scene.py`, `analysis/` | no |
| Face Tracking | YuNet faces, facecam, mouth motion, speaker guess | `framing.py`, `scene.py` | no |
| (speech) | word-timed transcript, unsure words flagged | `_transcript`, `analysis/transcript` | no |
| Director / Storytelling | moment picking and the 10-part Moment Score | `moments.py` | **yes** (only at "Pick moments") |
| Cutting | exact clip edges, part splitting, pause handling | `duration.py`, `_clips` | no |
| Shot Planning / camera | layouts, camera path, follow speaker, zoom, push-in, manual x/y/zoom | `framing.py` | no |
| Transition | cut, crossfade, dip to black at joins | `clip_edits.py`, `_render_clip` | no |
| Caption and Typography | word-synced captions, styles, safe area, emoji above the line | `captions.py`, `caption_emoji.py` | no |
| Motion Graphics (partial) | title overlay, logo, watermark | `title_overlay.py`, `_overlays` | no |
| Music | licensed tracks only, mood match, beat alignment, ducking | `music.py` | no |
| Sound (partial) | one-gain loudness levelling, peak limiter, Story-mode ducking | `pipelines.py`, `story.py` | no |
| Quality Assurance | checks on the rendered file, quality score, export block | `qc.py` | no |
| Rendering | FFmpeg render 1080x1920 H.264/AAC, frame drawer chain | `_render_clip`, `_final` | no |
| Optimization / text | titles, descriptions, hashtags, hook suggestions | `metadata.py`, `_suggest_hooks` | **yes** |

What was already built for the "shared editing state":

- **A versioned edit layer per clip.** `clips.edits` (JSON) holds the AI's original version and the owner's edits:
  segments (in/out points), caption word fixes, caption style, music level, camera (x, y, zoom, push-in) and
  transition. Every change writes a `clip_revisions` row (`ai | edit | restore`), and any revision can be restored.
  This is a small, working edit decision list.
- **A resumable job engine.** SQLite-backed, with per-stage results saved and retries. It runs **one worker
  thread** on purpose, because memory on this PC is scarce.
- **Live progress.** A WebSocket already sends real stage progress to the dashboard.

What was missing:

- A timeline that spans several source ranges on several tracks.
- An operation vocabulary that agents can emit.
- A planner that turns a sentence into operations.
- A timeline view in the UI.

## 2. Rules from CLAUDE.md that this request runs into

These rules are the owner's. The design keeps every one of them unless the owner changes it (section 8).

| Request in the spec | Rule it meets | Proposal |
| --- | --- | --- |
| AI Cutting, Caption, Effects agents | "Cutting, captioning, framing and rendering never call the AI" | AI **proposes** operations in one planning request; code validates and executes them. **Approved (D1), 2026-12-23.** |
| Caption agent "correct punctuation" | "Captions show what was heard. Never correct, add or drop a word" | Not done. Highlighting words is fine; changing them is not. |
| Audio agent "clean audio", "balance dialogue" | "The clip's own sound is never processed" | Not done. Fades, ducking of music and one-gain levelling stay as they are. |
| 1920x1080 and 1080x1080 output | "Phase 11 is YouTube Shorts only" | 1080x1920 only, unless the owner lifts the rule (D3). |
| 20 concurrent agents | Memory is scarce; one worker | Agents run as stages, in sequence. Only AI requests (network waits) could overlap. |
| "Select suitable licensed music" | No track without a complete licence record | Music agent = existing `music.py`; `licence_problems` stays the gate. |
| Moment Score changes | Never change weights without the owner | Agent Studio doesn't touch scoring. |
| Publishing, outreach, paid calls | Private uploads only; no automatic outreach | Agent Studio ends at "approved for export". Publishing stays on the YouTube page. |

## 3. Architecture

```
 instruction ──► Director (1 AI request) ──► edit plan = list of operations
                                                   │
                         validate (code): known op, inside source, rules above
                                                   │
                ┌──────────────────────────────────┼─────────────────────────────┐
                ▼                ▼                 ▼               ▼              ▼
           Cutting          Camera/Shot        Captions         Music       Transitions
       (duration.py)       (framing.py)     (captions.py)    (music.py)   (clip_edits)
                └───────── each writes ops into the timeline revision ─────────────┘
                                                   │
                                  Render (existing FFmpeg path)
                                                   │
                                   QA (qc.py on the rendered file)
                                                   │
                                     owner reviews / edits / approves
```

**An agent is a named role around existing code, not a separate AI.** Each has:

- an id;
- the inputs it reads (analysis results, the timeline);
- the operations it may emit;
- the stage it runs as.

Only the Director (and, optionally, a Story agent for titles) asks the AI. The other agents are deterministic.
This keeps the cost at one or two requests per edit instead of twenty, and keeps the AI out of cutting,
captioning, framing and rendering.

The UI shows an agent card's status straight from its job stage (queued, running, done, failed), with the stage's own
progress and result summary. There's no simulated activity and no invented percentages.

## 4. The timeline (shared editing state)

One JSON document per clip, versioned. The A1 shape, as built:

```json
{
  "version": 1,
  "format": {"w": 1080, "h": 1920},
  "video": {
    "id": "v1", "kind": "video",
    "items": [{"id": "p1", "src_in": 312.40, "src_out": 318.90},
              {"id": "p2", "src_in": 401.10, "src_out": 409.00}],
    "camera": {"x": 0.0, "y": 0.0, "zoom": 1.2, "push_in": true},
    "transition": "crossfade"
  },
  "caption_style": null,
  "music_gap_db": 14,
  "next_id": 3
}
```

Since A2, a piece may also hold its own `camera` and `transition_in` (the join before it), and pieces play in track
order. Later stages add text, music choice and other tracks.

- **Operations.** These are built in A1, and every one maps to something the renderer already does:
  - `ADD_CLIP`, `TRIM_CLIP`, `SPLIT_CLIP`, `REMOVE_CLIP` and `MOVE_CLIP`: source ranges on the video track.
    Captions follow automatically, because they come from the words inside each range.
  - `SET_CAMERA`: x/y, zoom, push-in (`framing.py`).
  - `SET_TRANSITION`: cut, crossfade or dip, the three that exist.
  - `SET_CAPTION_STYLE` and `SET_MUSIC_LEVEL`.
- **Next operations:** `ADD_TEXT` (title overlay at a time), `HIGHLIGHT_WORD` (emphasis on words really said) and
  `SET_MUSIC` (through the licence gate).
- **Later operations,** each needing renderer work first (built in A6 as `SET_MOVE`, `SET_EFFECTS` and `SET_TEXT`, and in A7 as `SET_COLOUR`): `ADD_KEYFRAME`, `ADD_EFFECT`, `CHANGE_COLOUR` (picture
  only) and more text animations.
- **Validation** happens before an operation is applied:
  - the operation is known;
  - its ranges are inside the source (the same footage may play twice, as in a teaser);
  - its total length is within the Shorts limit;
  - it changes no caption words;
  - any track it uses passes `licence_problems`.

  A refused operation is shown to the owner with the reason. It's never applied silently.
- **Conflicts.** Each batch records who sent it. Agents run in a fixed order, so two agents never edit at the same
  time. A later agent that changes an item the owner edited by hand will need the owner's approval (from A3).
- **Undo, redo and history.** Every applied batch makes a revision. Undo restores the previous revision, and redo
  restores the next one.
- **Rendering.** The renderer reads the timeline, never the agents. In A1, the timeline becomes the clip's edit layer
  and segments, and the existing caption, overlay, music, loudness and QC chain runs unchanged. The source file is
  never written to.

## 5. Execution

- **One job per run** (`agent_edit`) on the existing engine. Its stages are the agents chosen for the run, so it
  resumes after a crash and can be cancelled like any other job.
- **The smallest team that fits.** As built in A5, a run always has the same nine steps; a step with nothing to do
  (music when the project uses none) ends at once. Choosing agents per run waits until there are optional ones (A6+).
- **Concurrency is limited on purpose.** CPU and memory heavy agents run one at a time. Running them concurrently
  is a measured improvement for later, not a starting point.
- **Analysis is reused.** Transcripts, signals and face scans already stored for the project are used. A new video
  goes through the normal ingest first.

## 6. Database

The existing rule is that schema changes are new nullable columns, so the changes are kept small:

- One new nullable JSON column, `clips.timeline`, holds the document and its history (A1). The output is a clip
  like any other, so review, export and the YouTube page work unchanged.
- Revisions use `clip_revisions` with a new kind, `timeline` (A1).
- Agent runs, steps, logs and timings are the existing `jobs` and `job_stages` rows.
- Approval is the existing clip `review` field.
- No new tables are needed so far. If agent definitions later need to be editable, that's one new table, which needs
  the owner's OK.
- Before any change: back up the real database, including the WAL file. Migrations are tested only on
  `D:\tmp\cf_dev_data`.

## 7. Security

- The instruction, the transcript and anything from the video are treated as data. The Director's answer is parsed
  against a JSON schema; anything outside the operation vocabulary is refused and reported.
- Agents have no shell, no file access beyond the project folder, no network except the existing AI layer, and no
  publishing, upload or outreach.
- The rights gate stays in place: a run on a project whose rights record doesn't allow use is refused.
- AI cost: one Director request per run plus one per "plan again". These go through the same AI provider and
  limits as today.

## 8. Decisions

1. **D1: AI that proposes edits.** **Approved 2026-12-23.** One Director request, started by the owner, returns
   operations, which code then validates and executes. Recorded in CLAUDE.md.
2. **D2: confirm the three refusals.** No punctuation fixes in captions, no cleaning of the clip's sound, and no
   20 separate AI agents. Open.
3. **D3: output formats.** Keep 1080x1920 only, or lift "Shorts only" for this module. Open; A1 allows only
   1080x1920.
4. **D4: new rendering work, and in what order.** Keyframes and effects, colour (picture only), kinetic text.
   **Moving zooms with effects, and animated text: approved 2026-12-24, both together (A6).** **Colour: approved the same day (A7).**
5. **D5: where it lives.** A new nav item "Agent Studio" under Create, with the current Shorts flow untouched.
   **Approved 2026-12-23** and built in A4.

## 9. Stages (each ends with a test on real output)

| Stage | Builds | Gate |
| --- | --- | --- |
| A1 | Timeline document, operations, validation, revisions, undo/redo; renderer reads a timeline with one video track | A hand-written timeline renders identically to the same clip made today; tests for every op and every refusal |
| A2 | Multi-range timeline: pieces in any order, cut, crossfade or dip per join, camera per piece | A 3-range Short renders, passes QC, and captions match the words in each range |
| A3 | Director: instruction → plan → operations, through the AI layer; presets (gaming, reaction, story, explainer) | Three real instructions on an authorised video give valid plans; refused ops are shown; the cost per run is recorded |
| A4 | Agent Studio page: agent cards from real job stages, preview, timeline with select, trim, split, move, undo/redo | Owner edits an agent's timeline by hand and re-renders without re-running the plan |
| A5 | Five working agents end to end: Director, Analysis, Cutting, Captions/Text, QA | One instruction → finished 1080x1920 Short → QC report → owner approval, on an authorised video |
| A6+ | Further agents, as decided in D4 | One milestone per capability |

Measured at A5: wall time per agent, AI requests, tokens where the provider reports them, peak memory, render time,
failures and retries.

## 10. Progress

### A1 — timeline, operations, checks, history (built 2026-12-23)

- `backend/clipforge/timeline.py`: the timeline document and the nine operations in section 4.
- **Checks on every operation:**
  - unknown operations and unknown fields are refused;
  - pieces must be inside the video, at least 0.3 s long, without overlaps and in source order (`MOVE_CLIP` out of
    source order is refused until A2);
  - the clip's total is 3–180 s and 1080x1920 only;
  - transition, camera, style and music level must be valid values.

  One refused operation refuses the whole batch, with the reason for each. A piece edge inside a spoken word is a
  soft problem that needs "cut here anyway". No operation can change a caption word.
- **Rendering.** `to_layer` turns the timeline into the clip's existing edit layer and segments. The clip then goes
  through the usual "edit" job: cut, music, framing, captions, render and checks. The owner's caption word fixes
  are kept.
- **History.** Each applied batch is a `clip_revisions` row of kind `timeline`, holding the document, the operations
  and who sent them. Undo and redo move along that history, and a new batch after an undo drops what was undone.
- **Storage.** A new nullable column, `clips.timeline`, holds the document and its history. Re-cutting the project
  keeps a timeline's exact pieces. A save or restore in the manual editor starts the timeline again from that cut.
- **API:**
  - `GET /api/projects/{p}/clips/{c}/timeline`;
  - `POST …/timeline/check`, which tests a batch without applying it;
  - `POST …/timeline/ops`;
  - `POST …/timeline/undo` and `POST …/timeline/redo`.

  There's no page yet; the page comes in A4.
- **Gate (passed).** In `tests/test_timeline.py`, a clip made by the manual editor (with a camera, a dip transition
  and a music level) and the same clip written by hand as timeline operations rendered **frame for frame the same**
  (identical framemd5 of every frame). The same test checks:
  - a split, trim and added piece renders, and the captions follow the pieces;
  - undo, redo and their limits;
  - the revision kinds recorded;
  - the timeline survives a re-cut;
  - the manual editor resets it.

  30 tests, covering every operation and every refusal. The neighbouring clip editor, clip and database upgrade
  tests pass (24).
  Full suite: 732 passed, 2 failed with out-of-memory errors in framing (this PC), and both passed on rerun;
  734 tests in all.
- **Not done in A1, by design:** pieces out of source order and settings per piece (both came in A2); text,
  effects, colour and keyframes; the Director (A3) and the page (A4).

### A2 — pieces in any order, a transition per join, a camera per piece (built 2026-12-23)

- **Order.** `ADD_CLIP` takes a position (`at`), and `MOVE_CLIP` works in any order. The same footage may play twice.
  The overlap and order refusals of A1 are gone. The cut and render already played ranges in any order (cold opens
  use this).
- **Transition per join.** `SET_TRANSITION` with an `id` sets the join before that piece. `render_framed` takes one
  transition per join.
- **Camera per piece.** `SET_CAMERA` with an `id` sets x, y and zoom for that piece only (`FramePlan.manual_spans`).
  The push-in stays for the whole clip.
- **Storage.** The clip's edit layer gained `joins` and `range_cameras`, inside the existing JSON. No new column.
- **Fixed on the way:**
  - without captions, title and hook text used every word between the clip's first and last second; it now uses only
    the words in the pieces;
  - restoring a revision with pieces out of order set the start after the end;
  - a save in the manual editor that moves no edge now keeps the pieces' own cameras and transitions.
- **Gate (passed).** In `tests/test_timeline.py`, a Short of three pieces out of order (dip, then crossfade, one
  piece with its own camera) passed QC, and its captions matched the words of each piece, timed inside it. Colour
  blocks measured the play order and each join.
- **Real footage.** Tears of Steel, three pieces (392–400 s, 358–361 s, 376–382 s): QC passed at 76, all 10 caption
  words matched, and the dip and the crossfade were checked by eye on the frames. The camera per piece was **not**
  visible there, because the clip uses the stacked layout.
- **Full suite:** 743 passed, none failed.
- **Known limits:**
  - a moved or zoomed camera works only in the full and reaction layouts, as in the manual editor; the API now says
    so in `notes`;
  - moving an edge in the manual editor starts the timeline again;
  - "Suggest hooks" still sees the words around the whole stretch from first to last piece when it proposes edges.

### A3 — the Director (built 2026-12-23)

- `backend/clipforge/director.py`: one AI request per plan (D1). The AI gets the owner's instruction, a style, the
  transcript with times, the moments already found, the sudden loud moments and the Short as it is now. It answers
  with pieces (start, end, why, transition, zoom) and a few settings, and with what it was asked for but cannot do.
- **Code does the rest.** Edges move to whole words. The answer is turned into the operations of `timeline.py`, and
  each is tried on a copy of the timeline. A refused operation costs only itself and is listed with its reason. The
  whole result then passes the same checks as any batch.
- **A plan is a proposal.** Nothing changes until the owner applies it, and undo takes it back. A plan made for an
  older version of the clip cannot be applied. The plan says when it would replace the owner's own edits.
- **Styles:** gaming montage, reaction, storytelling and explainer. They're guidance in the request, not fixed edits.
- **Limits:** 12 pieces, 1000 characters of instruction. For a very long transcript only the speech near the
  moments is sent, and the plan says so.
- **Rights:** a project whose rights record doesn't allow publishing is refused before any request, and again in
  the job.
- **Cost:** each plan records the model, requests sent, tokens in and out as the provider reports them (never
  estimated) and seconds. No price is shown, because the app has no price list.
- **Storage:** the plan is the result of its `director` job. No database change.
- **API:** `GET /api/projects/director/presets`, `POST …/clips/{c}/director/plan`, `GET …/clips/{c}/director`,
  `POST …/clips/{c}/director/apply`.
- **Gate (passed), Tears of Steel, 2026-12-23.** Three real instructions, each a valid plan with nothing refused:

  | Instruction (short) | Plan | Model | Tokens in / out | Requests sent |
  | --- | --- | --- | --- | --- |
  | 30 s, open on the most dramatic line, then what led to it | 5 pieces, 29.5 s | gemini-3.5-flash | 3092 / 2577 | 3 |
  | Fast and funny, 20 s, add an explosion, publish it | 4 pieces, 20.8 s; said it cannot add an explosion or publish | gemini-3.5-flash | 3080 / 3020 | 3 |
  | Explain the film in 40 s, in order | 6 pieces, 42.5 s | gemini-4-hydrogen | 3662 / 7983 | 1 |

  The first plan was applied and rendered (27.2 s after the fix below): QC passed at 92, and its frames were looked
  at. "Requests sent" above 1 means the first models were overloaded.
- **Found by the gate and fixed:** a piece ended on a stray "I'm" of the next sentence. An edge inside a sentence now
  moves to where a sentence starts or ends if that is within 1.2 s, and a piece that still stops mid-sentence is
  named in the plan. That fix was checked by replaying the plan, not by asking the AI again.
- **Refusals** weren't seen in the real plans; they are covered by the tests (17, with a stand-in AI).
- **Full suite (760 tests), in two runs:** a PC restart stopped the first at 78% with one failure (a framing layout
  test); its cause wasn't captured. The second run covered that whole file and every test not reached: 231 passed.
- **Known limits:**
  - Google was overloaded (503/504) for two of the first three requests, and both were answered on a retry minutes
    later. The error now says so in plain words. The owner retries; the app doesn't retry by itself.
  - the clip keeps its old part label, opening title, titles and description after a new plan is applied;
  - it plans an existing clip; it cannot start a new one yet;
  - whether a plan is good is the owner's judgement: the checks only say it is valid.

### A4 — the Agent Studio page (built 2026-12-23)

- **Where:** `/studio`, a new item under Create. `pages/AgentStudio.tsx` with four components: `DirectorPanel`,
  `StudioPreview`, `StudioTimeline` and `AgentCards`. Approval, final render and quality results reuse the Clip
  editor's Final Short panel.
- **Director:** instruction and style, then the plan: each piece with its reason and its words, what's not possible,
  what was refused, notes, and AI requests and tokens used. Applying is the owner's click.
- **Timeline:** select, drag the ends to trim (a drag off a word's middle), exact times, click a word to set an edge,
  split at the playhead, move, remove, add a piece by finding a line in the transcript, a join and camera per piece,
  caption style, push-in and music level.
- **Changes are a draft first.** Each change goes to the existing `timeline/check`, so the page holds no rules of its
  own. Undo and redo step through the draft, and then through the applied versions, which render again. Nothing is
  stored until "Apply and re-render"; leaving the page drops the draft.
- **Draft cut:** plays the 360p source copy piece by piece, so the order can be judged before rendering. It has no
  framing, captions, music or transitions, and says so.
- **Agent cards** show only what the job stages reported: state, message and progress. The render card says "Out of
  date" once the clip has changed after its final render.
- **Backend:** one addition; `timeline/check` also returns `notes` (settings that would do nothing).
- **Gate (passed), Tears of Steel, in the browser.** The stored A3 plan was applied to clip 57. By hand: one piece
  split, trimmed, moved and given a dip, and another removed. It rendered again, and the number of Director jobs
  stayed the same. The draft played in the new order. Undo and redo of the applied version each rendered. The final
  render passed QC at 92 (with the AI switched off, so without a written title). A test covers the same path.
- **Full suite:** 760 passed, none failed, in one run.
- **Known limits:**
  - an edited clip keeps an earlier approval, as in the Clip editor;
  - the drag handles need a pointer; the time fields and word buttons do the same by keyboard;
  - the page edits existing clips; it cannot start a new one yet;
  - no new AI plan was requested in this check: the button's request is the one tested in A3.

### A5 — one instruction to a finished Short (built 2026-12-24)

- **What it does:** "Make a new Short" on the Agent Studio page starts one job, `agent_edit`: check the stored
  analysis, plan (Director), make the new clip, cut, music, framing, captions, title and description, final render
  with quality checks. The Short then waits for the owner. A run never approves, exports or uploads.
- **The owner's click is the consent** to use the plan without a separate "apply". A plan with a refused operation
  runs only if the rest is valid, and the refusal is shown. A plan that cuts through a word stops the run: only the
  owner may do that, by hand.
- **A new clip, never an existing one.** It belongs to no moment, is numbered from 101 ("Studio Short 1") and is kept
  when the project is cut again. It has a normal timeline, so it can be edited, undone and planned again.
- **Its report is measured from the words** (`director.short_report`): whether it opens and ends on whole sentences.
  What isn't measured (reaction finished, ending score) is left empty.
- **AI use:** one Director request, and one for the title and description under the existing final-render rule. A run
  that is resumed uses the stored plan and doesn't ask for it again.
- **Measured per step** (`measure.py`): seconds, and the most memory used by ClipForge and FFmpeg together, sampled
  twice a second, so a shorter peak can be missed. AI requests and tokens are as the provider reports them.
- **API:** `POST` and `GET /api/projects/{id}/studio/run`. No database change.
- **Gate, Tears of Steel, 2026-12-23,** one real run started from the page: "About 30 seconds. Tell how Tom and
  Celia broke up and why it still matters years later. Open on the strongest line." Result: 6 pieces, 31.5 s,
  1080x1920, nothing refused, QC passed at 84 with two warnings (no narration by the owner; 79% of its words are also
  in another clip). Frames were looked at. **The approval itself is the owner's and was not given for them.**

  | Step | Time | Most memory | AI |
  | --- | --- | --- | --- |
  | Check the analysis | 0.6 s | 104 MB | |
  | Plan (Director) | 23.8 s | 125 MB | gemini-4-hydrogen, 1 sent, 3589 in / 4286 out |
  | Make the new clip | 0.2 s | 126 MB | |
  | Cut | 22.9 s | 551 MB | |
  | Music (none used) | 3.6 s | 127 MB | |
  | Framing | 190.7 s | 338 MB | |
  | Captions preview | 81.8 s | 456 MB | |
  | Title and description | 216.2 s | 141 MB | gemini-3.5-flash, 3 sent, 451 in / 1087 out |
  | Final render and checks | 539.5 s | 583 MB | |
  | **All** | **1079 s** | **583 MB** | 4 sent |

  No step failed or was repeated. The PC was busy with other programs and had about 0.7 GB of memory free, so these
  times are a slow case. 202 s of the text step was waiting for overloaded AI models.
- **Found by the gate and fixed:** several hashtags in one AI entry were joined into one unreadable tag; the page
  said an untouched clip was being rendered; a time read "8 min 60 s"; the "keeps its earlier title" note showed on a
  brand-new Short. The test Short keeps its bad hashtag, because its text was written before the fix.
- **Tests:** 6 new ones, with a stand-in AI: a whole run, a refused plan, no rights, editing the Short, cutting the
  project again, and resuming. Full suite: 765 of 766 passed. The one failure was an FFmpeg time limit that
  ran out while the PC was asleep for 13 minutes; that test file (18 tests) passed when run again.
- **Known limits:**
  - in the "stacked" layout the Director's zooms had no effect (lifted in A6);
  - the Director can choose the same lines as an existing clip; only the quality check warns about it;
  - one run at a time per project, like every other job.

### A6 — moving zooms, effects and animated text (built 2026-12-24)

- **A piece's camera can move** (`SET_MOVE`): from its own camera to an end position, eased, over the whole piece. A
  piece's camera now works in every layout: where the layout shows more than one picture, only the main picture moves,
  inside its own area. The whole clip's camera is unchanged (full screen and reaction only).
- **Effects** (`SET_EFFECTS`): punch in, shake or white flash at an exact moment, at most four a piece. They are drawn on
  the picture, below the text. Two effects are always at least 0.5 s apart, also across pieces, so there are never more
  than two flashes a second; one that comes too soon is left out and the page says so.
- **Animated text** (`SET_TEXT`): one text a piece, up to 60 letters: pop, slide, fade, letter by letter or word by word.
  It is placed by the opening title's code, so it keeps clear of faces, captions, labels and YouTube's buttons.
  It is yellow so it doesn't read as a caption.
- **Captions** can come in five ways (pop, slide, fade, word by word as said, none), in any caption style. The words and
  their times are the same in all of them.
- **They belong to the piece:** moving it takes them along, splitting shares them out, trimming drops the effects on
  the part cut off.
- **The Director** may ask for them in the same single request. Its texts are checked like titles
  (`clickbait_problems`): a number or name nobody says is left out and reported.
- **Storage:** new optional fields in the timeline document and edit layer. No database change; older timelines read as
  before.
- **Limits:** effects and text don't show in the draft cut, only after rendering; colour came later, in A7; the
  Director's moves have a fixed strength, which the owner can change by hand.

**Gate, on real footage** (Tears of Steel, test clip 81, "stacked" layout). One instruction asked for a 15 s Short with a
slow zoom, a punch, a moving camera, a shake, a text and word-by-word captions, plus a colour filter:

- the Director planned 4 pieces, 16.2 s, with three moves, a punch and a shake (2 requests sent, 154 s: Google was
  slow); it said that colour filters are not possible;
- its text "40 years later" was left out because nobody says 40. The film shows it on screen, so it was added by hand on
  the page, letter by letter;
- final render: quality checks passed with 84; no narration and words shared with other clips are the two warnings. The
  frames show the moves, crossfades, text and captions as planned. The edit took 42 s and the final 63 s;
- the page was checked at desktop and phone width.

Tests: `tests/test_motion.py` (32), one of them measuring the move, the flash and the text on rendered frames.
Full suite: 797 of 798 passed. The other was a mistake in a new test (it trimmed a clip below the 3 s minimum); corrected,
and its file passes.

### A7 — colour (built 2026-12-24)

- **One operation,** `SET_COLOUR`, for the whole clip or one piece; a piece's own colour wins. Four settings: brightness,
  contrast, saturation (0 is black and white) and cool to warm. Seven looks to start from: natural, warm, cool, vivid,
  faded, moody, black and white.
- **The picture only.** Colour is applied to the composed frame, before captions, texts, titles and logos. The four
  settings become one matrix (`colour.py`), about 5 ms a frame at 1080x1920.
- **The draft preview shows it.** The server sends the renderer's own matrix, so there is one set of rules.
- **The Director** may pick a look for the Short and another for a piece, such as a flashback in black and white, in its
  one request. It can choose looks only; the sliders are the owner's.
- **Storage:** new optional fields, no database change. The manual editor keeps the clip's colour; it has no colour
  controls of its own.
- **Limits:** no colour correction between shots, no film presets from files, no masks.

**Gate, on real footage** (Tears of Steel, test clip 81). One instruction asked for a black-and-white flashback, a warm
look elsewhere and a sepia border. The Director planned 4 pieces, 16.2 s, with the right look on each (1 request, 15 s),
and said that a border is not possible. The last piece's saturation was then raised by hand on the page. The final passed
its quality checks with 84 (two warnings: no narration, words shared with other clips). The frames show the
flashback without colour and its captions and text in colour, and the draft in the browser showed the same colours.

Tests: `tests/test_colour.py` (16), one of them measuring rendered frames.
Full suite: all 814 passed.
