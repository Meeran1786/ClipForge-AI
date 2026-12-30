# ClipForge AI — Feature tasks

Requirements that were agreed as a feature, with what is built and what is
still to come. The phase plan is in [ROADMAP.md](ROADMAP.md).

## Phase 11 — Creator Studio

Requested 2026-11-17 and approved the same day with every proposal of
[PHASE11_PLAN.md](PHASE11_PLAN.md) section 2 adopted. Platform: YouTube
Shorts only.

`[x]` built and tested · `[~]` built in part · `[ ]` not built

- [x] 11.9 YouTube Shorts optimisation: checks for vertical size, duration (3
      minutes, plus the one-minute Content ID warning), encoding and sound,
      title and description, hashtags, rights, credit, music licence, kids
      declaration and channel. The checklist is enforced on upload and publish,
      metadata stays editable and can be sent to an uploaded video, and
      publishing still needs explicit confirmation. Thumbnail rules come with
      11.4.
- [~] 11.1 Advanced viral intelligence. Built and tested:
      - **Categories:** funny, unexpected, shocking, horror, rage, plus the
        new suspense, celebration (excitement), punchline and
        gameplay_outcome; emotional reactions.
      - **Moments without dialogue:** from loud sounds and movement bursts,
        confirmed by the picture.
      - **Scores:** reaction and gameplay flags from the picture check; a
        transcript context check (setup and payoff, unfinished sentence,
        unanswered question, conversation carrying on); duplicates by time
        and by words; hook, entertainment, emotional impact, context
        completeness, measured sound and picture quality, and an overall
        estimate with editable, transparent weights.

      Partly met:
      - facial expressions are judged on sampled still frames only (scene
        understanding is 11.2);
      - picture quality and the context check are unproven on poor footage;
      - nothing has run on real stream or game footage yet.
- [~] 11.2 Scene understanding (2026-12-09), from local measurement only (no
      AI). People: the framing face scan is followed sample to sample as tracks
      (closest to where each face was heading, so two faces that cross keep
      their own track; a missed sample does not split one), and the number of
      people on screen over time (one-sample blips smoothed). Transitions: hard
      cuts as before, plus fades to and from black (a steady 0.5–2 s change in
      brightness) and sudden camera moves (phase correlation on the 64×36
      frames, counted only when the shift explains most of the change between
      frames, so movement inside a still shot is not a camera move). Each event
      has `source: measured` and a confidence. `GET /api/projects/{id}/scene`,
      `analysis.scene`, `clips.framing.tracks`; the analysis timeline draws
      fades and camera moves, and the Clip editor's Framing section lists
      people and the clip's transitions. Tests: `test_scene.py` (5: crossing
      faces, a missed sample, fades from brightness, generated fades and a pan,
      a busy still shot that is not a pan, the API); framing and analysis
      tests still pass. Checked on Tears of Steel: 9 fades and 14 camera moves
      in 12 minutes; spot-checked frames were real fades and tilts. Not built:
      AI frame events (explosion, win, celebration...) and the AI vision
      provider (framing must not call the AI, and the AI layer takes no
      images); moments use the new events only under score model 3 (below).
      The speaker guess was
      added the same day (below). Videos analysed
      before this have no fades or camera moves until "Run analysis again"
      (which also asks the AI to pick moments again).
- [x] 11.2 Speaker guess (2026-12-09). The face scan now also measures, per
      face, how much the mouth (lower third of the face box) changed since the
      previous sample beyond the change in the upper face, so a moving head or
      a change of light is not counted. During each stretch of speech (word
      timings, words under 0.6 s apart joined) the face whose mouth moved most
      is the guess, with a confidence against the other faces and against the
      same face when nobody speaks; under 0.3 it is "unclear", and speech with
      no moving mouth (a voice off screen) goes to nobody. Shown in the Clip
      editor's Framing section ("the face on the left 60% of the speech") and
      in `GET /api/projects/{id}/scene`. As approved in the plan (2.7), it is
      used for one thing only: when two people do not fit in the frame
      together, the camera goes to whoever seems to be speaking. Measured, no
      AI, voices are not recognised. Scans stored before this are read again
      once, when the clip is next framed. Tests (`test_scene.py`, 3): a
      generated video of two "faces" whose mouths open in turn while the right
      head also brightens and darkens (the brightening is not counted; each
      stretch goes to the right face); the "cannot tell" cases; and the
      camera moving to the second speaker.
