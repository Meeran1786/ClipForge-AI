# ClipForge AI — Project status

Updated 2026-12-29: linked accounts built. 2026-12-23: Agent Studio stages A1 to A7 built; Phase 11 (Creator Studio) finished 2026-12-09. Detail for each phase is in
[ROADMAP.md](ROADMAP.md); feature items are in [TASKS.md](TASKS.md).

## 2026-12-29: Freeing disk space

The owner asked to delete original videos, and Shorts 24 hours after they were
posted, with a prompt to download first. Both work by hand and automatically;
automatic is off until turned on in Settings. **Open for the owner:** turn it on.
Details: ROADMAP.md, "Freeing disk space".

## 2026-12-30: X (Twitter)

Linked accounts now include any number of X accounts, each Short on one of them.
Tested with stand-ins only. **Open for the owner:** create the X app, buy
credits, connect, and check one post. Details: ROADMAP.md, "Linked accounts".

## 2026-12-30: Facebook Pages

Linked accounts now include Facebook Pages, through the same Meta app as
Instagram. Tested with stand-ins only. **Open for the owner:** publish the Meta
app with the Page permission, connect Facebook, and check one post while signed
out. Details: ROADMAP.md, "Linked accounts".

## 2026-12-29: Linked accounts

The owner asked to post to many accounts without Buffer's limit of three. The
Accounts page links any number of YouTube channels, Instagram accounts and
LinkedIn profiles, and a finished Short can be sent to several of them now or
at a set time. Tested with stand-ins only. **Open for the owner:** create a
Meta app and a LinkedIn app, link the accounts, and try one post on each.
Details: ROADMAP.md, "Linked accounts".

## 2026-12-23: Agent Studio, stages A1 to A7

The owner asked for an Agent Studio (several agents building one shared,
versioned timeline). The design is in
[AGENT_STUDIO_ARCHITECTURE.md](AGENT_STUDIO_ARCHITECTURE.md). The owner
approved D1: one Director request to the AI per run proposes timeline
operations, and code checks them and makes the edit. D5 (its own page under Create) was
approved with A4, D4 with A6 and A7. D2 and D3 are open.

**A1 built:** the timeline document, nine checked operations, undo and redo,
and the `clips.timeline` column. Each timeline renders through the existing
clip edit path. The gate passed: a hand-written timeline rendered frame for
frame the same as the same clip made by the manual editor. 30 new tests. Full suite 732
passed, 2 failed out of memory and passed on rerun; 734 tests in all.

**A2 built:** pieces in any order, a transition for each join and a camera
for each piece. The gate passed: three pieces out of order rendered, passed
QC and kept their captions right, on a test video and on Tears of Steel.
Full suite 743 passed.

**A3 built:** the Director. One AI request turns the owner's instruction into a
proposed edit, code checks it, and the owner applies it. The gate passed: three
real instructions on Tears of Steel gave valid plans, and one was rendered and
passed QC. All 760 tests have passed, in two runs because the PC restarted; one
failed in the first run and passed in the second.

**A4 built:** the Agent Studio page: the Director's plan, a timeline to edit by
hand, a draft preview, and agent cards that show the real job stages. The gate
passed in the browser on Tears of Steel: a Director's edit was changed by hand
and rendered again with no new AI request, and passed QC at 92.
Full suite 760 passed.

**A5 built:** "Make a new Short" takes one instruction to a new, finished Short: plan, cut, framing, captions, title
and description, final render and quality checks. It then waits for the owner's approval; no other clip changes.
Every step's time, memory and AI use is measured and shown. The gate passed on Tears of Steel up to the owner's
own approval: a 31.5 s Short, QC passed at 84, in 18 minutes on a busy PC with little free memory.
Full suite: 765 of 766 passed; the other hit an FFmpeg time limit because the PC slept for 13 minutes during it,
and its file passed when run again.

