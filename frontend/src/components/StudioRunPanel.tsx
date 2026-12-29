import { useQuery } from '@tanstack/react-query'
import { api, type Clip, type Job, type Project } from '../api'
import { ago, clipName } from '../format'
import { ScoreBadge } from './Quality'
import { Badge, ErrorNote, JobPanel, Section } from '../ui'

const took = (s: number) => (s < 59.95 ? `${s.toFixed(1)} s` : `${Math.floor(Math.round(s) / 60)} min ${Math.round(s) % 60} s`)
const memory = (mb: number | null) => (mb == null ? '—' : mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb} MB`)

/** The newest "Make a new Short": its progress while it runs, then the Short it made and what each step used. */
export function StudioRunPanel({ project, clips, job, current, onOpen }: {
  project: Project; clips: Clip[]; job: Job | undefined; current: number; onOpen: (clipId: number) => void
}) {
  const q = useQuery({
    queryKey: ['studio-run', project.id, job?.id, job?.status],
    queryFn: () => api.studioRun(project.id),
    placeholderData: (old) => old,
  })
  if (q.isError) return <ErrorNote>{q.error.message}</ErrorNote>
  const run = q.data
  if (!run || run.job_id === null) return null
  if (job && job.status !== 'done') return <Section title="New Short"><JobPanel job={job} /></Section>
  const clip = clips.find((c) => c.id === run.clip_id)
  const qc = clip?.final?.exists ? clip.final.qc : null
  return (
    <Section title="Last new Short" aside={<span className="text-xs text-faint">{ago(run.made_at)}</span>}>
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-sm font-medium">{clip ? `${clipName(clip.rank)} · ${clip.duration.toFixed(1)} s` : 'This Short is no longer in the project.'}</span>
        {qc && <ScoreBadge q={qc} />}
        {clip && !clip.final?.exists && <Badge tone="warn">Changed since its final render</Badge>}
        {clip && (clip.review === 'approved' ? <Badge tone="good">Approved</Badge> : clip.review === 'rejected' ? <Badge>Rejected</Badge>
          : <Badge tone="warn">Waiting for your approval</Badge>)}
        {clip && clip.id !== current && <button className="btn btn-primary h-8 px-3" onClick={() => onOpen(clip.id)}>Open and review it</button>}
      </div>
      {run.instruction && <p className="mt-2 text-xs text-faint">You asked: “{run.instruction}”</p>}
      {run.summary && <p className="mt-1 text-sm text-soft">{run.summary}</p>}
      {run.not_possible.length > 0 && <p className="mt-2 text-sm text-accent">Not possible in ClipForge: {run.not_possible.join('; ')}</p>}
      {run.refused.length > 0 && <p className="mt-2 text-sm text-bad">Refused: {run.refused.map((r) => r.reason).join('; ')}</p>}
      {run.notes.map((n) => <p key={n} className="mt-1 text-sm text-soft">{n}</p>)}
      <details className="mt-3">
        <summary className="cursor-pointer text-sm text-soft">
          Took {took(run.totals.seconds)}, up to {memory(run.totals.peak_mb)} of memory, {run.totals.requests} AI request(s) sent
          {run.totals.retries > 0 && `, ${run.totals.retries} step(s) repeated`}
        </summary>
        <div className="overflow-x-auto">
          <table className="mt-2 w-full text-left text-sm">
            <thead className="text-xs text-faint">
              <tr><th className="py-1 pr-3 font-medium">Step</th><th className="pr-3 font-medium">Time</th><th className="pr-3 font-medium">Most memory</th><th className="font-medium">AI</th></tr>
            </thead>
            <tbody className="tabular-nums">
              {run.steps.map((s) => (
                <tr key={s.name} className="border-t border-line">
                  <td className="py-1.5 pr-3">{s.label}</td>
                  <td className="whitespace-nowrap pr-3 text-soft">{s.seconds == null ? '—' : took(s.seconds)}</td>
                  <td className="whitespace-nowrap pr-3 text-soft">{memory(s.peak_mb)}</td>
                  <td className="text-soft">{s.ai ? `${s.ai.model}: ${s.ai.requests} sent, ${s.ai.input_tokens?.toLocaleString() ?? '—'} tokens in, ${s.ai.output_tokens?.toLocaleString() ?? '—'} out` : 'none'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="hint">Memory is ClipForge and FFmpeg together, sampled twice a second.</p>
      </details>
    </Section>
  )
}
