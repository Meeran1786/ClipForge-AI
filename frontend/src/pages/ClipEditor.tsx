import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, LAYOUT_LABEL, type CaptionStyle, type Clip, type ClipPeople, type Layout, type Project } from '../api'
import { CaptionStyleForm } from '../components/CaptionStyleForm'
import { QualityList, ScoreBadge } from '../components/Quality'
import { HooksPanel } from '../components/HooksPanel'
import { StoryPanel } from '../components/StoryPanel'
import { TitlePanel } from '../components/TitlePanel'
import { ThumbnailPanel } from '../components/ThumbnailPanel'
import { CaptionWords } from '../components/CaptionWords'
import { ClipEditPanel } from '../components/ClipEditPanel'
import { CATEGORY_LABEL, clipName, duration as clock } from '../format'
import { Badge, Empty, ErrorNote, JobPanel, PageHeader, Section, Spinner } from '../ui'

const CHECK_LABEL: Record<string, string> = {
  first_caption_on_time: 'First caption appears with the first word',
  last_word_shown_in_full: 'Last word stays on screen until it is said',
  no_caption_ends_before_its_words: 'No line disappears before it is spoken',
  no_caption_lingers: 'No line hangs around after it is spoken',
  every_word_once: 'Every spoken word shown once, in order',
  clear_of_part_label: 'Clear of the top of the frame (Part label)',
  clear_of_platform_buttons: 'Clear of YouTube’s buttons and title',
  fits_the_width: 'Each line fits the width',
  speech: 'Speech',
  captions: 'Captions',
}

export function clipLabel(c: Clip) {
  return `${clipName(c.rank)}${c.parts > 1 ? ` · Part ${c.part}/${c.parts}` : ''} · ${c.duration.toFixed(0)} s`
}

function MusicPanel({ project, clip, busy }: { project: Project; clip: Clip; busy: boolean }) {
  const qc = useQueryClient()
  const tracks = useQuery({ queryKey: ['tracks'], queryFn: api.tracks })
  const music = clip.music
  const choose = useMutation({
    mutationFn: (v: { mode: 'auto' | 'none' | 'track'; trackId?: number }) =>
      api.setClipMusic(project.id, clip.id, v.mode, v.trackId),
    onSuccess: (updated) => {
      qc.setQueryData(['project', project.id], (old: Project | undefined) => (old ? { ...old, status: 'processing' as const } : old))
      void qc.invalidateQueries({ queryKey: ['project', project.id] })
      void qc.invalidateQueries({ queryKey: ['jobs', project.id] })
      void qc.invalidateQueries({ queryKey: ['clips', project.id] })
      return updated
    },
  })
  const value = music?.used ? `track:${music.track_id}` : music?.mode === 'manual' ? 'none' : 'auto'
  const m = music?.measured

  return (
    <Section title="Music for this clip" aside={music?.used ? <Badge tone="info">{music.mood ?? 'chosen by hand'}</Badge> : <Badge>No music</Badge>}>
      <label className="label" htmlFor="clip-music">
        Track
      </label>
      <select
        id="clip-music"
        className="input"
        value={value}
        disabled={busy || choose.isPending}
        onChange={(e) => {
          const v = e.target.value
          if (v === 'auto') choose.mutate({ mode: 'auto' })
          else if (v === 'none') choose.mutate({ mode: 'none' })
          else choose.mutate({ mode: 'track', trackId: Number(v.slice(6)) })
        }}
      >
        <option value="auto">Automatic: let ClipForge choose</option>
        <option value="none">No music for this clip</option>
        {(tracks.data ?? []).map((t) => (
          <option key={t.id} value={`track:${t.id}`} disabled={!t.usable}>
            {t.title}
            {t.moods.length ? ` · ${t.moods.join(', ')}` : ''}
            {t.usable ? '' : ' (licence details missing)'}
          </option>
        ))}
      </select>
      {clip.parts > 1 && (
        <p className="hint">This applies to every part of this moment, so connected parts keep the same music.</p>
      )}
      {choose.isError && (
        <div className="mt-3">
          <ErrorNote>{choose.error.message}</ErrorNote>
        </div>
      )}

      <p className="mt-4 text-sm leading-relaxed text-soft">{music?.reason ?? 'Music is chosen when the clip is rendered.'}</p>
      {music?.used && (
        <dl className="mt-3 space-y-1 text-sm">
          <div className="flex justify-between gap-3">
            <dt className="text-soft">Plays from</dt>
            <dd className="tabular-nums">{clock(music.offset ?? 0)} into the track{music.loop ? ', repeating' : ''}</dd>
          </div>
          <div className="flex justify-between gap-3">
            <dt className="text-soft">Beat</dt>
            <dd className="max-w-[60%] text-right">
              {music.beat
                ? `A ${music.beat.kind === 'downbeat' ? 'bar line' : 'beat'} falls on the key moment at ${clock(music.beat.anchor)}`
                : (music.beat_note ?? '—')}
            </dd>
          </div>
          {m && m.gap_db != null && (
            <div className="flex justify-between gap-3">
              <dt className="text-soft">Under the speech</dt>
              <dd className={`tabular-nums ${m.ok ? 'text-good' : 'text-bad'}`}>
                {m.gap_db.toFixed(0)} dB {m.ok ? '✓' : `✕ (needs ${m.required_gap_db} dB or more)`}
              </dd>
            </div>
          )}
          {m && m.gap_db == null && (
            <div className="flex justify-between gap-3">
              <dt className="text-soft">Under the speech</dt>
              <dd className="text-soft">Nobody speaks here</dd>
            </div>
          )}
          <div className="flex justify-between gap-3">
            <dt className="text-soft">Licence</dt>
            <dd className="max-w-[60%] text-right">{music.licence_name} · {music.source}</dd>
          </div>
        </dl>
      )}
      {music?.used && music.credit && (
        <p className="mt-3 rounded-md border border-accent/30 bg-accent/10 px-3 py-2 text-xs leading-relaxed text-accent">
          This licence needs credit. Add to the description: “{music.credit}”
        </p>
      )}
    </Section>
  )
}

