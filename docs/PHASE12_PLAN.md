# Phase 12 — Performance Intelligence: audit and implementation plan

Stage 1 of the "Performance Intelligence & YouTube Growth System" brief
(2026-12-08). Nothing here is built yet. The owner decided the points in
section 3 on 2026-12-08 (section 6); the scoring formula in section 7 waits for
approval.

## 1. Where things stand (audited 2026-12-08)

**The data this phase learns from does not exist yet.** The real database
(`data\clipforge.db`) has no projects, clips or uploads; only an old project
folder (`data\projects\3`) is left on disk. No Short has been published from
ClipForge. Every stage can be built and tested with stand-ins, but the
analyzer, the learning loop and the strategy module produce nothing useful
until roughly 20–30 Shorts have been public for a week or more. Building those
stages first would mean building on guesses; the order below puts the parts
that work from day one first.

**YouTube sign-in.** `data\youtube\token.json` holds the scopes `youtube`,
`gmail.readonly` and `gmail.send`. Reading analytics needs one more,
`yt-analytics.readonly`: the owner signs in again once on Google's page, and
the YouTube Analytics API must be switched on in the owner's Google Cloud
project.

### What already exists, and what each part of the brief reuses

| Brief section | Already built | Where | Gap |
| --- | --- | --- | --- |
| 1 Performance dashboard | Counts of rendered, approved, uploaded Shorts; each clip's YouTube state (`clips.youtube`) | `youtube.py`, `api/youtube.py`, `pages/Shorts.tsx` | No metrics stored; no analytics scope; no charts |
| 2 Performance analyzer | Every editing decision is already recorded per clip: moment parts and flags, duration report, layout, caption style, hook mode, music, title, quality checks | `clips.report/.framing/.captions/.music/.final/.meta`, `moments` | Nothing joins them to results |
| 3 Potential score | Ten-part moment score (8 AI, 2 measured), editable weights, reasons, "does not predict views" wording, picture check (12 frames, on-screen text since 2026-12-08) | `moments.py`, `moment_quality.py` | No explicit parts for ending/payoff, dialogue quality, visual activity |
| 4 Hooks and story | Hook mode (story / auto / cold open teaser), Story mode lines, opening title, AI title/description/hashtags | `duration.py`, `story.py`, `title_overlay.py`, `metadata.py` | No alternatives to choose from; one title only |
| 5 Learning loop | Planned as milestone 11.8 (approved 2026-11-17, not started) | `PHASE11_PLAN.md` §11.8 | Everything |
| 6 Monetization tracker | — | — | Everything |
| 7 Content strategy | — | — | Everything; depends on 5 |
| 8 Rights | Rights record and download gate (own / licensed / creator permission); `publish_blocker` in the API and upload stage; streamer permission records with evidence and conditions | `rights.py`, `youtube.publish_blocker`, `outreach.py`, `pages/Permissions.tsx` | No "pending" or "not authorized" state, no expiry |
| 9 Publishing workflow | Manual approval, private upload, confirmed publish, owner-set posting schedule, Shorts checklist | `youtube.py`, `schedule.py` | Analytics collection and learning at the end |
| 10 Daily production | Posting schedule; Generated Shorts list | `schedule.py`, `pages/Shorts.tsx` | A single "today" view |

The "Watch-assisted visual analysis" in the brief does not exist inside
ClipForge: Watch was only used as a benchmark. ClipForge's own picture check
(`moments.py`) is the one to reuse, and the brief's "no duplicate pipelines"
rule fits that.

## 2. What the YouTube APIs can and cannot give (checked 2026-12-08)

From the official YouTube Analytics API reference:

- **Available per video:**
  - `views`: since March 2025, starts and replays of a Short;
  - `engagedViews`: plays past the first seconds, the measure YPP and average
    view duration use;
  - `averageViewDuration`, `averageViewPercentage`, `estimatedMinutesWatched`;
  - `likes`, `comments`, `shares`, `subscribersGained`, `subscribersLost`;
  - `audienceWatchRatio` by elapsed time, which gives a retention curve.
- **Not available through the API:** "Viewed vs swiped away" and "shown in
  feed" are YouTube Studio figures only. The dashboard shows them as
  unavailable, or as typed in by the owner from Studio and labelled as such.
  `engagedViews ÷ views` is a related measure but not the same thing; if shown,
  it is labelled as an estimate.
