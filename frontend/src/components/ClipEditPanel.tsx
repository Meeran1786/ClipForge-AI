import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { ApiError, api, type CaptionStyle, type Clip, type ClipCamera, type Transition, type ClipEdits, type EditCheck, type Project } from '../api'
import { CaptionStyleForm } from './CaptionStyleForm'
import { duration as clock } from '../format'
import { Badge, ErrorNote, Section, Spinner } from '../ui'

const round = (t: number) => Math.round(t * 100) / 100
const KIND = { ai: "The AI's cut", edit: 'Your edit', restore: 'Restored' } as const

/** 11.5: move the clip's start and end, fix caption words, and go back to any saved version. No AI. */
export function ClipEditPanel({ project, clip, busy }: { project: Project; clip: Clip; busy: boolean }) {
  const q = useQuery({ queryKey: ['clip-edits', clip.id, clip.start, clip.end, clip.edited], queryFn: () => api.clipEdits(project.id, clip.id) })
  if (q.isPending) return <Section title="Edit the cut"><Spinner /></Section>
  if (q.isError) return <Section title="Edit the cut"><ErrorNote>{q.error.message}</ErrorNote></Section>
  return <Editor key={`${clip.start}-${clip.end}-${clip.edited}`} project={project} clip={clip} busy={busy} data={q.data} />
}