- [x] Score model 3 with "pace" (owner-approved 2026-12-09). Model 2 plus
      one measured part: how often the picture changes in the moment (hard
      cuts, fades, sudden camera moves) against the rest of the video,
      5 + 2.5·log2((changes + ½) ÷ (expected + ½)), 0–10, a supporting part
      (3%). Model 3's weights are made once from the owner's model 2 weights
      (each × 0.97, plus pace 0.03) and stored with a record of how; model 1
      and 2 weights are never changed, and model 1 stays in use until the
      owner switches in Settings. Switching measures pace for stored moments
      from the saved video signals (no AI, nothing re-read); a video analysed
      before fades and camera moves existed leaves pace out (never zero).
      Switching back restores the earlier scores exactly. Tests
      (`test_pace_and_emoji.py`, 3): the formula, weights made from an edited
      model 2 set without touching it, and switching there and back through
      the app with the AI never asked.
- [x] Emoji beside captions (owner-approved 2026-12-09). A caption style
      option, off by default ("Emoji above the captions"). Code picks the
      emoji from a fixed list of 44 (for example "money" 💰, "winning" 🏆,
      "funny" 😂) when a listed word is said: one per caption line at most,
      two seconds apart, shown at least 0.8 s, drawn as a picture centred
      just above the line by the frame compositor. The words, the subtitle
      file and every caption check are unchanged. The pictures are Google's
      Noto Emoji (the ones Android phones show; Apple's are not licensed
      for videos), 128 px PNGs in `tools\emoji` (not in git; source and
      licence there). A missing picture is skipped and reported. The Captions
      section lists which emoji show and when. Tests (4): choice and spacing,
      the words unchanged, drawing only while shown and skipping a missing
      picture, the installed pictures covering the list. Checked on the test
      project's render: 🏆 and 💰 on "winning" and "money", above the line.
      Not done: emoji are not placed clear of faces.
- [x] 11.3 Caption intelligence (2026-12-09). Presets Podcast and
      Storytelling. Caption style options: mask swear words (first letter kept,
      "f***"; word count and timing unchanged; flagged in the caption checks),
      show unsure words fainter, and use a translated track. Key words: the
      owner picks them in the Clip editor (typed, or from "Suggest hooks",
      which now proposes up to 4); only words said in the clip are kept and
      they are drawn in the emphasis colour; re-captioning only, no AI.
      Translation: "Translate" in the Clip editor sends that clip's caption
      lines with the owner's consent (one AI request, its own job); the
      translation is stored beside the original, phrase-timed to the original
      lines, burned in only when the style asks, never mixed with the original,
      and the original is shown if it no longer matches the lines. Tests:
      `test_caption_intelligence.py` (6); Phase 6 caption tests still pass.
      Emoji were added later (below); "emotion" punch beyond the existing shouted-word colour; the
      translation label is in the caption checks, not on screen.
- [x] 11.4 Title, description and thumbnail studio (2026-12-09).
      Thumbnails (Clip editor → Thumbnail): 12 real frames of the final Short,
      ranked by measured sharpness, light, face size and no caption or opening
      title on screen (no AI, nothing generated); the owner picks one, adds
      optional words, font, colour and the project's logo; FFmpeg draws it at
      1280×720 and 1080×1920, under 2 MB; both go into the export folder;
      "Send to YouTube" calls `thumbnails.set` once for an uploaded Short and
      shows a refusal without retrying. Titles: "Suggest hooks" now offers 5
      titles, and every AI title (the main one too) is checked against the
      clip: numbers and names not said in it (or in the source title) are
      refused with the reason, the main title falling back to a plain one.
      Tests: `test_thumbnails.py` (6) and 2 in `test_hooks.py`. Browser check
      on Tears of Steel. Not done: eyes-open (YuNet gives eye positions only);
      pinned-comment options stay one; names are not checked in a title
      written in Title Case.