export function useStartedJob(project: Project) {
  const qc = useQueryClient()
  return () => {
    qc.setQueryData(['project', project.id], (old: Project | undefined) => (old ? { ...old, status: 'processing' as const } : old))
    void qc.invalidateQueries({ queryKey: ['project', project.id] })
    void qc.invalidateQueries({ queryKey: ['jobs', project.id] })
    void qc.invalidateQueries({ queryKey: ['clips', project.id] })
  }
}

function FramingPanel({ project, clip, busy }: { project: Project; clip: Clip; busy: boolean }) {
  const started = useStartedJob(project)
  const f = clip.framing
  const choose = useMutation({
    mutationFn: (layout: Layout) => api.setClipLayout(project.id, clip.id, layout),
    onSuccess: started,
  })
  const caps = clip.captions
  const scene = useQuery({ queryKey: ['scene', project.id, f?.layout ?? null], queryFn: () => api.scene(project.id), enabled: !!f })
  const mine = scene.data?.clips.find((c) => c.id === clip.id)
  const tr = mine?.transitions
  const count = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`
  return (
    <Section title="Framing" aside={f ? <Badge tone="info">{f.layout_label}</Badge> : <Badge>Not framed yet</Badge>}>
      <label className="label" htmlFor="clip-layout">
        Layout
      </label>
      <select
        id="clip-layout"
        className="input"
        value={f?.requested ?? 'auto'}
        disabled={busy || choose.isPending || !f}
        onChange={(e) => choose.mutate(e.target.value as Layout)}
      >
        <option value="auto">Project setting ({LAYOUT_LABEL[project.options.layout]})</option>
        {(['stacked', 'full', 'split', 'facecam_inset', 'reaction'] as Layout[]).map((l) => (
          <option key={l} value={l}>
            {LAYOUT_LABEL[l]}
          </option>
        ))}
      </select>
      {clip.parts > 1 && <p className="hint">This applies to every part of this moment, so connected parts match.</p>}
      {choose.isError && (
        <div className="mt-3">
          <ErrorNote>{choose.error.message}</ErrorNote>
        </div>
      )}
      {f && (
        <ul className="mt-4 space-y-1.5 text-sm leading-relaxed text-soft">
          <li>{f.reason}</li>
          <li>{f.subject.note}</li>
          {f.follow && <li>The camera follows the face smoothly and cuts with the scene.</li>}
          {f.follows_speaker && (
            <li>When two people do not fit in the frame together, the camera goes to whoever seems to be speaking
              (the speaker guess below).</li>
          )}
          {f.zoom_at != null && <li>Pushes in on the key moment at {clock(f.zoom_at)}.</li>}
          {mine?.people && (
            <li>
              People (measured, in sampled frames): {mine.people.usual_people === mine.people.most_people
                ? `${mine.people.usual_people} on screen`
                : `usually ${mine.people.usual_people}, up to ${mine.people.most_people}`}
              {mine.people.tracks.length > 0 && `; ${count(mine.people.tracks.length, 'face')} followed through the clip`}.
            </li>
          )}
          {mine?.people?.speakers && <SpeakerLine people={mine.people} />}
          {tr && scene.data?.video.measured && (
            <li>
              In this clip: {count(tr.cuts.length, 'scene change')}, {count(tr.fades.length, 'fade')},{' '}
              {count(tr.camera_moves.length, 'sudden camera move')} (measured; the AI is not asked).
            </li>
          )}
          {scene.data?.video.note && <li className="text-faint">{scene.data.video.note}</li>}
          {caps?.moved && <li className="text-accent">{caps.moved}</li>}
          {caps?.label && (
            <li>
              “{caps.label.text}” shows for the first 2.5 s at the {caps.label.where}, clear of faces and captions.
            </li>
          )}
          {caps?.tag && <li>The credit “{caps.tag.text}” stays on screen at the {caps.tag.where}.</li>}
        </ul>
      )}
    </Section>
  )
}

function SpeakerLine({ people }: { people: ClipPeople }) {
  const who = people.speakers!
  if (!who.available) return <li className="text-faint">Who speaks: {who.note}</li>
  // a face is named by where it sits, left to right, among the faces followed in this clip
  const order = [...people.tracks].sort((a, b) => a.box[0] + a.box[2] / 2 - (b.box[0] + b.box[2] / 2))
  const place = (id: number) => {
    if (order.length < 2) return 'the face on screen'
    const i = order.findIndex((t) => t.id === id)
    return i === 0 ? 'the face on the left' : i === order.length - 1 ? 'the face on the right' : `face ${i + 1} from the left`
  }
  const named = who.by_track.filter((t) => t.seconds > 0).sort((a, b) => b.seconds - a.seconds)
  return (
    <li>
      Who speaks (a guess from mouth movement while words are heard; the AI is not asked):{' '}
      {named.length
        ? named.map((t) => `${place(t.track)} ${Math.round(t.share * 100)}% of the speech`).join(', ')
        : 'no face could be matched to the speech'}
      . <span className="text-faint">{who.note}</span>
    </li>
  )
}

export function FinalPanel({ project, clip, busy }: { project: Project; clip: Clip; busy: boolean }) {
  const qc = useQueryClient()
  const started = useStartedJob(project)
  const render = useMutation({ mutationFn: () => api.renderFinal(project.id, [clip.id]), onSuccess: started })
  const review = useMutation({
    mutationFn: (v: { review: Clip['review']; override?: boolean }) =>
      api.reviewClip(project.id, clip.id, v.review, v.override),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['clips', project.id] })
      void qc.invalidateQueries({ queryKey: ['shorts'] })
    },
  })
  const fin = clip.final
  const approved = clip.review === 'approved'
  return (
    <Section
      title="Final Short"
      aside={fin?.exists ? <Badge tone={fin.passed ? 'good' : 'bad'}>{fin.passed ? 'Ready' : 'A check failed'}</Badge> : null}
    >
      <div className="mb-4 rounded-md border border-line px-3 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm text-soft">Your decision</span>
          {approved ? (
            <Badge tone="good">{clip.overridden ? 'Approved anyway' : 'Approved'}</Badge>
          ) : clip.review === 'rejected' ? (
            <Badge>Rejected</Badge>
          ) : (
            <Badge tone="warn">Waiting for you</Badge>
          )}
          {!approved &&
            (clip.valid ? (
              <button
                className="btn btn-primary h-8 px-3"
                disabled={review.isPending}
                onClick={() => review.mutate({ review: 'approved' })}
              >
                Approve
              </button>
            ) : (
              <button
                className="btn btn-danger h-8 px-3"
                disabled={review.isPending}
                onClick={() => review.mutate({ review: 'approved', override: true })}
                title="Use this clip even though it did not pass the checks"
              >
                Approve anyway
              </button>
            ))}
          {clip.review !== 'rejected' && (
            <button className="btn h-8 px-3" disabled={review.isPending} onClick={() => review.mutate({ review: 'rejected' })}>
              Reject
            </button>
          )}
          {clip.review !== 'pending' && (
            <button
              className="text-xs text-soft hover:text-ink"
              disabled={review.isPending}
              onClick={() => review.mutate({ review: 'pending' })}
            >
              Undo
            </button>
          )}
        </div>
        {!clip.valid && !approved && (
          <p className="mt-2 text-xs leading-relaxed text-bad">
            {clip.report.no_fit ?? 'This clip did not pass the checks for a complete ending.'} Approving it anyway
            uses it as it is.
          </p>
        )}
        {review.isError && (
          <div className="mt-2">
            <ErrorNote>{review.error.message}</ErrorNote>
          </div>
        )}
      </div>
      {fin?.exists ? (
        <>
          <dl className="space-y-1 text-sm">
            <div className="flex justify-between gap-3">
              <dt className="text-soft">File</dt>
              <dd className="max-w-[65%] truncate text-right" title={fin.name}>{fin.name}</dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-soft">Picture</dt>
              <dd className="tabular-nums">
                {fin.width}×{fin.height}, {fin.fps} fps, {(fin.size_bytes / 1e6).toFixed(1)} MB
              </dd>
            </div>
            {fin.loudness.lufs != null && (
              <div className="flex justify-between gap-3">
                <dt className="text-soft">Loudness</dt>
                <dd className="tabular-nums">
                  {fin.loudness.lufs.toFixed(1)} LUFS, peak {fin.loudness.true_peak?.toFixed(1)} dBTP
                </dd>
              </div>
            )}
          </dl>
          {fin.qc && (
            <div className="mt-3 space-y-2">
              <ScoreBadge q={fin.qc} />
              <QualityList q={fin.qc} />
            </div>
          )}
          {clip.meta && (
            <p className="mt-3 text-sm">
              <span className="text-soft">Title:</span> {clip.meta.title}{' '}
              <Link to="/shorts" className="text-xs text-accent hover:underline">
                Edit text and export
              </Link>
            </p>
          )}
          <div className="mt-4 flex flex-wrap gap-3">
            <a className="btn btn-primary" href={`/api/projects/${project.id}/clips/${clip.id}/final?download=1`}>
              Download
            </a>
            <button className="btn" disabled={busy || render.isPending} onClick={() => render.mutate()}>
              Render again
            </button>
          </div>
        </>
      ) : (
        <>
          <p className="text-sm text-soft">
            {approved
              ? 'Renders this clip at 1080×1920 with its framing, captions and music, levelled to YouTube’s loudness.'
              : 'Approve this clip above first; only approved clips are rendered as final Shorts.'}
          </p>
          <button className="btn btn-primary mt-3" disabled={!approved || busy || render.isPending} onClick={() => render.mutate()}>
            {render.isPending ? 'Starting…' : 'Render final Short'}
          </button>
        </>
      )}
      {render.isError && (
        <div className="mt-3">
          <ErrorNote>{render.error.message}</ErrorNote>
        </div>
      )}
    </Section>
  )
}

/** Which panels a page shows: the Clip editor has them all; the two studios one job each, on the same clip. */
export type EditorView = 'all' | 'captions' | 'thumbnail' | 'studio'

const VIEWS: Record<EditorView, { title: string; subtitle: string; empty: string }> = {
  all: { title: 'Clip editor', subtitle: "Each clip's framing, captions, music and final 1080×1920 render.",
         empty: 'Pick a project above to edit its clips.' },
  captions: { title: 'Captions studio', subtitle: 'The words on screen: style, key words, translation, and the checks on timing and placement.',
              empty: 'Pick a project above to work on its captions.' },
  thumbnail: { title: 'Thumbnail studio', subtitle: 'The title and the thumbnail for each Short: frames from the real video, text and your brand.',
               empty: 'Pick a project above to make its titles and thumbnails.' },
  studio: { title: 'Agent Studio', subtitle: 'Say what you want, read the plan, then change any piece by hand. A clip changes only when you apply an edit.',
            empty: 'Pick a project above to plan and edit one of its clips.' },
}

function Editor({ project, clips, clipId, view }: { project: Project; clips: Clip[]; clipId: number; view: EditorView }) {
  const all = view === 'all'
  const captions = all || view === 'captions'
  const thumb = all || view === 'thumbnail'
  const qc = useQueryClient()
  const [, setParams] = useSearchParams()
  const videoRef = useRef<HTMLVideoElement>(null)
  const [time, setTime] = useState(0)
  const [draft, setDraft] = useState<CaptionStyle>(project.options.caption_style)
  const jobs = useQuery({ queryKey: ['jobs', project.id], queryFn: () => api.jobs(project.id) })
  const job = jobs.data?.[0]
  const busy = job?.status === 'running' || job?.status === 'queued' || job?.status === 'paused'

  useEffect(() => setDraft(project.options.caption_style), [project.options.caption_style])

  const save = useMutation({
    mutationFn: () => api.updateCaptions(project.id, draft),
    onSuccess: (updated) => {
      qc.setQueryData(['project', project.id], updated)
      void qc.invalidateQueries({ queryKey: ['jobs', project.id] })
    },
  })

  const clip = clips.find((c) => c.id === clipId) ?? clips[0]
  const caps = clip.captions
  const dirty = JSON.stringify(draft) !== JSON.stringify(project.options.caption_style)
  const activeLine = caps?.lines.findIndex((l) => l.start <= time && time < l.end) ?? -1

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,380px)_1fr]">
      <div className="space-y-4">
        <Section
          title="Preview"
          aside={
            <select
              aria-label="Clip"
              className="input h-8 w-auto py-0 text-xs"
              value={clip.id}
              onChange={(e) => setParams({ project: String(project.id), clip: e.target.value })}
            >
              {clips.map((c) => (
                <option key={c.id} value={c.id}>
                  {clipLabel(c)}
                  {c.valid ? '' : ' (did not pass)'}
                </option>
              ))}
            </select>
          }
        >
          {clip.has_vertical ? (
            <video
              ref={videoRef}
              key={`${clip.id}-${project.updated_at}`}
              className="mx-auto aspect-[9/16] max-h-[640px] w-full rounded-md bg-black"
              controls
              preload="metadata"
              src={`/api/projects/${project.id}/clips/${clip.id}/vertical?v=${encodeURIComponent(project.updated_at)}`}
              onTimeUpdate={(e) => setTime(e.currentTarget.currentTime)}
            />
          ) : (
            <Empty title="No captioned preview yet">
              {busy ? 'Rendering…' : 'Captions are added after the clips are cut.'}
            </Empty>
          )}
          <p className="mt-2 text-xs leading-relaxed text-faint">
            {clip.framing?.layout_label ?? 'Centre crop'} · {clipName(clip.rank)}
            {clip.category ? ` · ${CATEGORY_LABEL[clip.category] ?? clip.category}` : ''}.
          </p>
        </Section>

        {all && (
          <>
            <ClipEditPanel project={project} clip={clip} busy={busy} />
            <FramingPanel project={project} clip={clip} busy={busy} />
            <StoryPanel project={project} clip={clip} busy={busy} />
            <FinalPanel project={project} clip={clip} busy={busy} />
            <MusicPanel project={project} clip={clip} busy={busy} />
          </>
        )}
        {!all && <StudioLinks project={project} clip={clip} view={view} />}

        {captions && caps && (
          <Section title="Caption checks" aside={caps.passed ? <Badge tone="good">All passed</Badge> : <Badge tone="bad">Look at these</Badge>}>
            <ul className="space-y-1.5 text-sm">
              {caps.checks.map((c) => (
                <li key={c.name} className="flex gap-2">
                  <span className={c.ok ? 'text-good' : 'text-bad'} aria-hidden="true">
                    {c.ok ? '✓' : '✕'}
                  </span>
                  <span>
                    {CHECK_LABEL[c.name] ?? c.name}
                    <span className="block text-xs text-faint">{c.detail}</span>
                  </span>
                </li>
              ))}
            </ul>
            {caps.flagged_words.length > 0 && (
              <div className="mt-4 rounded-md border border-accent/30 bg-accent/10 px-3 py-2 text-xs leading-relaxed text-accent">
                The speech model was unsure of {caps.flagged_words.length} word(s):{' '}
                {caps.flagged_words.map((f) => `“${f.word}” at ${clock(f.t)}`).join(', ')}. They are shown as heard;
                listen and reject the clip if they are wrong.
              </div>
            )}
            {caps.emoji && (
              <p className="mt-3 text-xs leading-relaxed text-soft">
                Emoji above the captions:{' '}
                {caps.emoji.shown.length
                  ? caps.emoji.shown
                      .map((e) => `${String.fromCodePoint(parseInt(e.code, 16))} at ${clock(e.start)} (“${e.word}”)`)
                      .join(', ')
                  : 'none — no word on the emoji list was said'}
                .{' '}
                {caps.emoji.missing.length > 0 && (
                  <span className="text-bad">
                    {caps.emoji.missing.length} picture(s) missing from tools\emoji, so left out.
                  </span>
                )}
              </p>
            )}
          </Section>
        )}
      </div>

      <div className="space-y-4">
        {all && <HooksPanel project={project} clip={clip} busy={busy} />}
        {thumb && <TitlePanel project={project} clip={clip} busy={busy} />}
        {captions && <CaptionWords project={project} clip={clip} busy={busy} />}
        {thumb && <ThumbnailPanel project={project} clip={clip} />}
        {captions && (
        <Section title="Caption style for this project">
          <p className="mb-5 text-sm text-soft">
            One style for every clip and every part in this project, so connected parts match. Saving re-renders the
            captioned previews; the cuts stay as they are and the AI is not asked again.
          </p>
          <CaptionStyleForm value={draft} onChange={setDraft} />
          {save.isError && (
            <div className="mt-4">
              <ErrorNote>{save.error.message}</ErrorNote>
            </div>
          )}
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <button className="btn btn-primary" disabled={!dirty || busy || save.isPending} onClick={() => save.mutate()}>
              {save.isPending ? 'Saving…' : 'Save and re-caption all clips'}
            </button>
            {dirty && (
              <button className="btn" onClick={() => setDraft(project.options.caption_style)} disabled={save.isPending}>
                Discard changes
              </button>
            )}
            {busy && <span className="text-sm text-soft">Processing — the preview updates when it finishes.</span>}
          </div>
          {job && busy && (
            <div className="mt-5">
              <JobPanel job={job} />
            </div>
          )}
        </Section>
        )}
        {!captions && job && busy && <JobPanel job={job} />}

        {captions && caps && caps.lines.length > 0 && (
          <Section title={`Captions (${caps.line_count} lines, ${caps.word_count} words)`}>
            <ol className="max-h-72 space-y-0.5 overflow-y-auto pr-1">
              {caps.lines.map((l, i) => (
                <li key={i}>
                  <button
                    className={`flex w-full cursor-pointer gap-3 rounded-md px-2 py-1 text-left text-sm hover:bg-raised ${
                      i === activeLine ? 'bg-accent/10 text-ink' : 'text-soft'
                    }`}
                    onClick={() => {
                      if (videoRef.current) {
                        videoRef.current.currentTime = l.start
                        setTime(l.start)
                      }
                    }}
                  >
                    <span className="w-10 shrink-0 text-xs tabular-nums text-faint">{clock(l.start)}</span>
                    <span>
                      {l.words.map((w, k) => (
                        <span key={k} className={w.p < 0.5 ? 'rounded bg-accent/20 px-0.5 text-accent' : ''}>
                          {w.w}
                          {k < l.words.length - 1 ? ' ' : ''}
                        </span>
                      ))}
                    </span>
                  </button>
                </li>
              ))}
            </ol>
          </Section>
        )}
      </div>
    </div>
  )
}

function StudioLinks({ project, clip, view }: { project: Project; clip: Clip; view: EditorView }) {
  const q = `?project=${project.id}&clip=${clip.id}`
  return (
    <p className="text-xs leading-relaxed text-faint">
      The same clip in the{' '}
      <Link to={`/editor${q}`} className="text-accent hover:underline">Clip editor</Link>
      {' '}(cut, misheard-word fixes, framing, music, final render)
      {view === 'captions' ? (
        <> or the <Link to={`/thumbnails${q}`} className="text-accent hover:underline">Thumbnail studio</Link>.</>
      ) : (
        <> or the <Link to={`/captions${q}`} className="text-accent hover:underline">Captions studio</Link>.</>
      )}
    </p>
  )
}

export function ClipWorkspace({ view, children }: {
  view: EditorView
  children?: (project: Project, clips: Clip[], clip: Clip) => ReactNode
}) {
  const [params, setParams] = useSearchParams()
  const projectId = Number(params.get('project'))
  const clipId = Number(params.get('clip'))
  const projects = useQuery({ queryKey: ['projects'], queryFn: api.projects })
  const project = useQuery({
    queryKey: ['project', projectId],
    queryFn: () => api.project(projectId),
    enabled: projectId > 0,
  })
  const clips = useQuery({
    queryKey: ['clips', projectId, project.data?.updated_at],
    queryFn: () => api.clips(projectId),
    enabled: projectId > 0,
  })

  const withClips = (projects.data ?? []).filter((p) => p.clip_count > 0)

  return (
    <>
      <PageHeader
        title={VIEWS[view].title}
        subtitle={VIEWS[view].subtitle}
        actions={
          withClips.length > 0 && (
            <select
              aria-label="Project"
              className="input h-9 w-auto"
              value={projectId || ''}
              onChange={(e) => setParams({ project: e.target.value })}
            >
              <option value="" disabled>
                Choose a project
              </option>
              {withClips.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.title}
                </option>
              ))}
            </select>
          )
        }
      />
      {!projectId ? (
        projects.isPending ? (
          <Spinner />
        ) : withClips.length === 0 ? (
          <Empty title="No clips to edit yet">
            Clips appear here once a project has been analysed and cut.{' '}
            <Link to="/new" className="text-accent hover:underline">
              Start a project
            </Link>
          </Empty>
        ) : (
          <Empty title="Choose a project">{VIEWS[view].empty}</Empty>
        )
      ) : project.isError ? (
        <ErrorNote>{project.error.message}</ErrorNote>
      ) : !project.data || !clips.data ? (
        <Spinner />
      ) : clips.data.length === 0 ? (
        <Empty title="This project has no clips yet">
          <Link to={`/analysis/${projectId}`} className="text-accent hover:underline">
            Open the project
          </Link>
        </Empty>
      ) : children ? (
        children(project.data, clips.data, clips.data.find((c) => c.id === clipId) ?? clips.data[0])
      ) : (
        <Editor project={project.data} clips={clips.data} clipId={clipId} view={view} />
      )}
    </>
  )
}

export default function ClipEditor() {
  return <ClipWorkspace view="all" />
}
