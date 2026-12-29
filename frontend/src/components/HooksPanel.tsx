import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { api, type Clip, type ClipSuggestions, type Project } from '../api'
import { duration as clock } from '../format'
import { Badge, ErrorNote, Section } from '../ui'

/** "Suggest hooks": ideas from one AI request, edited and chosen by the owner. Nothing is applied by itself. */
export function HooksPanel({ project, clip, busy }: { project: Project; clip: Clip; busy: boolean }) {
  const qc = useQueryClient()
  const [note, setNote] = useState<string | null>(null)
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['clips', project.id] })
    void qc.invalidateQueries({ queryKey: ['jobs', project.id] })
    void qc.invalidateQueries({ queryKey: ['title', project.id, clip.id] })
  }
  const ask = useMutation({
    mutationFn: () => api.suggestHooks(project.id, [clip.id]),
    onSuccess: () => {
      setNote('Asking the AI… suggestions appear here when it answers.')
      refresh()
    },
  })
  const use = useMutation({
    mutationFn: (v: { kind: 'title' | 'hook' | 'edges' | 'edges_undo'; text?: string }) =>
      api.useSuggestion(project.id, clip.id, v.kind, v.text),
    onSuccess: (r) => {
      setNote(r.note ?? 'Used.')
      refresh()
    },
  })
  const s = clip.suggestions
  const err = ask.error ?? use.error
  return (
    <Section
      title="Suggest hooks"
      aside={s ? <Badge tone="info">{s.edited ? 'Edited by you' : `By ${s.by}`}</Badge> : <Badge>AI, on request</Badge>}
    >
      <p className="mb-3 text-sm text-soft">
        One AI request for opening hooks, titles, caption ideas and the story. Nothing is changed until you choose
        to use something; edges are placed by Smart Duration, never copied from the AI.
      </p>
      <button className="btn" disabled={busy || ask.isPending} onClick={() => ask.mutate()}>
        {s ? 'Suggest again' : 'Suggest hooks'}
      </button>
      {note && <p className="mt-2 text-xs text-soft">{note}</p>}
      {err && <div className="mt-3"><ErrorNote>{err.message}</ErrorNote></div>}
      {s && <Ideas project={project} clip={clip} s={s} onUse={(kind, text) => use.mutate({ kind, text })} pending={use.isPending} />}
    </Section>
  )
}

function Ideas({ project, clip, s, onUse, pending }: {
  project: Project; clip: Clip; s: ClipSuggestions; pending: boolean
  onUse: (kind: 'title' | 'hook' | 'edges' | 'edges_undo', text?: string) => void
}) {
  const qc = useQueryClient()
  const [hooks, setHooks] = useState(s.hooks)
  const [titles, setTitles] = useState(s.titles)
  const [story, setStory] = useState({ summary: s.summary, ending: s.ending, why_watch: s.why_watch })
  useEffect(() => {
    setHooks(s.hooks)
    setTitles(s.titles)
    setStory({ summary: s.summary, ending: s.ending, why_watch: s.why_watch })
  }, [s])
  const save = useMutation({
    mutationFn: () => api.editSuggestions(project.id, clip.id, { hooks, titles, ...story }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['clips', project.id] }),
  })
  const row = (value: string, set: (v: string) => void, label: string, onPick: () => void, picked: boolean) => (
    <div key={label} className="flex gap-2">
      <input className="input h-9" aria-label={label} value={value} onChange={(e) => set(e.target.value)} />
      <button className="btn shrink-0" disabled={pending || !value.trim()} onClick={onPick}>{picked ? 'Used' : 'Use'}</button>
    </div>
  )
  const e = s.edges
  return (
    <div className="mt-4 space-y-4 text-sm">
      <div>
        <p className="label">Opening hooks</p>
        <div className="space-y-1.5">
          {hooks.map((h, i) => row(h, (v) => setHooks(hooks.map((x, j) => (j === i ? v : x))), `Hook ${i + 1}`,
            () => onUse('hook', h), s.chosen_hook === h))}
        </div>
        <p className="hint">“Use” puts it in the opening title (its look stays as you set it).</p>
      </div>
      <div>
        <p className="label">Titles</p>
        <div className="space-y-1.5">
          {titles.map((t, i) => row(t, (v) => setTitles(titles.map((x, j) => (j === i ? v : x))), `Title ${i + 1}`,
            () => onUse('title', t), s.chosen_title === t))}
        </div>
        {s.refused_titles.length > 0 && (
          <p className="hint">
            Not offered (claims more than the clip shows): {s.refused_titles.map((r) => `“${r.text}” (${r.problems.join(', ')})`).join('; ')}
          </p>
        )}
      </div>
      {s.captions.length > 0 && (
        <div>
          <p className="label">Caption ideas</p>
          <ul className="list-disc space-y-1 pl-5 text-soft">
            {s.captions.map((c) => <li key={c.name}><span className="text-ink">{c.name}</span>: {c.how}</li>)}
          </ul>
          <p className="hint">Set the caption style below if you like one.</p>
        </div>
      )}
      <div className="grid gap-2">
        {(['summary', 'ending', 'why_watch'] as const).map((k) => (
          <div key={k}>
            <label className="label" htmlFor={`sug-${k}`}>{{ summary: 'Story', ending: 'Suggested ending', why_watch: 'Why keep watching' }[k]}</label>
            <input id={`sug-${k}`} className="input h-9" value={story[k]} onChange={(ev) => setStory({ ...story, [k]: ev.target.value })} />
          </div>
        ))}
      </div>
      <button className="btn" disabled={save.isPending} onClick={() => save.mutate()}>Save my edits</button>
      {e && (
        <div className="rounded-lg border border-line p-3">
          <p className="font-medium">Suggested edges</p>
          {e.usable && e.start != null && e.end != null ? (
            <>
              <p className="mt-1 text-soft">
                Smart Duration would cut {clock(e.start)}–{clock(e.end)} ({e.duration} s)
                {e.before ? `, instead of ${clock(e.before.start)}–${clock(e.before.end)}` : ''}.
              </p>
              <div className="mt-2 flex gap-2">
                <button className="btn" disabled={pending || s.edges_used} onClick={() => onUse('edges')}>Use these edges</button>
                {s.edges_used && <button className="btn" disabled={pending} onClick={() => onUse('edges_undo')}>Undo</button>}
              </div>
              <p className="hint">Takes effect when you press Cut again (no AI is asked).</p>
            </>
          ) : (
            <p className="mt-1 text-soft">Not usable: {e.why}</p>
          )}
        </div>
      )}
    </div>
  )
}