**A6 built (2026-12-24):** each piece can have a moving camera, short effects (punch in, shake, flash) and one
animated text, and captions can come in five ways. The Director may ask for them in its one request.
Checked on real footage: a 16.2 s Short with moves, a punch, a shake and a typed-in text passed its quality checks
(84). The Director's text "40 years later" was refused, as nobody says it; the owner can add such a text by hand.
Full suite: 797 of 798 passed. The other was a mistake in a new test (it trimmed a clip below the 3 s minimum); corrected,
and its file passes.

**A7 built (2026-12-24):** colour for the whole clip or one piece: seven looks and four sliders, shown in the draft
preview too. The Director may pick looks. Checked on real footage: a Short with a black-and-white flashback in a warm
clip passed its quality checks (84).
Full suite: all 814 passed.

**Open for the owner:** wide or square output (D3), and confirming the three refusals (D2).

**Also on 2026-12-09:** the AI can now run through a Gemini API key, with a
list of fallback models and a time limit per request. Antigravity's quota had
run out.

## 2026-12-09: Phase 11 finished

Built this round: 11.7 batch processing, 11.4 thumbnails and title checks,
11.6 brand kits, 11.3 caption intelligence, 11.2 scene understanding (measured
only), 11.5 manual clip editor (bounds, word fixes, per-clip style and music
level, history and restore), and 11.10 the grouped navigation with Detected
moments, Processing queue, Music library and Brand kit pages, working at phone
width. Also: a field for hashtags every Short must carry, and a fix to the
permission end date (it was compared with UTC's date). Full suite 690 passed,
3 failed and fixed (rerun); 694 tests in all.

Open, needing the owner: the model 2 benchmark with the AI; the YouTube
Analytics sign-in and first fetch; a private upload (optional); the Phase 4
check of the moments picked; real licensed music; real stream footage.
Added last, at the owner's request and not yet tested (the owner tests
them): a clip's own camera (move and zoom) and crossfade or dip-to-black at
its joins (picture only). Left out on purpose (reasons in TASKS.md): AI frame
events. Score model 3 (with pace) and emoji beside captions were built
afterwards with the owner's approval; full suite then 701 passed, 3 failed
(two tests that did not know model 3, one flaky) and fixed; 704 tests in all.
YouTube Analytics was connected by the owner the same day. (First-3-second retention
was built on 2026-12-08: the Performance page shows it once analytics is
connected.)

Added after the close, the same day: a guess at who is speaking (mouth
movement while words are heard; no AI, voices not recognised), which the
camera follows when two people do not fit in the frame together; and
separate Captions studio and Thumbnail studio pages. Full suite: 696
passed, 1 failed (a real flaw: quick turns between speakers merged into
one "unclear" stretch; speech is now judged in pieces of at most 1.6 s)
and passed on rerun; 697 tests in all. On the test project's real video
10 of 16 stretches of speech were matched to a face; whether those
matches are right has not been checked by eye.

## Where it stands

The app takes a video file or a permitted YouTube or Twitch link, analyses
it, has an AI pick and score the best moments, and cuts each one into a clip
on whole sentences. Each clip is framed for 9:16: split screen when the
streamer has a facecam, otherwise full screen following the speaker's face.
It gets word-synced captions kept off faces, a PART label on connected parts,
an on-screen credit for someone else's video, and licensed background music.

Approved clips are rendered as finished 1080×1920 Shorts levelled to
YouTube's loudness. Each one gets AI-written title, description, hashtags and
pinned comment (credit lines added by code), and is checked on the rendered
file with a quality score. It can then be exported to a folder with its text
and rights record, or uploaded to the owner's channel as private and made
public only after an explicit, per-Short confirmation. The upload to a real
channel has not been tried yet: it needs the owner's Google Cloud client.

| Phase | What | State |
| --- | --- | --- |
| 1 | Foundation, dashboard, job queue, launcher | Done |
| 2 | Ingestion and rights record | Done (Kick: file only) |
| 3 | Sound and picture analysis, transcript | Done |
| 4 | AI moment detection and viral score | Built; owner's check open |
| 5 | Clip extraction with Smart Duration and part splitting | Done |
| 6 | Captions | Done |
| 7 | Music | Built; tested on synthetic music only |
| 8 | Vertical framing and rendering | Done (facecam tested on a composite, not a real stream) |
| 9 | Quality checks, titles and descriptions, export | Done |
| 10 | YouTube publishing | Built; refusal gate passed; private upload not done (owner chose to skip it; optional) |
| 11 | Creator Studio | Done 2026-12-09 (some items in part; see TASKS.md) |
| 12 | Performance Intelligence | Stages 1–7 built 2026-12-08 |

