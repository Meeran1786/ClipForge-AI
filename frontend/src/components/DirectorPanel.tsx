import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, type Clip, type DirectorPlan, type Job, type Project } from '../api'
import { duration as clock, EFFECTS } from '../format'
import { useStartedJob } from '../pages/ClipEditor'
import { Badge, ErrorNote, Section } from '../ui'

const JOIN = { cut: 'straight cut', crossfade: 'crossfade', dip: 'dip to black' } as const

function List({ title, items, tone }: { title: string; items: string[]; tone: string }) {
  if (items.length === 0) return null
  return (
    <div className="mt-3 text-sm">
      <p className="font-medium">{title}</p>
      <ul className={`mt-1 list-disc space-y-0.5 pl-5 ${tone}`}>{items.map((x, i) => <li key={i}>{x}</li>)}</ul>
    </div>
  )
}

/** The instruction, the plan the Director proposed, and the owner's decision to use it. */
export function DirectorPanel({ project, clip, job, busy, unsaved }: {
  project: Project; clip: Clip; job: Job | undefined; busy: boolean; unsaved: boolean
}) {
  const qc = useQueryClient()
  const started = useStartedJob(project)
  const [text, setText] = useState('')
  const [preset, setPreset] = useState<string | null>(null)
  const presets = useQuery({ queryKey: ['director-presets'], queryFn: api.directorPresets, staleTime: Infinity })
  const state = useQuery({
    queryKey: ['director', clip.id, job?.id, job?.status, project.updated_at],
    queryFn: () => api.director(project.id, clip.id),
    placeholderData: (old) => old,
  })
  const make = useMutation({ mutationFn: () => api.planEdit(project.id, clip.id, text.trim(), preset), onSuccess: started })
  const run = useMutation({
    mutationFn: () => api.startStudioRun(project.id, text.trim(), preset),
    onSuccess: () => { started(); void qc.invalidateQueries({ queryKey: ['studio-run', project.id] }) },
  })
  const empty = !text.trim() && !preset
  const working = job?.status === 'running' || job?.status === 'queued'
  const s = state.data

  return (
    <Section title="Director" aside={working ? <Badge tone="info">Planning</Badge> : null}>
      <label className="label" htmlFor="instruction">What should this Short be?</label>
      <textarea id="instruction" rows={3} maxLength={1000} className="input h-auto py-2" value={text}
        placeholder="For example: about 30 seconds, open on the most dramatic line, then show what led to it"
        onChange={(e) => setText(e.target.value)} />
      <div className="mt-2 flex flex-wrap gap-2" role="group" aria-label="Style">
        {presets.data?.map((p) => (
          <button key={p.id} type="button" title={p.how} aria-pressed={preset === p.id} onClick={() => setPreset(preset === p.id ? null : p.id)}
            className={`rounded-full border px-3 py-1 text-sm ${preset === p.id ? 'border-accent bg-accent/15 text-accent' : 'border-line text-soft hover:text-ink'}`}>
            {p.name}
          </button>
        ))}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button className="btn btn-primary" disabled={busy || run.isPending || empty} onClick={() => run.mutate()}>
          {run.isPending ? 'Starting…' : 'Make a new Short'}
        </button>
        <button className="btn" disabled={busy || make.isPending || empty} onClick={() => make.mutate()}>
          {working ? 'Planning…' : 'Only plan changes to this clip'}
        </button>
      </div>
      <p className="hint">
        A new Short is planned, rendered and checked in one go, then waits for your approval; it asks the AI twice (the plan, and the
        title and description), and your other clips stay as they are. A plan asks once, and this clip changes only when you apply it.
        Both send the AI the transcript.
      </p>
      {run.isError && <div className="mt-3"><ErrorNote>{run.error.message}</ErrorNote></div>}
      {make.isError && <div className="mt-3"><ErrorNote>{make.error.message}</ErrorNote></div>}
      {state.isError && <div className="mt-3"><ErrorNote>{state.error.message}</ErrorNote></div>}
      {s?.status === 'failed' && !working && (
        <div className="mt-3"><ErrorNote>The last plan failed: {s.error ?? 'no reason given'}</ErrorNote></div>
      )}
      {s?.plan && !working && s.job_id != null && (
        <Plan key={s.job_id} firstPlan={(clip.rank ?? 0) > 100 && s.used.plans === 1} plan={s.plan} jobId={s.job_id} project={project} clip={clip} busy={busy} unsaved={unsaved} />
      )}
      {s && s.used.plans > 0 && (
        <p className="mt-3 text-xs text-faint">
          Plans made for this clip: {s.used.plans}. They sent {s.used.requests} AI request(s), with{' '}
          {s.used.input_tokens.toLocaleString()} tokens in and {s.used.output_tokens.toLocaleString()} out, as the provider reported them.
        </p>
      )}
    </Section>
  )
}