function Editor({ project, clip, busy, data }: { project: Project; clip: Clip; busy: boolean; data: ClipEdits }) {
  const qc = useQueryClient()
  const [start, setStart] = useState(round(data.start))
  const [end, setEnd] = useState(round(data.end))
  const [fixes, setFixes] = useState<Record<string, string>>(data.layer?.words ?? {})
  const [anyway, setAnyway] = useState(false)
  const [pick, setPick] = useState<'start' | 'end'>('start')
  const [style, setStyle] = useState<CaptionStyle | null>(data.layer?.caption_style ?? null)
  const [gap, setGap] = useState<number | null>(data.layer?.music_gap_db ?? null)
  const [camera, setCamera] = useState<ClipCamera | null>(data.layer?.camera ?? null)
  const [transition, setTransition] = useState<Transition>(data.layer?.transition ?? 'cut')
  const [check, setCheck] = useState<EditCheck | null>(null)
  const [refused, setRefused] = useState<string[] | null>(null)
  const revs = useQuery({ queryKey: ['clip-revisions', clip.id, clip.start, clip.end, clip.edited], queryFn: () => api.clipRevisions(project.id, clip.id) })
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['project', project.id] })
    void qc.invalidateQueries({ queryKey: ['jobs', project.id] })
    void qc.invalidateQueries({ queryKey: ['clips', project.id] })
  }
  const validate = useMutation({ mutationFn: () => api.checkEdits(project.id, clip.id, start, end), onSuccess: setCheck })
  useEffect(() => {
    const t = setTimeout(() => { if (end > start) validate.mutate() }, 350)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [start, end])
  const save = useMutation({
    mutationFn: () => api.saveEdits(project.id, clip.id, { start, end, words: fixes, cut_anyway: anyway, caption_style: style, music_gap_db: gap, camera, transition }),
    onSuccess: () => { setRefused(null); refresh() },
    onError: (e) => {
      const body = e instanceof ApiError ? (e.body as { problems?: string[] } | null) : null
      setRefused(e instanceof ApiError && e.status === 409 && body?.problems ? body.problems : null)
    },
  })
  const restore = useMutation({
    mutationFn: (v: { to: 'ai' | 'revision'; id?: number }) => api.restoreClip(project.id, clip.id, v.to, v.id),
    onSuccess: refresh,
  })

  const inside = data.words.filter((w) => w.s >= start - 0.02 && w.s < end)
  const changed = Object.keys(fixes).length
  const unchanged = round(start) === round(data.start) && round(end) === round(data.end) &&
    JSON.stringify(fixes) === JSON.stringify(data.layer?.words ?? {}) &&
    JSON.stringify(style) === JSON.stringify(data.layer?.caption_style ?? null) && gap === (data.layer?.music_gap_db ?? null) &&
    JSON.stringify(camera) === JSON.stringify(data.layer?.camera ?? null) && transition === (data.layer?.transition ?? 'cut')

  return (
    <Section title="Edit the cut" aside={data.edited ? <Badge tone="info">Edited by you</Badge> : <Badge>The AI's cut</Badge>}>
      {data.problem && <div className="mb-2"><ErrorNote>{data.problem}</ErrorNote></div>}
      <p className="text-sm text-soft">
        Times are on the original video's clock. The AI cut {clock(data.ai.start)}–{clock(data.ai.end)}
        {' '}({data.ai.duration.toFixed(1)} s). The video itself is never changed.
      </p>
      <div className="mt-3 grid grid-cols-2 gap-3">
        {([['Start', start, setStart], ['End', end, setEnd]] as const).map(([label, value, set]) => (
          <label key={label} className="block">
            <span className="label">{label} (s)</span>
            <div className="flex items-center gap-1">
              <button type="button" className="btn px-2" onClick={() => set(round(value - 0.1))}>−0.1</button>
              <input className="input text-center tabular-nums" type="number" step={0.05} min={0} value={value}
                onChange={(e) => set(round(Number(e.target.value)))} />
              <button type="button" className="btn px-2" onClick={() => set(round(value + 0.1))}>+0.1</button>
            </div>
          </label>
        ))}
      </div>
      <div className="mt-3 flex items-center gap-2 text-sm">
        <span className="text-soft">Clicking a word sets the</span>
        {(['start', 'end'] as const).map((m) => (
          <button key={m} type="button" onClick={() => setPick(m)}
            className={`rounded-full border px-2.5 py-0.5 ${pick === m ? 'border-accent bg-accent/15 text-accent' : 'border-line text-soft'}`}>
            {m === 'start' ? 'Start (before the word)' : 'End (after the word)'}
          </button>
        ))}
      </div>
      <div className="mt-2 flex max-h-40 flex-wrap gap-1 overflow-y-auto rounded-md border border-line p-2 text-sm">
        {data.words.map((w) => {
          const on = w.s >= start - 0.02 && w.e <= end + 0.02
          return (
            <button key={w.s} type="button" title={`${w.s.toFixed(2)}–${w.e.toFixed(2)} s`}
              className={`rounded px-1 hover:bg-raised ${on ? 'bg-accent/15 text-ink' : 'text-faint'}`}
              onClick={() => (pick === 'start' ? setStart(round(w.s)) : setEnd(round(w.e)))}>
              {fixes[w.s.toFixed(3)] ?? w.w}
            </button>
          )
        })}
      </div>
      {check && (
        <div className="mt-2 text-sm">
          <span className="tabular-nums">New length {check.duration.toFixed(1)} s</span>
          {check.segments.length > 1 && <span className="text-faint"> · {check.segments.length} pieces (the AI's dead-air cuts are kept)</span>}
          {check.blocking.map((p) => <p key={p} className="text-bad">{p}</p>)}
          {check.problems.map((p) => <p key={p} className="text-accent">{p}</p>)}
          {check.problems.length > 0 && (
            <label className="mt-1 flex items-center gap-2">
              <input type="checkbox" checked={anyway} onChange={(e) => setAnyway(e.target.checked)} />
              Cut here anyway (this is recorded with the clip)
            </label>
          )}
        </div>
      )}

      <div className="mt-4 border-t border-line pt-3">
        <p className="text-sm font-medium">Caption words</p>
        <p className="hint">Fix a word the speech-to-text got wrong. Each stays one word and keeps its timing; it is marked as changed by you.</p>
        <div className="mt-2 flex max-h-48 flex-wrap gap-1 overflow-y-auto">
          {inside.map((w) => {
            const key = w.s.toFixed(3)
            const value = fixes[key] ?? w.w
            return (
              <input key={key} value={value} aria-label={`Word at ${w.s.toFixed(2)} s`} title={fixes[key] ? `Heard: ${w.w}` : undefined}
                size={Math.max(3, value.length)}
                className={`rounded border px-1 py-0.5 text-sm ${fixes[key] ? 'border-accent bg-accent/10' : 'border-line bg-transparent'} ${(w.p ?? 1) < 0.5 ? 'italic' : ''}`}
                onChange={(e) => {
                  const v = e.target.value.replace(/\s/g, '')
                  const next = { ...fixes }
                  if (!v || v === w.w) delete next[key]
                  else next[key] = v
                  setFixes(next)
                }} />
            )
          })}
        </div>
        {changed > 0 && <p className="hint mt-1">{changed} word(s) changed. Unsure words are in italics.</p>}
      </div>

      <div className="mt-4 border-t border-line pt-3">
        <p className="text-sm font-medium">This clip only</p>
        <label className="mt-2 flex items-center gap-2 text-sm">
          <input type="checkbox" checked={style !== null} onChange={(e) => setStyle(e.target.checked ? project.options.caption_style : null)} />
          Its own caption style (instead of the project's)
        </label>
        {style && <div className="mt-2 rounded-md border border-line p-3"><CaptionStyleForm value={style} onChange={setStyle} /></div>}
        <label className="mt-3 flex items-center gap-2 text-sm">
          <input type="checkbox" checked={gap !== null} onChange={(e) => setGap(e.target.checked ? project.options.music_gap_db : null)} />
          Its own music level (instead of {project.options.music_gap_db} dB under speech)
        </label>
        {gap !== null && (
          <div className="mt-1 flex items-center gap-3">
            <input type="range" min={6} max={30} value={gap} className="w-full accent-accent" aria-label="Music level for this clip"
              onChange={(e) => setGap(e.target.valueAsNumber)} />
            <span className="shrink-0 text-sm tabular-nums text-accent">{gap} dB under speech</span>
          </div>
        )}
        {!clip.music?.used && gap !== null && <p className="hint">This clip has no music at the moment, so the level changes nothing yet.</p>}

        <label className="mt-3 flex items-center gap-2 text-sm">
          <input type="checkbox" checked={camera !== null}
            onChange={(e) => setCamera(e.target.checked ? { x: 0, y: 0, zoom: 1, push_in: null } : null)} />
          Its own camera (move and zoom the picture)
        </label>
        {camera && (
          <div className="mt-2 space-y-2 rounded-md border border-line p-3 text-sm">
            {!['full', 'reaction'].includes(clip.framing?.layout ?? '') && (
              <p className="hint">Moving and zooming apply to the Full screen and Reaction layouts; this clip uses
                {' '}{clip.framing?.layout_label ?? 'another layout'}, so only the push-in setting below changes it.</p>
            )}
            {([['x', 'Left / right', -0.5, 0.5, 0.01], ['y', 'Up / down', -0.5, 0.5, 0.01], ['zoom', 'Zoom', 1, 2.5, 0.05]] as const).map(([k, label, min, max, step]) => (
              <label key={k} className="flex items-center gap-3">
                <span className="w-24 shrink-0">{label}</span>
                <input type="range" min={min} max={max} step={step} value={camera[k]} className="w-full accent-accent"
                  onChange={(e) => setCamera({ ...camera, [k]: e.target.valueAsNumber })} />
                <span className="w-14 shrink-0 text-right tabular-nums text-accent">
                  {k === 'zoom' ? `${camera.zoom.toFixed(2)}×` : `${Math.round(camera[k] * 100)}%`}
                </span>
              </label>
            ))}
            <label className="flex items-center gap-3">
              <span className="w-24 shrink-0">Push-in</span>
              <select className="input h-8 w-auto py-0 text-sm" value={camera.push_in === null ? '' : String(camera.push_in)}
                onChange={(e) => setCamera({ ...camera, push_in: e.target.value === '' ? null : e.target.value === 'true' })}>
                <option value="">The project's setting</option>
                <option value="true">On</option>
                <option value="false">Off</option>
              </select>
            </label>
            <p className="hint">The crop never leaves the picture: a move past the edge stops at it. Faces are still kept clear of the captions.</p>
          </div>
        )}
        {data.segments.length > 1 && (
          <label className="mt-3 flex flex-wrap items-center gap-3 text-sm">
            <span>Where the {data.segments.length} pieces join</span>
            <select className="input h-8 w-auto py-0 text-sm" value={transition} onChange={(e) => setTransition(e.target.value as Transition)}>
              <option value="cut">Straight cut</option>
              <option value="crossfade">Crossfade (0.5 s)</option>
              <option value="dip">Dip to black (0.5 s)</option>
            </select>
            <span className="hint w-full">Picture only: the sound stays a straight cut, as the clip's own sound is never processed. The clip keeps its length.</span>
          </label>
        )}
      </div>

      {refused && <div className="mt-2"><ErrorNote>{`Not saved: ${refused.join(' ')} Tick “Cut here anyway” to keep it.`}</ErrorNote></div>}
      {save.isError && !refused && <div className="mt-2"><ErrorNote>{save.error.message}</ErrorNote></div>}
      <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" className="btn btn-primary" disabled={busy || save.isPending || unchanged || (check?.blocking.length ?? 0) > 0}
          onClick={() => save.mutate()}>
          {save.isPending ? 'Saving…' : 'Save and re-render'}
        </button>
        <button type="button" className="btn" disabled={unchanged} onClick={() => {
          setStart(round(data.start)); setEnd(round(data.end)); setFixes(data.layer?.words ?? {}); setAnyway(false)
          setStyle(data.layer?.caption_style ?? null); setGap(data.layer?.music_gap_db ?? null)
          setCamera(data.layer?.camera ?? null); setTransition(data.layer?.transition ?? 'cut')
        }}>Undo changes</button>
        {data.edited && (
          <button type="button" className="btn" disabled={busy || restore.isPending} onClick={() => restore.mutate({ to: 'ai' })}>
            Restore the AI's cut
          </button>
        )}
      </div>
      {restore.isError && <div className="mt-2"><ErrorNote>{restore.error.message}</ErrorNote></div>}

      {revs.data && revs.data.length > 0 && (
        <details className="mt-4">
          <summary className="cursor-pointer text-sm text-soft">History ({revs.data.length})</summary>
          <ul className="mt-2 space-y-1 text-sm">
            {revs.data.map((r) => (
              <li key={r.id} className="flex items-center gap-2">
                <span className="w-28 shrink-0">{KIND[r.kind]}</span>
                <span className="tabular-nums text-soft">
                  {r.start != null && r.end != null ? `${clock(r.start)}–${clock(r.end)}` : ''}
                  {r.words_fixed > 0 && ` · ${r.words_fixed} word(s) fixed`}
                </span>
                <span className="truncate text-xs text-faint">{new Date(r.created_at).toLocaleString()} {r.note ?? ''}</span>
                <button type="button" className="btn ml-auto px-2 py-0.5 text-xs" disabled={busy || restore.isPending}
                  onClick={() => restore.mutate({ to: 'revision', id: r.id })}>Restore</button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </Section>
  )
}