## Phase 12 — Performance Intelligence (plan: [PHASE12_PLAN.md](PHASE12_PLAN.md))

Stage 1 (audit, plan, scoring formula) approved 2026-12-08. Stage 2 built
2026-12-08 and waiting for the owner's review:
- outreach sends only when the owner presses Send now or Send follow-up (the
  `auto_send` point raised below is settled this way);
- the YouTube Analytics foundation (`analytics.py`): separate read-only
  consent, off by default, on request at most once a day, figures tagged
  actual, estimated or unavailable, delete-all. API only; not yet tried on the
  real channel;
- a checked backup (WAL included) before any database schema change.
600 tests passed at Stage 2.

Stages 3–7 built 2026-12-08 (details and test counts in PHASE12_PLAN.md section 9):
- **Performance page**: cards, trends, best and worst, every Short, the
  monetization tracker (YPP entry and the 2027 Shorts rules, with sources and
  "reaching a number is not acceptance"). Every figure is labelled actual,
  estimated or unavailable.
- **Rights**: permission pending, not authorised, valid-until date and
  conditions; publishing refused for each in one place (`rights.publish_status`).
- **Today** on the Dashboard: candidates, review, ready, scheduled, recent; a
  daily target, never a quota.
- **Suggest hooks** in the Clip editor (one AI request per press, nothing
  applied until chosen).
- **Score model 2** (payoff, dialogue, activity) beside model 1. Model 1 stays
  in use until the owner switches in Settings; switching back restores every
  score. Benchmark: [PHASE12_BENCHMARK.md](PHASE12_BENCHMARK.md) (activity only;
  payoff and dialogue need a "Pick moments again" with the AI, not run).
- **Learning loop** on the Performance page: groups (5+), suggestions (10+)
  applied only by the owner with a history and revert, Explain Performance with
  consent, strategy, one experiment at a time.

Open: the owner's real analytics sign-in and first fetch; the AI benchmark of
model 2. First-3-second retention was built later the same day (see TASKS.md). Full suite: 655 passed (17 min, 2026-12-08).

## 2026-11-18 (macOS copy, owner Meeran)

Runs on macOS (Homebrew ffmpeg-full, Python 3.12, Antigravity CLI). Added: the
Permissions page (streamer requests from Gmail), the posting schedule (2 a day,
07:30 and 21:30 IST), the flash-forward hook, the finishing beat and story
checks. YouTube connected to "Peak Stream Moment"; no Short uploaded yet.
535 automated tests pass. See TASKS.md, "Shorts quality and growth".