- [~] 11.5 Manual clip editor (2026-12-09). Clip editor → Edit the cut:
      move the start and end (number boxes, ±0.1 s, or click a word to start
      before it or end after it). Each change is checked by the Smart Duration
      rules: inside a word or mid-sentence needs "Cut here anyway", which is
      recorded with the clip; under 3 s, over 180 s or past the video's end
      is never saved. Caption words can be fixed one for one: each keeps its
      timing, is shown as changed by the owner (`captions.edited_words`, heard
      and shown), and cannot add or drop a word. Every save and restore is a
      revision (`clip_revisions`); the AI's cut is the first and is restored
      exactly. The edit layer (`clips.edits`) sets the clip's segments, and
      the "edit" job runs the usual cut, music, framing and caption stages, so
      the final render and quality checks are the same as for any clip.
      Re-cutting the project keeps the edits on the same moment and part
      (their history moves with them); if the moment is no longer picked the
      job says so and the revisions stay saved. Tests: `test_clip_edits.py`
      (4: word edges, dead-air ranges and word fixes, a corrupt layer, and the
      whole flow through the app, including the override record, revisions,
      restore, re-cut, the final render's checks and the source file's hash).
      Checked in the browser on Tears of Steel: a mid-sentence end flagged,
      a sentence-end cut and one word fix saved and rendered. Also (added the same
      day): a clip can have its own caption style and its own music level
      (dB under speech) instead of the project's; saving only those does not
      check the cut again. Later the same day, at the owner's request
      and not tested by Claude (the owner tests them): the clip's own camera
      (move left/right and up/down, extra zoom up to 2.5×, push-in on or off;
      moving and zooming apply to the Full screen and Reaction layouts) and
      what the picture does where the pieces join (straight cut, a 0.5 s
      crossfade, or a dip to black). Transitions change the picture only: the
      sound stays a straight cut, because the clip's own sound is never
      processed, and the clip keeps its length and caption timing.