- **Delay:** Analytics data arrives one to two days late, so a Short is
  "too new to judge" for about 7 days.
- **Subscriber count:** `channels.list` gives a total rounded to three
  significant figures. `subscribersGained` / `subscribersLost` from Analytics
  are exact.
- **Quota:** the Analytics API has its own quota, separate from the 10,000
  units a day of the Data API that uploads use (1,600 units each). One report
  query a day for all videos, cached locally, is far below either limit.

**YouTube Partner Program** (YouTube Help, checked 2026-12-08):

- **Full YPP:** 1,000 subscribers and either 4,000 public watch hours in 12
  months or 10 million valid public Shorts views in 90 days.
- **Expanded (earlier) YPP:** 500 subscribers, 3 public uploads in 90 days,
  and either 3,000 watch hours in 12 months or 3 million Shorts views in 90
  days.
- **Announced change, 1 February 2027:** new applicants need 1,000 subscribers
  and either 8,000 watch hours in 365 days or 20 million Shorts views in 90
  days. Existing members keep Shorts ad revenue only while they hold 10 million
  Shorts views in 90 days.
- **"Valid public Shorts views"** is YouTube's own count. The API's
  `engagedViews` on public Shorts is the nearest measure, so the tracker labels
  its figure "estimated from engagedViews".

The thresholds change, so they are stored as settings with a "last checked"
date and a link to the source page. The tracker shows a reminder after 60
days. ClipForge does not scrape Google's pages: the brief asks for periodic
verification, and the owner (or a session like this one) checking the page is
the honest way to do it.

## 3. Decisions needed from the owner

These conflict with `CLAUDE.md` rules or with features already built, so they
need the owner's say before any code changes.

1. **Name of the score.** `CLAUDE.md` says the moment score is "an estimate,
   never a prediction", and is never worded as predicting views or virality.
   Proposal: keep the name "moment score" or call it "potential score", never
   "viral score". Every place it appears keeps "does not predict views".
2. **Three new score parts** for the brief's factors that have no part today:
   - **payoff** (AI: how strongly it ends);
   - **dialogue** (AI: clear, quotable lines);
   - **activity** (measured from the motion curve).

   The others already map: emotion; funny or surprising (entertainment,
   surprise); strong reactions (the reaction flag); storytelling (retention,
   context); context (context plus the transcript check); hook (hook);
   independence (standalone). Adding parts changes the weights, which
   `CLAUDE.md` says needs the owner: approve the parts and starting weights,
   or keep ten.
3. **New AI requests.** `CLAUDE.md` limits when the AI is asked. The hook and
   story generator (section 4 of the brief) and the performance analyzer's
   written explanations are new requests. Proposal:
   - one request per "Suggest hooks" press, covering every selected clip of a
     project;
   - one per "Explain performance" press;
   - nothing runs automatically;
   - no analytics data is sent to the AI unless the owner allows it, as
     11.8 planned.
4. **Outreach sends on its own today.** `outreach.py` has
   `auto_send: True` by default: it emails streamers from the owner's Gmail, a
   few a day, and sends a follow-up after 7 days. The brief says "do not
   introduce automatic outreach or email sending". This is existing behaviour,
   not new, but it goes against the brief. Proposal: default it to off, so each
   email is sent with the owner's click.
5. **The posting schedule publishes at set times.** `schedule.py` uploads an
   approved Short as private with a YouTube publish time. The owner set this up
   as consent to publish at that slot. The brief says "no automatic
   publishing". Proposal: keep it, since the owner turns it on and approves
   each Short, but show it plainly in the daily view as scheduled, not
   published.
6. **Rights statuses.** The brief has four: original, explicitly authorized,
   permission pending, not authorized. Today there are `own`, `licensed`,
   `creator_permission` and `unverified`. Proposal: map original → `own`,
   authorized → `licensed` or `creator_permission`, pending and not authorized
   → new values. Add nullable `rights_expires` and `rights_restrictions`
   columns, and `publish_blocker` also refuses expired permission. The
   download and publish gates stay as they are.
7. **Learning thresholds.** Proposal:
   - a pattern is shown only when each group has at least 5 Shorts that are
     7 or more days old;
   - a default change is suggested only with at least 10 per group and a
     difference that holds in most weeks;
   - nothing changes on its own.