/** firstPlan: the plan this Short was made from, so its title was written for it. */
function Plan({ firstPlan, plan, jobId, project, clip, busy, unsaved }: {
  firstPlan: boolean; plan: DirectorPlan; jobId: number; project: Project; clip: Clip; busy: boolean; unsaved: boolean
}) {
  const started = useStartedJob(project)
  const [anyway, setAnyway] = useState(false)
  const apply = useMutation({ mutationFn: () => api.applyPlan(project.id, clip.id, jobId, anyway), onSuccess: started })
  const stop = plan.applied ? null : !plan.ok ? 'This plan can’t be applied, for the reasons above.'
    : plan.stale ? 'The clip has changed since this plan was made. Plan again, or undo that change first.'
      : unsaved ? 'Apply or discard your timeline changes first.' : null
  return (
    <div className="mt-4 border-t border-line pt-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-medium">The plan</span>
        {plan.duration != null && <Badge>{plan.duration.toFixed(1)} s</Badge>}
        {plan.applied ? <Badge tone="good">Applied</Badge> : plan.ok ? null : <Badge tone="bad">Can’t be applied</Badge>}
      </div>
      {plan.instruction && <p className="mt-1 text-xs text-faint">You asked: “{plan.instruction}”</p>}
      {plan.summary && <p className="mt-2 text-sm text-soft">{plan.summary}</p>}
      <ol className="mt-3 max-h-72 space-y-2 overflow-y-auto pr-1">
        {plan.pieces.map((p, i) => (
          <li key={p.id} className="rounded-md border border-line px-3 py-2 text-sm">
            <div className="flex flex-wrap items-baseline gap-x-2">
              <span className="font-medium">{i + 1}.</span>
              <span className="tabular-nums">{clock(p.src_in)}–{clock(p.src_out)}</span>
              <span className="text-xs text-faint">
                {(p.src_out - p.src_in).toFixed(1)} s{i > 0 ? ` · ${JOIN[p.transition_in]}` : ''}{p.zoom !== 1 ? ` · zoom ${p.zoom}×` : ''}
              </span>
            </div>
            {p.why && <p className="text-soft">{p.why}</p>}
            {(p.move || p.text || p.colour || !!p.effects?.length) && (
              <p className="text-xs text-soft">
                {[p.colour && `colour: ${p.colour.toLowerCase()}`, p.move && 'camera moves', ...(p.effects ?? []).map((e) => `${EFFECTS[e.kind].toLowerCase()} at ${clock(e.at)}`),
                  p.text && `text “${p.text.text}”`].filter(Boolean).join(' · ')}
              </p>
            )}
            <p className="text-xs text-faint">{p.said ? `“${p.said}”` : 'No speech'}</p>
          </li>
        ))}
      </ol>
      <List title="Not possible in ClipForge" items={plan.not_possible} tone="text-accent" />
      <List title="Refused" items={plan.refused.map((r) => `${r.what ? `${r.what}: ` : ''}${r.reason}`)} tone="text-bad" />
      <List title="Good to know" items={plan.notes} tone="text-soft" />
      <List title="Cuts inside a word" items={plan.problems} tone="text-accent" />
      {!plan.applied && plan.ok && plan.problems.length > 0 && (
        <label className="mt-2 flex items-center gap-2 text-sm">
          <input type="checkbox" checked={anyway} onChange={(e) => setAnyway(e.target.checked)} /> Cut here anyway
        </label>
      )}
      {!plan.applied && plan.ok && !plan.stale && plan.replaces_your_edits && (
        <p className="mt-3 text-sm text-accent">This plan replaces the changes you made by hand. Undo brings them back.</p>
      )}
      {!plan.applied && (
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <button className="btn btn-primary" disabled={busy || apply.isPending || stop !== null || (plan.problems.length > 0 && !anyway)}
            onClick={() => apply.mutate()}>
            {apply.isPending ? 'Applying…' : 'Apply this plan'}
          </button>
          {stop && <span className="text-sm text-soft">{stop}</span>}
        </div>
      )}
      {plan.applied && !firstPlan && (
        <p className="mt-3 text-sm text-soft">
          The clip keeps its earlier title, description and part label. Check them before you publish.
        </p>
      )}
      {apply.isError && <div className="mt-3"><ErrorNote>{apply.error.message}</ErrorNote></div>}
    </div>
  )
}