- [x] 11.6 Creator brand kit (2026-12-09). Settings → Brand kits: profiles
      (new `brand_profiles` table) with creator name, caption style, font and
      colours, layout, a tone for the AI's titles, thumbnail font and colour,
      and a logo watermark (corner, opacity, height). Logos are checked (PNG,
      JPG or WebP that decodes, at most 5 MB) and kept in `data\brand\<id>`.
      A project picks one under its clip settings: that copies the caption look
      and layout into its options (still editable) and sets
      `brand_profile_id`; the render then adds the watermark in a corner clear
      of faces (every sampled frame), captions, PART label, credit, Story items
      and the opening title for the whole clip, moving to the next clear corner
      or leaving it off with the reason (`final.watermark`). No bottom-right
      corner (YouTube's buttons). Deleting a profile in use asks first and
      clears it from those projects. Tests: `test_brand.py` (6), including a
      real final render with and without a profile. Browser check: profile
      made in Settings, picked on New project. Not done: default music moods
      (music has no per-project mood option).
- [x] 11.7 Batch processing (2026-12-09). One worker still runs one job at a
      time. Jobs have a priority (Move up) and show their place in line; Pause
      stops a job at the next stage and Resume carries on without redoing a
      stage (a paused job stays paused after a restart). A heavy job does not
      start with under 3 GB free on the data drive, and says why. A second
      project from the same video (same file by size and first/last MB, or the
      same YouTube or Twitch video id) asks first, with "Add anyway". New
      project takes several links or files, one per line (up to 20), each its
      own project with the same rights and options. Tests: `test_batch.py` (7).
      Checked in the browser: two files added at once, paused, resumed, repeat
      refused. Not done: pausing inside a stage (transcription pauses after it
      finishes), and no separate queue page (the queue shows in each job panel).
- [x] 11.8 Performance feedback loop: built as Phase 12 (see PHASE12_PLAN.md).
- [~] 11.10 Unified creator studio (2026-12-09). The navigation is grouped:
      Create (Overview, New project, Projects, Detected moments, Processing
      queue, Clip editor), Library (Music library, Brand kit), Publish (YouTube
      publishing, Performance), Account (Permissions, Settings). New pages:
      Processing queue (every job across projects, with pause, move up and
      cancel; recent finished jobs), Music library and Brand kit (moved out of
      Settings, which is slimmer). Renamed: Dashboard → Overview, AI analysis
      → Projects, Generated Shorts → YouTube publishing. On a phone the menu
      opens from a button at the top. Checked at 375 px: no page scrolls
      sideways (fixed: grid columns that would not shrink, a long FFmpeg path,
      the brand row's buttons, section headers that did not wrap). A Detected
      moments page (pick a project; the same panel as on the project page,
      with its video) was added the same day. Captions studio (`/captions`)
      and Thumbnail studio (`/thumbnails`) were then made their own pages:
      the same project and clip picker as the Clip editor, showing only the
      caption panels (style, key words and translation, checks, lines; word fixes stay in the Clip editor's Edit the cut) or the title and
      thumbnail panels, with links to the same clip in the other pages. The
      Clip editor still has everything.

## Shorts quality and growth (requested 2026-11-18)

From the owner's "end-to-end video quality" brief (Future RoadMap.txt) and their
request for 2 Shorts a day for US, UK, Australian and Indian viewers.
`[x]` built and tested · `[~]` built in part · `[ ]` not built

- [x] **Opening hook.** Project option `hook`: auto (default), story, cold_open.
      When the payoff comes 6 s or more into a clip, it opens with a 1–3.5 s
      whole-word flash-forward of the payoff line, then plays the story from
      its start in order (no line loses its setup). Single, complete clips only;
      Strict mode never goes over for it. `duration.cold_open`. Live on Tears of
      Steel: 1 of 5 clips got a teaser ("Move your asses!", 1.6 s, payoff 18.9 s
      in); the others kept story order. Frames checked on the rendered preview.
- [x] **Finishing beat.** A loud reaction starting within 0.8 s of the last word
      is kept for up to 1.2 s (never into the next words). `duration.finishing_beat`.
- [x] **Story checks in the quality report:** opening (first words after 1.5 s),
      dead air (over 30% in pauses over 1.5 s) and ending (Smart Duration's
      ending score under 60). Warnings only. `qc.story_checks`.
- [x] **Titles** are asked to lead with the most interesting words without
      giving away the punchline or promising what the clip does not show.
- [x] **Posting schedule** (`schedule.py`): Shorts uploaded private with
      YouTube's publish time; daily times in the owner's time zone; automatic
      mode fills the next 48 h of slots with approved Shorts. Owner's settings:
      07:30 and 21:30 IST (see README for why), category Entertainment.
- [x] **Permissions page** (`outreach.py`, `gmail.py`): streamer permission
      requests from the owner's Gmail, replies tracked, approval by the owner.
      Since 2026-12-08 (Phase 12, Stage 2) every email, follow-ups included,
      goes only when the owner presses Send; the background round sends nothing
      and a stored `auto_send` is ignored.
- [x] **Opening title** (`title_overlay.py`, `api/title.py`, Clip editor →
      Opening title), added 2026-12-06: an optional title and subtitle on each
      Short for its first 3 s (0.5–10 s). It has font, size, colours, outline,
      shadow, a box or band behind it, an accent bar, top / centre / bottom,
      entry (pop, fade, slide) and exit (fade, slide) animations, an optional
      logo, and four presets. It is burned in by libass with the captions; the
      logo is drawn by the frame compositor. It is placed clear of the captions,
      the PART label, the credit, story items, YouTube's buttons and title area,
      and faces where a spot exists; when it is moved or shrunk, the editor says
      why. The live preview is a still from the same code as the render. Tested:
      17 automated tests (including an end-to-end render), and finals rendered on
      a facecam gaming composite, Tears of Steel and a third project, all
      1080×1920 with matching sound and picture length. Not done: it does not see
      a game's HUD or in-game text.
- [x] **Whole picture, stacked layout** (`framing.stacked_regions`), added
      2026-12-07 after the owner's reference reel and faces cut by split
      screen: the whole facecam on top, the whole landscape picture below at
      full width, a blurred copy behind, captions on the blur. The automatic
      choice for landscape videos. "Reel" caption style and title preset go
      with it. Checked on frames of the owner's Mr Beast Gaming project, where
      split screen had cut heads and chins; tests check nothing is cropped.
      Since 2026-12-08 the facecam panel is hidden during cut-aways with nobody
      in the facecam (`framing.facecam_gaps`).
- [x] **Fixes from the Watch benchmark** (2026-12-08): number pieces joined in
      captions ("$100,000"); speech heard with no words flagged by the caption
      check (`heard_speech_has_captions`), never captioned by guess; the speech
      model's line breaks used as sentence ends in Smart Duration, and no clip
      ending on an "And …" line; twelve-frame, cut-aware picture-check sheets
      that also read on-screen text. Checked on the benchmark video (Mr Beast
      Gaming copy) and by new tests; see PROJECT_STATUS.md.
- [ ] Audio re-check of uncertain caption words and hand correction (11.3/11.5).
- [ ] Clip editor: start/end, zoom and framing adjustments, revisions (11.5).
- [ ] Gaming HUD safe regions; scene understanding (11.2).
- [x] **Story mode** (`story.py`, `api/story.py`, Clip editor → Story mode): the AI
      drafts 3–4 narration lines (hook, context, reaction, outro), story cards and up
      to 2 reaction stickers; the owner edits and records each line in the browser;
      recordings are cleaned (rumble cut, silence trimmed, levelled to −16 LUFS) and
      placed without overlapping. In the render the clip's own sound is lowered about
      10 dB under the narration (measured in a test: 0.2–0.45 of its level), the music
      ducks under it, the narration shows in a narrator box, cards and stickers are
      drawn by the caption engine (text only, nothing to license). New check
      "Your own narration" (warning under 4 s) in the quality report and the Shorts
      checklist (other people's footage only); automatic scheduling waits for at
      least 4 s of narration in the final render ("Wait for my narration", on).
      Live: the real AI drafted lines for a Tears of Steel clip in 17 s. Not done:
      a real microphone take rendered end to end (tested with generated tones).
- [x] **YouTube Audio Library folder import** (Settings → Music library): copies,
      analyses and records the Audio Library licence; first-guess moods from tempo,
      beat strength, level and title words (no AI). Tested on generated tracks only.
- [ ] The benchmark Short `Test_Video_Sapnap_08.mp4` was not supplied; nothing
      was measured against it. Word accuracy and ±100 ms timing targets need a
      manually verified transcript, which does not exist yet.

## Smart Duration and context-aware clip splitting

Requested 2026-11-15. **The core was built in Phase 5 (2026-11-15).** The
parts that depend on captions, framing, music and export are still open and
are marked with the phase they belong to. Principle: the chosen duration
guides the editor; it never forces a cut through a sentence, a punchline, a
reaction or an event.

`[x]` built and tested · `[~]` built in part, see the note · `[ ]` not built

### Where each part lands

| Part | Lands in | State |
| --- | --- | --- |
| Target duration, modes, ending detection, part splitting | Phase 5 | Built |
| Smart Duration panel on New Project, project settings, Settings | Phase 5 | Built |
| Caption start/end checks, part labels clear of captions | Phase 6 | Built |
| Part labels placed off faces, consistent layout across parts | Phase 8 | Built |
| Consistent music and audio levels across parts | Phase 7 (music), Phase 8 (levels) | Built (music tested on synthetic tracks only) |
| Per-part titles and hashtags | Phase 9 | Built |
| Smart Duration panel in the Clip Editor, manual start/end adjustment | Phases 6–8 | Not built |

The engine is `backend/clipforge/duration.py`. It takes a picked moment plus
the word timings, silences, scene changes and loud moments, and returns
boundaries with a validation report. It makes no AI call and cuts no video;
it is never a plain time cut-off in FFmpeg.

### Tasks

Duration choice
- [x] Presets: 15, 20, 30, 35, 45, 60 and 90 seconds, plus a custom value
      (10 to 180 seconds).
- [x] The old shortest/longest pair is replaced by a target and a mode;
      projects saved with the old pair still open (the longest becomes the
      target).

Modes
- [x] **Strict:** never longer than the target. Setup is trimmed from the
      start if that makes a complete clip fit; otherwise it reports that no
      valid clip was found, with the shortest complete length.
- [x] **Smart (default):** the target is an aim with a tolerance (default
      10%, so 35 s gives about 32–39 s). Prefers natural endings.
- [x] **Flexible:** the target is a preference; a clip may run to 1.6 times
      the target to keep the whole moment, and states why.

Ending detection, checked before a clip is final
- [x] The speaker finished the sentence. A full stop, question mark or
      exclamation mark ends one; so does two seconds of silence after a word
      with no comma, because speech-to-text sometimes omits the full stop.
- [x] A question got its answer: a clip never ends on a question when a reply
      follows within 2.5 seconds.
- [~] A joke reached its punchline. The AI marks where the payoff is when it
      picks the moment; the engine never ends before that line and never
      splits right before it. The engine itself does not judge humour.
- [~] A reaction finished. The engine carries on to lines that follow the
      payoff without a pause, and will not end while a sudden loud moment is
      under way. It cannot hear laughter or see a face.
- [~] No important gameplay event is still in progress. Judged from sudden
      loud moments only, not from what is on screen.
- [~] Another speaker is not about to respond. Judged from word timings
      (the next words start with no pause, or overlap the last ones). There
      is no speaker identification.
- [x] The conversation reached a natural stopping point: a clip ends early
      instead of padding itself with a line from after a pause.
- [x] If the target ends mid-sentence: extend when the mode allows;
      otherwise move the start; otherwise refuse with a reason. A clip that
      would drop more than half of the moment is refused, not shortened.

Part splitting (Part 1, Part 2, …)
- [x] Option to split a long moment into connected parts, with a target
      duration and a maximum number of parts (2 to 5). The number of parts is
      chosen automatically. With splitting on, the AI is asked for moments
      long enough to be worth splitting.
- [x] Splits fall only where a sentence has finished: never mid-sentence,
      never on a question whose answer follows, never while a loud moment is
      under way, never right before the key line, and never before a short
      afterthought to the previous line.
- [x] A final part too short to stand alone is not produced; the lines join
      the part before.
- [x] Part numbering; no repeated dialogue, no missing dialogue, no overlap:
      parts are consecutive runs of whole sentences.
- [~] Same caption style across parts: the style is set once per project,
      so every clip and every part uses it (Phase 6).
- [x] Same music across parts: parts of one moment share one track and the
      music carries on from where the previous part's ended; the same gap
      under the speech is used for every part (Phase 7).
- [x] Same layout and final audio levels across parts (Phase 8). The facecam
      is found once for the whole video, so every part gets the same split;
      a layout chosen by hand applies to every part of the moment; every
      final part is levelled to the same loudness (−14 LUFS).
- [~] Optional on-screen PART 1/2 label (project setting, on by default),
      shown for the first 2.5 s and placed where it touches no face and no
      caption (Phase 8). It avoids faces, not gameplay as such: in split
      screen it sits over the streamer panel's top edge or the game when
      that is where no face is.
- [x] Titles and hashtags per part (Phase 9): each part gets its own title
      with "(Part n/m)" added by code, its own hashtags and pinned comment,
      and a "Part n of m" line in the description.

Caption and video sync (Phase 6)
- [x] Engine side: the clip always runs past the end of its last word and
      starts before its first, so a caption for either can be shown in full;
      a word timed past the end of the video is flagged.
- [x] First caption starts at the right time (checked per clip, to one frame).
- [x] No caption ends before the speaker or lingers more than 0.3 s after
      the dialogue; a line gives way to the next one instead of overlapping.
- [x] The last caption is never cut off by the end of the clip.
- [x] Captions never overlap the part label: the label is placed only where
      it misses the caption band (Phase 8), and captions stay out of the top
      18% of the frame.

Pre-export validation
- [x] Report per clip: requested duration, actual duration, first spoken
      word, last spoken word, sentence completion, question answered, event
      completion, speakers overlapping at the end, ending quality score, and
      for parts whether each continues cleanly from the one before.
- [x] A clip that fails is marked "did not pass" and cannot be approved
      without an explicit "Approve anyway".
- [x] The final Short is checked again on the rendered file (Phase 9), and a
      clip approved anyway is shown as a warning in its quality report.

Interface
- [x] Smart Duration panel on New Project, in a project's Clip settings and
      in Settings (defaults): duration selector, custom input, Strict / Smart
      / Flexible, tolerance, part splitting, maximum parts, context before
      the moment, dead-air removal.
- [x] Each clip shows target against actual length with the reason for any
      difference, a preview, and Approve / Reject.
- [~] "Adjust the result" is done by changing the settings, which re-cuts at
      once without the AI. Dragging a clip's own start or end is not built.
- [ ] The Smart Duration panel inside the Clip Editor. The Clip Editor holds
      framing, caption style, music and the final render; duration is still
      set in the project's Clip settings.

Test cases (automated, in `backend/tests/test_duration.py`)
- [x] 1. Target 35 s, sentence finishes at 37 s.
- [x] 2. Target 30 s, punchline at 34 s.
- [x] 3. Target 45 s, reaction ends at 42 s.
- [x] 4. Target 60 s, gameplay event continues past 60 s.
- [x] 5. A 105 s moment split into connected parts.
- [x] 6. A speaker pauses before finishing a sentence.
- [x] 7. Several speakers talking at once.
- [x] 8. A caption overlapping the end of the video: the clip never runs
      past the video, the last word is fully inside, and the last caption's
      hold is shortened so it ends with the clip (`test_captions.py`).
- [x] 9. A natural stopping point before the target.
- [x] 10. No valid standalone moment fits Strict mode.

Also tested: a randomised check over many generated transcripts that no valid
clip ever cuts a word or exceeds its mode's limit, and a live run of 87 clips
under 30 setting combinations checked against real word timings.

### Known limits

- No speaker identification, so anything about "who is speaking" is inferred
  from timing.
- Checked on one synthetic spoken video. Not yet run on real stream footage.
- In Smart mode a part can exceed the tolerance when a moment needs more
  parts than the maximum allows. The clip says so in its reasons.

## Phase 12 — Performance Intelligence (plan: [PHASE12_PLAN.md](PHASE12_PLAN.md))

- [x] **Outreach is manual only** (Stage 2): no background sending, no
      scheduled follow-up; a due follow-up is pointed out with a Send button.
- [~] **Analytics foundation** (`analytics.py`, `api/analytics.py`, Stage 2):
      separate read-only consent, collection off by default, one batched query
      per 200 Shorts plus channel series and totals, once a day unless
      refreshed, resumable job, per-figure source tags, delete-all. Built and
      tested against a stand-in; not yet tried against the owner's real
      channel, and there is no dashboard page yet (Stage 3).
- [x] **Backup before a schema change** (`db.backup_database`): automatic,
      WAL included, checked by row counts and integrity before the upgrade.
- [~] **Performance page** (Stage 3): built and checked with made-up figures
      on the test server; waits for real figures from the owner's channel.
- [x] **Monetization tracker** (Stage 4): thresholds as settings with source
      links and "last checked", progress and daily figures needed.
- [x] **Rights states** (Stage 4): pending, not authorised, valid until,
      conditions; publishing refused in the API, upload stage, scheduling and
      export.
- [x] **Today** (Stage 4): the daily view on the Dashboard.
- [x] **Suggest hooks** (Stage 5): hooks, titles, caption ideas, story and
      edges; one AI request per press; nothing applied by itself.
- [~] **Score model 2** (Stage 5): built and tested; model 1 stays the
      default. The benchmark covers activity only; payoff and dialogue need a
      run with the AI, which the owner decides.
- [x] **Learning loop** (Stage 6): decision records, group reports,
      correlations, suggestions, history with revert.
- [~] **Explain Performance** (Stage 6): consent preview and request built and
      tested with the stand-in AI; not tried with the real provider.
- [x] **Strategy and experiments** (Stage 7).
- [x] **First-3-second retention** (2026-12-08): one `audienceWatchRatio` query
      per Short with views, read at 3 s into the Short; shown per Short, as a
      card, and as a learning figure. Tested against the stand-in API.
- [x] **Why the subscriber total is missing**: shown under Channel (not
      connected or expired, hidden by the channel, or no channel).

## Agent Studio (requested 2026-12-23; design: [AGENT_STUDIO_ARCHITECTURE.md](AGENT_STUDIO_ARCHITECTURE.md))

- [x] **A1, A2 — timeline**: checked operations, undo and redo, pieces in any order, a join and camera per piece.
- [x] **A3 — Director**: one AI request turns an instruction into a proposed edit, which the owner applies.
- [x] **A4 — Agent Studio page**: plan, timeline editing, draft preview, agent cards from the real job stages.
- [x] **A5 — one instruction to a finished Short**: rendered, checked and measured; waits for the owner's approval.
- [x] **A6 — moving zooms, effects, animated text**, and five ways for captions to come in.
- [x] **A7 — colour** for the whole clip or one piece.
- [ ] **Wide and square output:** wait for the owner's decision (D3).

## Freeing disk space (requested 2026-12-29)

- [x] **Delete a project's original video**, by hand or 24 hours after its Shorts are finished; download it again.
- [x] **Delete a posted Short's file**, by hand or 24 hours after it is live everywhere, with a prompt to download it.
      Checking that a YouTube video is public was tested with a stand-in only.

## Linked accounts (requested 2026-12-29)

- [~] **Any number of accounts**: YouTube channels, Instagram, LinkedIn profiles. Built and tested with stand-ins;
      not yet tried with real accounts.
- [~] **One Short to several accounts**, now, at a chosen time or at the next free posting time. Same state.
- [ ] **Automatic schedule for every account**: only the main YouTube channel has it.
- [~] **Facebook Pages** (requested 2026-12-30): built and tested with stand-ins; not yet tried with a real Page.
- [~] **X (Twitter)** (requested 2026-12-30): built and tested with stand-ins; not yet tried with a real account.
- [ ] **TikTok, LinkedIn company pages.**