8. **Order.** Proposal below: foundation, dashboard, monetization tracker,
   rights and daily view first (useful at once); hooks next; analyzer,
   learning loop and strategy last (they need data).

## 4. Stages

Each stage ends with tests, a real check, and the five documents brought up
to date. Sizes are rough.

### Stage 2 — Analytics foundation (one session)

- **Reuse:**
  - `youtube.py` OAuth, PKCE and token refresh;
  - `make_http`, and the `fake_google` / `no_real_google` stand-ins in
    `tests/conftest.py`;
  - the job queue, for a resumable "fetch analytics" job.
- **New:** `analytics.py`:
  - asks for `yt-analytics.readonly` (and only that) as a separate consent;
  - fetches per-video metrics for ClipForge's own uploads in one batched query;
  - fetches channel totals and the daily views and subscribers series;
  - caches the results.
- **Database (new tables, which `create_all` adds without touching existing
  data):**
  - `video_stats`: clip_id, video_id, fetched_at, day, metrics JSON, and for
    each metric whether it is actual, estimated or unavailable;
  - `channel_stats`: day, metrics JSON.

  Plus a setting `analytics_enabled`, off by default.
- **API:**
  - `POST /api/analytics/connect`;
  - `POST /api/analytics/fetch`;
  - `GET /api/analytics/summary`;
  - `DELETE /api/analytics`, which deletes all stored metrics.
- **Risks:**
  - the owner's Google Cloud project must have the Analytics API on;
  - a revoked grant;
  - metrics missing for very new or private videos.
- **Tests:**
  - a fake Analytics API: normal answers, missing metrics, quota errors,
    revoked consent;
  - nothing is fetched while collection is off;
  - deleting removes everything.

### Stage 3 — Performance Intelligence page (one session)

- **Reuse:** the existing navigation and the `ui.tsx` cards and tables.
  Charts are hand-made SVG, with no new chart library.
- **New:** a "Performance" page.
  - Cards: generated, approved and published counts; total views and
    engagedViews; subscribers gained; average views per Short; average
    percentage viewed; average view duration; likes and comments.
  - Best and worst Shorts by views per day public.
  - Trends over time.
  - Every number carries an "actual", "estimated" or "unavailable" tag, and
    Shorts under 7 days old are marked "too new".
- **Tests:** API shape; labels present; nothing shown when there is no data.
  Checked in the browser with the `clipforge-test` server and fake data.

### Stage 4 — Monetization tracker, rights states, daily view (one to two sessions)

- **Monetization tracker:**
  - thresholds as settings, with the source link and "last checked" date;
  - progress, what remains, days left in the rolling 90 days and the daily
    views needed;
  - the wording says reaching the numbers does not mean acceptance.
- **Rights states:** decision 6; nullable columns via `add_missing_columns`;
  `publish_blocker` and the upload stage refuse expired or unauthorized
  material.
- **Daily view:**
  - the best unused candidates (by moment score);
  - clips awaiting review, Shorts ready to approve, scheduled posts, and
    recent results;
  - a target of up to 3 a day, shown as a target, never a quota.
- **Tests:** the threshold arithmetic and the 90-day window; the expiry
  gate in both places; the daily-view queries.

### Stage 5 — Hook and story suggestions; explainable score (one to two sessions)

- **Reuse:**
  - `metadata.py`'s single batched AI request and credit lines by code;
  - Story mode's editor;
  - the opening title;
  - Smart Duration for start and end.
- **New:** "Suggest hooks" on selected clips, as one AI request. It returns:
  - 3 opening hooks, 3 titles, 2 caption approaches;
  - a story summary, a suggested ending, and "why keep watching".

  Each is editable before rendering. Suggested edges go through Smart Duration,
  never straight from the AI. Titles pass the existing checks and a new "no
  clickbait" rule: no claims the clip does not show. If decision 2 is
  approved, the three new score parts arrive here.
- **Tests:** a stand-in AI; edges validated; links removed; owner edits kept;
  no AI call during cutting or rendering.

### Stage 6 — Analyzer and learning loop (two sessions; useful only with data)

- **Data:**
  - a "decisions" record per published Short, from what is already stored:
    category, the score and its parts, hook mode, the first 3 seconds'
    transcript, duration, layout, caption preset, music, title overlay and
    quality score;
  - joined with its metrics at 7 and 28 days.
