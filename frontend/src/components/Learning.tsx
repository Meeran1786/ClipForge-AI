import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import {
  api,
  type ExplainPreview,
  type Learning as L,
  type LearningMetric,
  type LearningReport,
  type LearningWindow,
} from '../api'
import { ago, SCORE_LABEL } from '../format'
import { Badge, ErrorNote, Section, Spinner } from '../ui'

const pct = (v: number | undefined) => `${((v ?? 0) * 100).toFixed(1)}%`
const fmt = (v: number | null) => (v === null ? '—' : v >= 100 ? Math.round(v).toLocaleString() : String(v))

/** What the published Shorts have shown so far: groups, suggestions the owner applies, their history,
 * "Explain Performance" with consent, strategy and one experiment at a time. Nothing changes by itself. */
export function Learning() {
  const [window, setWindow] = useState<LearningWindow>('d7')
  const [metric, setMetric] = useState<LearningMetric>('views')
  const q = useQuery({ queryKey: ['learning', window, metric], queryFn: () => api.learning(window, metric) })
  return (
    <Section
      title="What the figures show"
      aside={
        <div className="flex gap-2">
          <select className="input h-8 w-auto" aria-label="Age" value={window} onChange={(e) => setWindow(e.target.value as LearningWindow)}>
            <option value="d7">At 7 days</option>
            <option value="d28">At 28 days</option>
          </select>
          <select className="input h-8 w-auto" aria-label="Figure" value={metric} onChange={(e) => setMetric(e.target.value as LearningMetric)}>
            <option value="views">Views</option>
            <option value="averageViewPercentage">Average percentage viewed</option>
            <option value="retention3s">Still watching at 3 s</option>
          </select>
        </div>
      }
    >
      {q.isPending ? <Spinner /> : q.isError ? <ErrorNote>{q.error.message}</ErrorNote> : <Body l={q.data} window={window} metric={metric} />}
    </Section>
  )
}

function Body({ l, window, metric }: { l: L; window: LearningWindow; metric: LearningMetric }) {
  return (
    <div className="space-y-6 text-sm">
      <p className="text-soft">
        {l.published} Short(s) public, {l.with_figures} with figures at this age. Groups are compared from{' '}
        {l.thresholds.insight} Shorts each; a change is suggested from {l.thresholds.suggest}. {l.caution}
      </p>
      <Groups l={l} />
      <Correlations l={l} />
      <Suggestions l={l} window={window} metric={metric} />
      <Strategy l={l} />
      <Experiments l={l} />
      <Explain l={l} window={window} metric={metric} />
    </div>
  )
}