**Merged into the Windows copy on 2026-11-18** (as one squashed change, so the
commit carries the Windows owner's identity). Reviewed before applying; the
new code has no hard-coded secrets and nothing was run from the other copy.
545 tests in all; the first full run had 5 failures, all in the posting
schedule, because Windows has no time-zone database. Fixed by adding the
`tzdata` package (Windows only in `requirements.txt`). Points the owner should
decide, found in review: the Permissions page sends email on its own by
default (`auto_send`) and fetches pages with a browser-like User-Agent, which
the architecture notes rule out; the posting schedule's automatic mode
publishes at set times on the owner's standing consent. The Gmail, YouTube and
schedule features do nothing until the owner connects those accounts.

A later commit from the macOS copy (2026-11-18, "Required hashtags per
project") was applied the same day: a project option `required_hashtags` (up to
five) that every Short's text carries first and never drops, for a streamer's or
campaign's conditions. It is set under a project's clip settings (dashboard field added
2026-12-09). The 77 tests that touch the text code pass.

Full check on 2026-11-19: 546 backend tests (the first full run had 6 failures
and 1 error, all FFmpeg x264 crashes while the PC was out of memory with a
browser and a typecheck running alongside; all pass when re-run alone), the
dashboard typechecks, and every page was opened in a browser. One real bug was
found and fixed: the posting-schedule panel formatted dates with options the
browser rejects (`weekday` with `dateStyle`), which blanked the whole Generated
Shorts page. Gmail and YouTube are connected through the new Google Cloud
project; no email has been sent and no Short uploaded.

## 2026-12-06: Opening title

Each Short can now carry an optional title and subtitle for its first 3 s
(adjustable from 0.5 to 10 s), set in Clip editor → Opening title. It is
built in `title_overlay.py` and `api/title.py`, and stored in a new nullable
`clips.title_overlay` column. The look is fully adjustable: font, size,
colours, outline, shadow, box or band, accent bar, logo, and four presets.
It can sit at the top, centre or bottom, with entry and exit animations. It is
burned into the final MP4 together with the captions. Placement avoids the
captions, labels, credit, story items, YouTube's UI zones and faces where it
can; the editor explains any move.

How it was checked:
- 17 new tests, including an end-to-end render. The render keeps 1080×1920
  and sound and picture the same length, shows the title only during its
  seconds, and its preview still is within 12 levels of the rendered frame.
- 563 backend tests pass in all (17 min).
- The dashboard builds.
- On the test server, finals were rendered for three projects (a facecam
  gaming composite, Tears of Steel, and a third), with frames checked at
  entry, middle, exit and after.
- Four looks were checked over real Minecraft frames for readability.

Limits:
- It does not detect a game's HUD or in-game text. A centred band covered a
  burned-in game graphic in one Minecraft frame.
- On busy facecam layouts no spot is face-free, so it takes the spot that
  covers faces least, and the editor says so.
- The editor's video preview shows the title only after a re-render; the
  still preview is exact.
- The Instagram reference reel asked for style matching was login-gated, so
  no style was copied from it.

## 2026-12-07: Whole picture, stacked layout; AI models

- **Faces were cut** in the owner's "Mr Beast Gaming" Shorts. Its detected
  "facecam" was a 797×964 px box, and split screen filled a wide panel from
  the middle 59% of it. The reference reel (viewed publicly on Instagram
  without signing in; nothing downloaded) crops nothing. So a new layout,
  **Whole picture, stacked**, keeps the whole facecam in a panel on top and
  the whole picture below at full width, over a blurred copy, with captions
  on the blur. It is now the automatic choice for landscape videos. Split
  screen and the other layouts can still be chosen. "Reel" caption and title
  presets match the reel's plain look.
- **The AI stopped answering**: Antigravity dropped `claude-sonnet-4-6` and
  the Gemini 3.8 tiers. The defaults are now `gemini-4-hydrogen-high` and
  `-medium` (both answered live), with a fallback to the tool's own list.
- Checked: frames of the owner's project rendered before and after the
  change; 570 backend tests pass; the dashboard builds. Not yet rendered as a
  full final Short in the new layout on the owner's project.
- Limit: when a "facecam" box is tall (as in that project), the top panel is
  small (240×290 px), because it must stay inside the top 18%.
- Rendered as a final Short (clip rank 6, on a copy of the project's data):
  stacked layout, Reel captions and title, all checks passed (score 92; the
  only warning is no narration of the owner's own).
- **ClipForge's own AGY sign-in** (`CLIPFORGE_AGY_HOME`, `clipforge-agy.cmd`),
  so moment picking can use a different account (the owner's AI Plus) from
  other tools on the PC (Pro). AGY normally keeps one sign-in per Windows user
  in Credential Manager. Run as an SSH session, it keeps the sign-in in a file
  under its home folder instead, so ClipForge runs it that way with its own
  home in `data\agy_home`. Checked: under that folder AGY reports "not signed
  in" while the shared sign-in still shows the Pro account; 55 AI tests pass,
  with one new test. Not yet checked: a real moment pick after the owner signs
  in. This relies on AGY's SSH behaviour, which a future AGY update could change.

## 2026-12-08: Fixes from the Watch benchmark

A benchmark against the Watch skill on the Mr Beast Gaming video found five
ClipForge problems; the owner asked for all five to be fixed. Watch itself is
not part of ClipForge.

- **"$100" / ",000" on two caption lines.** The speech model gives some numbers
  as two pieces; touching pieces (",000", ".5", "%") are now one caption word.
- **Shouts with no captions** ("$100! $100! Woo!"). The speech model writes
  nothing there, with or without its speech filter; asked again on just that
  stretch it invented "Wait a sec" four times, so no words are guessed. Its
  speech detector does hear the voice, and only there (1:05.6–1:08.5 in the
  whole 100 s video), so those stretches are recorded with the transcript and
  the caption check flags them in the clip for the owner to judge.
- **Smart Duration ran a clip into the narrator's next line.** The speech
  model's own line breaks are now kept: a line end, a pause of 0.3 s or more
  and a capital letter end a sentence, and a clip loses points for ending on
  a line that opens with "And", "So" or "But" and has no full stop.
- **The stacked layout's facecam panel showed a slice of a cut-away shot**
  (a tank, the cake room). It is now hidden while nobody is in the facecam
  for a second or more; faces in the other shot do not count.
- **The picture check missed a one-second cut-away and an ELIMINATED banner.**
  Its sheet now has twelve frames instead of six, some taken just after each
  scene cut, with their times; the AI is also asked for the on-screen text.
- Checked: the three benchmark moments re-cut and rendered by ClipForge's own
  stages with no hand edits (a copy of the data, `D:\tmp\cf_fix_render`). All
  three are valid and pass: A 23.5–42.7 s (score 92), B 53.0–74.3 s (84, the
  missing-captions warning), C 71.1–90.2 s (92). Before, B had dropped its
  set-up and C ran to the end of the video. Frames show "$100,000" on one
  line and no panel during the tank and cake shots. New sheets show the
  ELIMINATED banner and the cake scene. 15 new tests; all 586 backend tests
  pass (11 min 50 s).
- Not checked: a new AI moment pick with the twelve-frame sheet (no AI call
  was made), and the speech-detector step on a long video (it runs on each
  ten-minute chunk; on this 100 s video it took 1.2 s).

## Next

Phase 11 (Creator Studio) is planned in [PHASE11_PLAN.md](PHASE11_PLAN.md)
and was approved on 2026-11-17, with every proposal adopted. Milestone 11.9
(the YouTube Shorts checklist) and 11.1 (smarter moment picking: new
categories, a hook score, measured sound and picture quality, a transcript
context check, flags, moments found from movement) are done. 11.2 (scene
understanding) is next; the rest is not started.

## Open items that need the owner

1. **Phase 4 check.** Watch the top ten picks on three of your own videos and
   judge whether at least seven are worth clipping. Nothing has yet run on
   real stream or gaming footage.
2. **Test videos** you are allowed to use, for that check and for the later
   phases. A real stream with a facecam would show how framing copes with
   overlays that are not clean rectangles.
3. **A few real music tracks** you are allowed to use (for example from the
   YouTube Audio Library), to test beat finding and mood matching on real
   songs. Phase 7 was tested on synthetic music only. Optional: Shorts can be
   made without music.
4. **Optional (skipped for now): the Phase 10 private upload.** Only needed
   if you want ClipForge to upload for you; otherwise export and upload
   yourself. Create a Google Cloud project,
   enable the YouTube Data API v3, set the OAuth consent screen to Testing
   with your account as a test user, create an OAuth client of type "Desktop
   app" and download its JSON. Then in ClipForge, Settings → YouTube channel:
   add the file and connect (you sign in on Google's page; ClipForge never
   sees your password). Then choose which Short to upload as private.

## How it has been verified

- 486 automated tests, using stand-ins for the platforms, the speech model,
  the AI and Google.
- 11.1 moment picking re-run with the real AI on Tears of Steel and the
  composed facecam video: new categories, flags, measured scores and
  moments found from movement all worked; picture quality was 10 everywhere
  on these clean films, so it is unproven on poor footage.
- Caption placement (2026-11-17): every gate Short re-rendered with captions
  at 54–66% down and lines no wider than 704 of the 740 px allowed. Frames
  checked against YouTube's control zones (right-hand buttons, title at the
  bottom): no overlap.
- The service refused to upload a real Short from a video with unconfirmed
  rights (HTTP 409, nothing sent).
- Quality checks proven on deliberately broken copies of a real Short: black
  bars, a missing sound track, a silent one and music louder than the speech
  were all caught; the original scored 100.
- End to end from one YouTube link (Tears of Steel) to an export folder of 7
  approved Shorts with their text, sidecars and rights record, using the real
  speech model and real AI. All 7 passed their checks (scores 92–100).
- Live runs with the real speech model and the real AI on: synthetic spoken
  test videos with known answers, and Tears of Steel (12 minutes of real
  dialogue, CC BY 3.0, Blender Foundation).
- Clip cuts checked by an independent script against the real word timings,
  under every duration preset, mode and splitting setting (204 clips on real
  speech, no problems).
- Captions checked frame by frame on the rendered previews: the highlight was
  on the word being said in 237 of 237 frames, and nothing showed during
  29 of 29 pauses.
- Music checked on the rendered files: 24 dB under the speech on every clip,
  the speech changed by at most 0.15 dB when music was added, and the
  unlicensed track was never used (synthetic tracks, spoken test video).
- Framing checked on a composed facecam "gaming" video and on Tears of Steel,
  by running the face model again on the rendered Shorts: the subject was in
  frame at 470 of 470 face samples, no caption covered a face in 302 frames,
  and no PART label touched one. Seven final Shorts at 1080×1920, −14.1 to
  −15.6 LUFS, peaks at −1.1 dBTP or lower.

## Known limits

- The AI that picks moments runs through the owner's Antigravity sign-in. On
  2026-12-06 Antigravity dropped `claude-sonnet-4-6` and the Gemini 3.8 tiers,
  so every "Find the best moments" stage failed ("not recognized as a known
  model"). The defaults are now `gemini-4-hydrogen-high` then `-medium` (both
  answered a live test), and if the tool stops offering the configured models,
  ClipForge falls back to the list `agy models` gives. The Gemini API-key
  route is written but has never been run.
- The AI sees still frames, not moving video or sound. Each call carries about
  28,000 tokens of fixed overhead.
- No speaker identification (voices are not recognised). Who is talking on
  screen is guessed from mouth movement while words are heard (2026-12-09).
- Framing follows faces only: the gameplay panel is a centred crop and does
  not follow the action; with two people too far apart the camera stays with
  one. Captions avoid faces, not the game's HUD. Real facecam overlays
  (rounded, transparent, keyed) are untested.
- The final render takes about 1 to 1.8 times the clip's length here.
- A face bigger than the frame (extreme close-up) is not detected, so captions
  can cover it, unnoticed by the checks.
- Titles and descriptions come from the transcript and the AI's reading of it
  and are not fact-checked; read them before publishing.
- No real music has been tested: beat finding and mood matching are measured
  on synthetic tracks only (beats within 6 ms on average, worst case 35 ms).
- About one caption word in nine on real film dialogue is flagged as one the
  speech model was unsure of; captions cannot yet be corrected by hand.
- Kick recordings cannot be downloaded; add them as files.
- YouTube allows about six uploads a day on a new Google Cloud project, and
  keeps videos uploaded through an unaudited project private; publish those
  yourself in YouTube Studio.
- This PC has no graphics card: speech-to-text runs at about ten times real
  time, so a three-hour stream takes roughly 20–40 minutes.
- This PC is short of memory: Windows' ceiling (RAM plus page file, 26 GB) was
  nearly all in use by other programs and C: had 0.17 GB free, so
  transcription of a 42-minute video failed with out-of-memory errors.
  ClipForge now splits and retries (and says plainly when there is no memory
  left), but closing programs and freeing space on C: still helps. Speech-to-text
  needs about 600 MB for a ten-minute chunk plus the model.