- **Reports:**
  - group comparisons with medians, ranges and counts;
  - a correlation of each score part with the results;
  - first-3-second retention from `audienceWatchRatio`.
  - Shown only above the thresholds in decision 7, and worded "Shorts that
    ... have had higher ... (n = 12 against 9); correlation, not cause".
- **Learning:**
  - suggested weight or default changes shown as a before/after for the owner
    to apply or ignore;
  - every change kept in a history with its evidence;
  - an optional AI explanation of the patterns, sent only with consent.
- **Tests:** the grouping maths; minimum samples; no automatic change; a
  history entry for every applied change.

### Stage 7 — Content strategy, testing and Windows check (one session)

- **Strategy:** recommendations from the Stage 6 groups:
  - which categories, creators and layouts to make more of, or stop;
  - one experiment at a time (for example, a cold-open hook on alternate
    Shorts for two weeks) with its result recorded.
- **Testing and Windows check:** the full test suite; `npm run build`;
  launcher start; a browser check of every new page on the test server; the
  real sign-in for analytics done by the owner.

## 5. Not in this phase

- Automatic publishing, outreach or setting changes.
- Any paid API.
- Scraping YouTube Studio.
- TikTok or Reels.
- Promises of views or earnings.
- AI-written performance claims without data.

## 6. Owner's decisions (2026-12-08)

1. Name stays **Moment Score**; never "viral score".
2. Payoff, dialogue and on-screen activity are added, but only after the owner
   approves the formula and weights in section 7. Nothing in the scoring
   changes silently.
3. "Suggest Hooks" and "Explain Performance" approved, each only by the owner's
   press. No analytics data goes to an AI provider without explicit consent
   for that request.
4. Automatic streamer outreach is switched off completely. No automatic
   emails, scheduled follow-ups or background sending. Every email needs the
   owner's click.
5. The posting schedule and manual publishing approval stay as they are.
6. Permission pending and not authorized statuses, expiry and usage
   restrictions are added. Publishing is blocked when authorization is
   missing, invalid or expired.
7. Learning thresholds: 5 Shorts per group for early insights, 10 for a
   suggested settings change. Never applied automatically.
8. Implementation order as proposed.

Also required:

- keep all of Phase 11;
- no duplicate features;
- never delete or overwrite project data;
- backward-compatible migrations, after checking the real database path;
- no invented metrics;
- publishing and outreach stay manual;
- official YPP thresholds as settings with source links, keeping entry
  requirements apart from ongoing Shorts revenue eligibility;
- one stage at a time, tested and shown to the owner before the next.

## 7. Proposed Moment Score formula (for approval; not applied)

### Today

For each moment, every part it has, `v` (0–10), is combined with weights `w`
that sum to 1. A part the moment does not have is left out, not counted as 0:

```
Moment Score = round( Σ w_k · v_k  /  Σ w_k  × 10 )      (0–100; sums over the parts the moment has)
```

Context is the average of the AI's view and the transcript check. Audio and
visual quality are measured by code, and the other parts are judged by the AI.

### Proposed: three new parts

| Part | Source | Meaning (as told to the AI or computed) | Left out when |
| --- | --- | --- | --- |
| **payoff** | AI, in the same requests as today's parts | How strongly the clip ends: a punchline, a result, a reaction. Low if it fades out or is cut before the result. | — |
| **dialogue** | AI, same requests | Clear, quotable lines worth hearing. | The moment has the "no dialogue" flag (fewer than four words), so wordless moments are not marked down |
| **activity** | Measured by code from the motion curve already stored (`video_signals.json`) | `r` = average motion inside the moment ÷ the video's median motion; `activity = clamp(round(5 + 2.5 · log2 r), 0, 10)`, rounded half up: r = 1 → 5 (usual for this video), 2 → 8, 4 → 10, ½ → 3, ¼ → 0 | No motion curve |

Activity is relative to the same video, so a calm talking video is not marked
down against a racing game: moments are ranked within their own video.

### Weights

No new AI request is needed: the two AI parts are asked for in the
moment-picking and picture-check requests that already run. Existing moments
get the new parts only when the owner presses "Pick moments again".

The rule: the three new parts get 0.08 (payoff), 0.04 (dialogue) and 0.03
(activity), 0.15 in all. Every existing weight is multiplied by 0.85, so the
existing parts keep exactly the same ratios to each other. Weights are
normalised to sum to 1, as today.