function Group({ r }: { r: LearningReport }) {
  return (
    <div className="rounded-lg border border-line p-3">
      <p className="font-medium">{r.label.charAt(0).toUpperCase() + r.label.slice(1)}</p>
      <table className="mt-2 w-full text-xs">
        <thead className="text-faint">
          <tr><th className="text-left font-normal">Value</th><th className="text-right font-normal">n</th><th className="text-right font-normal">Median</th><th className="text-right font-normal">Range</th></tr>
        </thead>
        <tbody>
          {r.groups.map((g) => (
            <tr key={g.value}>
              <td>{g.value}</td>
              <td className="text-right tabular-nums">{g.n}</td>
              <td className="text-right tabular-nums">{fmt(g.median)}</td>
              <td className="text-right tabular-nums">{fmt(g.min)}–{fmt(g.max)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {r.findings.map((f) => <p key={f} className="mt-2 text-xs text-ink">{f}</p>)}
      {r.findings.length === 0 && <p className="mt-2 text-xs text-faint">{r.groups[0]?.needs ?? 'Too few to compare yet.'}</p>}
    </div>
  )
}

function Groups({ l }: { l: L }) {
  const shown = l.groups.filter((g) => g.with_figures > 0)
  if (shown.length === 0) return <p className="text-soft">No Short has figures at this age yet, so nothing is compared.</p>
  return <div className="grid gap-3 md:grid-cols-2">{shown.map((r) => <Group key={r.dimension} r={r} />)}</div>
}

function Correlations({ l }: { l: L }) {
  const rows = l.correlations.filter((c) => c.n > 0)
  if (rows.length === 0) return null
  return (
    <div>
      <p className="label">Score parts against the results (rank correlation)</p>
      <div className="flex flex-wrap gap-2">
        {rows.map((c) => (
          <span key={c.part} className="rounded border border-line px-2 py-1 text-xs" title={c.needs ?? ''}>
            {c.part === 'score' ? 'Moment Score' : (SCORE_LABEL[c.part] ?? c.part)}:{' '}
            {c.rho === null ? <span className="text-faint">{c.enough ? 'all the same mark' : `n = ${c.n}, too few`}</span> : <>{c.rho > 0 ? '+' : ''}{c.rho} (n = {c.n})</>}
          </span>
        ))}
      </div>
      <p className="hint">+1 means higher marks have always gone with higher figures, 0 no pattern. Not a cause, and not a prediction.</p>
    </div>
  )
}

function Suggestions({ l, window, metric }: { l: L; window: LearningWindow; metric: LearningMetric }) {
  const qc = useQueryClient()
  const done = () => {
    void qc.invalidateQueries({ queryKey: ['learning'] })
    void qc.invalidateQueries({ queryKey: ['weights'] })
    void qc.invalidateQueries({ queryKey: ['defaults'] })
  }
  const apply = useMutation({ mutationFn: (id: string) => api.applyLearning(id, window, metric), onSuccess: done })
  const revert = useMutation({ mutationFn: (n: number) => api.revertLearning(n), onSuccess: done })
  const reverted = new Set(l.history.filter((h) => h.action === 'reverted').map((h) => h.reverts))
  return (
    <div className="space-y-3">
      <p className="label">Suggested changes</p>
      {l.suggestions.length === 0 ? (
        <p className="text-soft">None yet. A change is suggested only when {l.thresholds.suggest} or more Shorts on each side point the same way.</p>
      ) : (
        l.suggestions.map((s) => (
          <div key={s.id} className="rounded-lg border border-line p-3">
            <p className="font-medium">
              {s.kind === 'weight'
                ? `${SCORE_LABEL[s.key] ?? s.key} weight (model ${String(s.model ?? 'v1').slice(1)}): ${pct((s.before as Record<string, number>)[s.key])} → ${pct((s.after as Record<string, number>)[s.key])}`
                : s.change}
            </p>
            <p className="mt-1 text-xs text-soft">{s.evidence.text}</p>
            <button className="btn mt-2" disabled={apply.isPending} onClick={() => apply.mutate(s.id)}>Apply</button>
          </div>
        ))
      )}
      {(apply.error ?? revert.error) && <ErrorNote>{(apply.error ?? revert.error)!.message}</ErrorNote>}
      {l.history.length > 0 && (
        <div>
          <p className="label">History</p>
          <ul className="space-y-1.5 text-xs">
            {l.history.map((h) => (
              <li key={h.n} className="flex items-start justify-between gap-3">
                <span>
                  <Badge tone={h.action === 'applied' ? 'info' : 'neutral'}>{h.action}</Badge> {h.change}{' '}
                  <span className="text-faint">({ago(h.at)}; {h.evidence.text})</span>
                </span>
                {h.action === 'applied' && !reverted.has(h.n) && (
                  <button className="btn shrink-0" disabled={revert.isPending} onClick={() => revert.mutate(h.n)}>Revert</button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

function Strategy({ l }: { l: L }) {
  return (
    <div>
      <p className="label">Content strategy</p>
      {l.strategy.length === 0 ? (
        <p className="text-soft">No clear difference yet between categories, creators or layouts with {l.thresholds.insight}+ Shorts each.</p>
      ) : (
        <ul className="space-y-1.5">
          {l.strategy.map((r) => (
            <li key={r.label + r.value}>
              <span className="font-medium">{r.text}</span> <span className="text-xs text-soft">{r.evidence}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function Experiments({ l }: { l: L }) {
  const qc = useQueryClient()
  const [draft, setDraft] = useState({ name: '', dimension: 'hook', a: '', b: '', days: 14, note: '' })
  const done = () => void qc.invalidateQueries({ queryKey: ['learning'] })
  const start = useMutation({ mutationFn: () => api.startExperiment(draft), onSuccess: done })
  const end = useMutation({ mutationFn: (id: number) => api.endExperiment(id), onSuccess: done })
  return (
    <div className="space-y-3">
      <p className="label">Experiments (one at a time)</p>
      {l.experiments.map((e) => (
        <div key={e.id} className="rounded-lg border border-line p-3">
          <p className="font-medium">
            {e.name} <Badge tone={e.status === 'running' ? 'info' : 'neutral'}>{e.status}</Badge>
          </p>
          <p className="mt-1 text-xs text-soft">
            {l.dimensions[e.dimension]}: “{e.a}” against “{e.b}”, {e.days} days from {e.started_at.slice(0, 10)}.
            {' '}Made: {e.result.arms.a.made} and {e.result.arms.b.made}. {e.note}
          </p>
          <p className="mt-1 text-xs">{e.result.conclusion}</p>
          {e.status === 'running' && (
            <button className="btn mt-2" disabled={end.isPending} onClick={() => end.mutate(e.id)}>End and keep the result</button>
          )}
        </div>
      ))}
      {l.active_experiment === null && (
        <div className="grid gap-2 sm:grid-cols-2">
          <input className="input h-9" placeholder="Name, for example: cold open on alternate Shorts" value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
          <select className="input h-9" aria-label="Choice tested" value={draft.dimension} onChange={(e) => setDraft({ ...draft, dimension: e.target.value })}>
            {Object.entries(l.dimensions).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <input className="input h-9" placeholder="Side A value (for example cold_open)" value={draft.a} onChange={(e) => setDraft({ ...draft, a: e.target.value })} />
          <input className="input h-9" placeholder="Side B value (for example auto)" value={draft.b} onChange={(e) => setDraft({ ...draft, b: e.target.value })} />
          <label className="flex items-center gap-2 text-xs">Days
            <input type="number" min={7} max={60} className="input h-9 w-20" value={draft.days} onChange={(e) => setDraft({ ...draft, days: e.target.valueAsNumber })} />
          </label>
          <input className="input h-9" placeholder="Note (optional)" value={draft.note} onChange={(e) => setDraft({ ...draft, note: e.target.value })} />
          <div className="sm:col-span-2">
            <button className="btn" disabled={start.isPending || !draft.name.trim() || !draft.a.trim() || !draft.b.trim()} onClick={() => start.mutate()}>Start experiment</button>
            <p className="hint">You make the Shorts each way yourself; ClipForge changes no setting. The result is read from the Shorts that go public while it runs.</p>
          </div>
        </div>
      )}
      {(start.error ?? end.error) && <ErrorNote>{(start.error ?? end.error)!.message}</ErrorNote>}
    </div>
  )
}

function Explain({ l, window, metric }: { l: L; window: LearningWindow; metric: LearningMetric }) {
  const qc = useQueryClient()
  const [preview, setPreview] = useState<ExplainPreview | null>(null)
  const [agree, setAgree] = useState(false)
  const look = useMutation({ mutationFn: () => api.explainPreview(window, metric), onSuccess: (p) => { setPreview(p); setAgree(false) } })
  const send = useMutation({
    mutationFn: () => api.explain(preview!.hash, window, metric),
    onSuccess: () => {
      setPreview(null)
      void qc.invalidateQueries({ queryKey: ['learning'] })
    },
  })
  const remove = useMutation({ mutationFn: api.deleteExplanation, onSuccess: () => void qc.invalidateQueries({ queryKey: ['learning'] }) })
  const e = l.explanation
  return (
    <div className="space-y-3">
      <p className="label">Explain performance (AI, only with your consent)</p>
      {!preview && <button className="btn" disabled={look.isPending} onClick={() => look.mutate()}>See what would be sent</button>}
      {preview && (
        <div className="rounded-lg border border-line p-3">
          <p className="font-medium">This exact text goes to your AI provider, once ({preview.shorts} Shorts):</p>
          <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap rounded bg-raised p-2 text-[11px]">{preview.text}</pre>
          <p className="mt-2 text-xs text-soft">Not sent: {preview.not_sent}</p>
          <label className="mt-2 flex items-center gap-2 text-xs">
            <input type="checkbox" checked={agree} onChange={(ev) => setAgree(ev.target.checked)} />
            I agree to send this to the AI for this one request.
          </label>
          <div className="mt-2 flex gap-2">
            <button className="btn btn-primary" disabled={!agree || send.isPending || preview.shorts === 0} onClick={() => send.mutate()}>Send and explain</button>
            <button className="btn" onClick={() => setPreview(null)}>Cancel</button>
          </div>
        </div>
      )}
      {(look.error ?? send.error) && <ErrorNote>{(look.error ?? send.error)!.message}</ErrorNote>}
      {send.isSuccess && <p className="text-xs text-soft">Asked. The answer appears here when the AI replies.</p>}
      {e && (
        <div className="rounded-lg border border-line p-3">
          <p className="text-xs text-faint">By {e.by}, {ago(e.made_at)}. An AI reading of your figures, not a finding.</p>
          <ul className="mt-2 list-disc space-y-1.5 pl-5">
            {e.patterns.map((p) => <li key={p.text}>{p.text} <span className="text-xs text-soft">({p.based_on})</span></li>)}
          </ul>
          <ul className="mt-2 space-y-1 text-xs text-soft">{e.caveats.map((c) => <li key={c}>{c}</li>)}</ul>
          <button className="btn mt-2" disabled={remove.isPending} onClick={() => remove.mutate()}>Delete this explanation</button>
        </div>
      )}
    </div>
  )
}