| Part | Default today | Default proposed | **Your saved weights today** | **Yours, proposed** |
| --- | --- | --- | --- | --- |
| entertainment | 0.18 | 0.1530 | 0.1628 | 0.1384 |
| emotion | 0.13 | 0.1105 | 0.1008 | 0.0857 |
| surprise | 0.13 | 0.1105 | 0.1008 | 0.0857 |
| retention | 0.11 | 0.0935 | 0.2171 | 0.1845 |
| context | 0.10 | 0.0850 | 0.0775 | 0.0659 |
| replay | 0.07 | 0.0595 | 0.0775 | 0.0659 |
| standalone | 0.09 | 0.0765 | 0.0698 | 0.0593 |
| hook | 0.09 | 0.0765 | 0.1163 | 0.0989 |
| audio_quality | 0.05 | 0.0425 | 0.0388 | 0.0330 |
| visual_quality | 0.05 | 0.0425 | 0.0388 | 0.0330 |
| **payoff** | — | 0.0800 | — | 0.0800 |
| **dialogue** | — | 0.0400 | — | 0.0400 |
| **activity** | — | 0.0300 | — | 0.0300 |
| Sum | 1.00 | 1.00 | 1.00 | 1.00 |

"Your saved weights" are the ones stored in the real database
(`data\clipforge.db`, setting `score_weights`), read from a copy on
2026-12-08. Today, if a weight is missing, `clean_weights` would fill it with
its default and re-normalise, which would shrink your custom weights by a
different amount. The change therefore applies the 0.85 rule to saved weights
once, records that it did, and shows it in Settings.

### Example (made-up part values, computed by the scoring code with your weights)

| Part | Value |
| --- | --- |
| entertainment | 8 |
| emotion | 7 |
| surprise | 7 |
| retention | 8 |
| context | 7 |
| replay | 6 |
| standalone | 8 |
| hook | 9 |
| audio_quality | 7 |
| visual_quality | 9 |
| payoff | 8 |
| dialogue | 6 |
| activity | 7 |

| Case | Calculation | Score |
| --- | --- | --- |
| Today (10 parts, your weights) | 7.6838 ÷ 1.0002 × 10 | **77** (76.82) |
| Proposed, same moment scored before the change (10 parts) | the 0.85 cancels out | **77** (76.82): unchanged |
| Proposed, all 13 parts | (0.85 × 7.6838 + 0.08·8 + 0.04·6 + 0.03·7) ÷ 1.0003 × 10 | **76** (76.20) |
| Proposed, no speech (dialogue left out) | as above without dialogue, divided by 0.9603 | **77** (76.87) |
| Proposed, but payoff 3 (a weak ending) | | **72** (72.20) |

With the default weights the same moment scores 76 today, 76 under the
proposal with ten parts, and 75 with all thirteen.

**What this changes in practice:**

- a weak ending now costs a moment about 4–5 points;
- dialogue and activity move a score by at most about 2–3 points each;
- old moments keep their scores until they are picked again.

**Wording:** every place the score appears keeps "an estimate to rank moments
against each other; it does not predict views". Each part shows "AI" or
"measured" and its reason, as today.

## 8. Final implementation checklist

Each stage ends with: the tests for that stage plus the full suite;
`npm run build` if the frontend changed; a browser check on the
`clipforge-test` server (port 8799, data in `D:\tmp\cf_dev_data`, never the
real `data\`); the five documents updated; and a report to the owner
before the next stage starts. The owner commits and pushes.

**Before any schema change (each stage):**

- [ ] Confirm the real database path from `Settings` (`data\clipforge.db` in the
      repository; `--data-dir` overrides it). Back it up to
      `data\backups\clipforge-<date>.db` (WAL included) before first starting
      the new code against it.
- [ ] New tables only, plus new nullable columns via `add_missing_columns`.
      No column is dropped, renamed or rewritten. A test opens a copy of a
      database from the previous version and checks every row is still there.

**Stage 2 — Outreach safety and analytics foundation**

- [x] Outreach: remove the background sender and the scheduled follow-up;
      `auto_send` is no longer read (a saved `true` is ignored). Follow-ups
      become "due" reminders with a Send button. Tests: nothing is sent
      without an explicit send request; a saved `auto_send: true` sends
      nothing.
- [x] `analytics.py`: separate consent for `yt-analytics.readonly`, with the
      existing PKCE sign-in reused; batched per-video and channel queries;
      caching (one fetch a day at most unless the owner presses Refresh);
      resumable as a job.
- [x] Tables `video_stats` and `channel_stats`; setting `analytics_enabled`
      (off by default).
- [x] Each metric stored as actual, estimated or unavailable; "viewed vs swiped
      away" is unavailable through the API and is never estimated silently.
- [x] API: connect, fetch, summary, delete-all.
- [x] Tests with a fake Analytics API: normal answers, missing metrics, quota
      errors, revoked consent, collection off, delete-all. `no_real_google`
      still blocks real calls.

**Stage 3 — Performance Intelligence page**

- [x] A new "Performance" page in the existing navigation, reusing `ui.tsx`;
      SVG charts, no new library.
- [x] Cards, best and worst, trends; "actual", "estimated" or "unavailable" on
      every figure; "too new" under 7 days; an empty state with no data.
- [x] Tests on the API shape; a browser check with fake data on the test
      server.

**Stage 4 — Monetization tracker, rights states, daily view**

- [x] Thresholds as settings with source links and a "last checked" date,
      shown in two separate groups:
      - **YPP entry:** full and expanded, today's and from 1 Feb 2027 for new
        applicants;
      - **ongoing Shorts revenue eligibility:** 10M Shorts views in 90 days
        from 1 Feb 2027.
- [x] Progress, what remains, days left in the 90 days, and daily views
      needed. Views are labelled "estimated from engagedViews". The text says
      that reaching the numbers does not mean acceptance.
- [x] Rights:
      - new statuses `pending` and `not_authorized`;
      - nullable `rights_expires` and `rights_restrictions`;
      - `publish_blocker` and the upload stage refuse missing, invalid,
        pending, unauthorized or expired permission;
      - the download gate is unchanged.
      Tests in both places.
- [x] Daily view:
      - candidates, review queue, ready to approve, scheduled (marked
        "scheduled", not "published");
      - recent results;
      - a target of up to 3 a day, shown as a target.

**Stage 5 — Suggest Hooks, and the new score parts (after section 7 is approved)**

- [x] "Suggest Hooks": one AI request per press, for the project's selected
      clips. It returns 3 hooks, 3 titles, 2 caption approaches, a summary, an
      ending and "why keep watching". All are editable. Edges go through Smart
      Duration. Credit lines are added by code and links removed. A no-
      clickbait rule.
- [x] Payoff, dialogue and activity exactly as approved in section 7. Saved
      weights migrated once with the 0.85 rule and recorded. Old moments are
      unchanged until picked again.
- [x] Tests:
      - the formula against the section 7 example (76.82, 76.20, 76.87,
        72.20);
      - the migration of saved weights;
      - no AI call while cutting or rendering.

**Stage 6 — Explain Performance and the learning loop**

- [x] A decision record per published Short, built from data already stored,
      joined with its metrics at 7 and 28 days.
- [x] First-3-second retention from `audienceWatchRatio` (built 2026-12-08,
      after the stages: one query per Short with views).
- [x] Group reports at 5 or more per group; suggestions at 10 or more; worded as
      correlation, not cause; sample sizes shown.
- [x] Suggested changes shown as before and after, applied only by the owner,
      and kept in a history with their evidence.
- [x] "Explain Performance": a consent dialog that lists exactly what will be
      sent, before any request.
- [x] Tests: grouping maths, thresholds, no automatic change, history,
      consent.

**Stage 7 — Content strategy and Windows check**

- [x] Recommendations and one experiment at a time, from Stage 6 data only.
- [x] Full suite, `npm run build`, browser check of every new page on the test
      server.
- [ ] Start from `clipforge.cmd` on the owner's machine, and the owner's real
      analytics sign-in (both the owner's to do; never done from a session).

## 9. Progress

| Stage | State |
| --- | --- |
| 1 Audit and plan | Done 2026-12-08 |
| Scoring formula (section 7) | Approved 2026-12-08, with the safeguards below; built in Stage 5 |
| 2 Outreach safety, analytics foundation | Built 2026-12-08; waiting for the owner's review (results below) |
| 3 Performance page | Built 2026-12-08 |
| 4 Monetization, rights states, daily view | Built 2026-12-08 |
| 5 Suggest hooks; score model 2 | Built 2026-12-08; model 1 stays the default until the owner switches |
| 6 Learning loop, Explain Performance | Built 2026-12-08 |
| 7 Strategy, experiments, checks | Built 2026-12-08; real analytics sign-in and launcher start left to the owner |

**Scoring safeguards (owner, 2026-12-08), for Stage 5:**
1. The migration never overwrites the owner's customised weights. They are
   scaled by 0.85 once, and the pre-change values are kept.
2. Payoff 0.08, dialogue 0.04, activity 0.03; existing weights × 0.85.
3. Before the new model becomes the default, a benchmark on the same test
   videos shows old against new scores, the rankings, and examples where a
   ranking changes.
4. Activity stays a supporting factor. Missing or unreliable motion data
   leaves it out; it is never a guess.
5. A test proves missing dialogue is left out, not counted as zero.
6. The original model stays selectable, for comparison and rollback.
7. The real database is backed up (WAL included) before any schema change.
   Development tests never run against it.

**Stage 2 results (2026-12-08):**
- Outreach: `gmail.send` is reached only from `POST /streamers/{id}/send`
  and `POST /streamers/{id}/followup`. Three days of background rounds send
  nothing; a stored `auto_send: true` sends nothing and is kept unread (the
  owner's real settings hold `auto_send: true`).
- Analytics: 11 tests against a fake Analytics API (normal, missing metrics,
  refused optional metrics, quota, revoked consent, scope not granted,
  collection off, once a day, delete-all, too-new, real Google blocked).
  Not yet tried against the owner's real channel.
- Database: automatic checked backup before any schema change (WAL included);
  3 tests. Real database `data\clipforge.db` (4 MB still in its WAL) was copied
  file by file to `D:	mp\cf_migration_check` and upgraded there: only
  `video_stats` and `channel_stats` added, every row and all four settings
  identical, integrity ok. The real files' checksums are unchanged.
- Full suite: 600 passed (11 min). Dashboard builds; Permissions page checked
  in the browser on the test data folder.

**Stages 3–7 results (2026-12-08):**
- Performance page (cards, trends, best and worst, every Short, monetization
  tracker) with "actual / estimated / unavailable" on every figure; 5 + 6 tests.
- Rights: `pending` and `not_authorized`, "valid until" and conditions;
  publishing refused for missing, pending, refused, invalid or expired
  permission in `publish_blocker`, the upload stage, scheduling and export;
  about 20 tests. Download gate unchanged.
- Daily view on the Dashboard ("Today"): candidates, review, ready, scheduled,
  recent; a target the owner sets, never a quota.
- Suggest hooks: one AI request per press; links removed; clickbait titles not
  offered; edges placed by Smart Duration; nothing applied until chosen; 7 tests.
- Score model 2 (section 7) beside model 1: 13 tests, including the section 7
  numbers, missing dialogue left out (not zero), unreliable motion leaving
  activity out, the owner's weights never overwritten, and switching back
  restoring every score exactly. Model 1 stays in use until the owner chooses
  model 2 in Settings. Benchmark on copies of the test databases:
  [PHASE12_BENCHMARK.md](PHASE12_BENCHMARK.md). It covers activity only:
  payoff and dialogue need "Pick moments again" under model 2, which asks the
  AI, and was not run.
- Learning loop (`learning.py`, `/api/learning`): decision records with figures
  at 7 and 28 days, group reports (5+ per side), rank correlations of score
  parts (10+), suggestions (10+ per side) applied only by the owner, history
  with evidence and revert, the same evidence never offered twice; "Explain
  Performance" sends only the previewed text, after a tick-box consent, and
  refuses if the figures changed. Strategy (make more / fewer) and one
  experiment at a time. 9 tests. Browser check with made-up figures in the
  test data folder: apply, revert, consent preview (no titles, ids or names in
  it). The AI buttons were not pressed on the test server, since it would
  reach the real provider.
- Fixed on the way: a "Minimum viral score" label renamed "Minimum Moment Score".
- Not done: the owner's real analytics sign-in (first-3-second retention was
  built afterwards, 2026-12-08, see the checklist above); a
  benchmark of payoff and dialogue with the real AI.
- Full suite after Stages 3–7: 655 passed (17 min).
