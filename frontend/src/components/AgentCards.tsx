import { useMutation } from '@tanstack/react-query'
import { api, type Clip, type Job, type Stage } from '../api'
import { ago, type Tone } from '../format'
import { Badge, ProgressBar, Section } from '../ui'

/** Each card is a name for real job stages: what it shows is what those stages reported, nothing else. */
const AGENTS: { id: string; name: string; does: string; stages: string[] }[] = [
  { id: 'director', name: 'Director', does: 'Turns your instruction into a plan. Asks the AI once per plan.', stages: ['director'] },
  { id: 'analysis', name: 'Analysis', does: 'Speech, loud moments and scene changes, measured once per video.', stages: ['studio_check', 'audio_signals', 'video_signals', 'transcript'] },
  { id: 'cutting', name: 'Cutting', does: 'Cuts the pieces from the video.', stages: ['studio_clip', 'edit_cut', 'clips'] },
  { id: 'music', name: 'Music', does: 'Picks a licensed track, if the project uses music.', stages: ['music'] },
  { id: 'camera', name: 'Camera', does: 'Finds faces and frames the shot.', stages: ['framing'] },
  { id: 'captions', name: 'Captions', does: 'Times the words and renders the preview.', stages: ['captions'] },
  { id: 'text', name: 'Text', does: 'Title and description. Asks the AI once for a clip that has none.', stages: ['text'] },
  { id: 'qa', name: 'Render and quality', does: 'Renders the final Short and checks the file.', stages: ['final'] },
]

type State = Stage['status'] | 'paused' | 'cancelled' | 'none' | 'outdated'
const LABEL: Record<State, [string, Tone]> = {
  pending: ['Waiting', 'neutral'], running: ['Working', 'info'], done: ['Done', 'good'], failed: ['Failed', 'bad'],
  paused: ['Paused', 'warn'], cancelled: ['Cancelled', 'neutral'], none: ['Not run', 'neutral'], outdated: ['Out of date', 'warn'],
}

export function forClip(job: Job, clip: Clip) {
  const p = job.params ?? {}
  if (typeof p.clip_id === 'number') return p.clip_id === clip.id
  if (job.kind === 'agent_edit') return false // its Short isn't made yet, so it belongs to none of these clips
  return !Array.isArray(p.clip_ids) || p.clip_ids.includes(clip.id)
}

function read(stages: Stage[], job: Job): { state: State; stage: Stage } {
  const pick = (s: Stage['status']) => stages.find((x) => x.status === s)
  const failed = pick('failed')
  if (failed) return { state: 'failed', stage: failed }
  const running = pick('running')
  if (running && job.status === 'running') return { state: 'running', stage: running }
  const waiting = pick('pending') ?? running
  if (!waiting) return { state: 'done', stage: stages[stages.length - 1] }
  const state = job.status === 'paused' ? 'paused' : job.status === 'queued' || job.status === 'running' ? 'pending'
    : job.status === 'cancelled' ? 'cancelled' : 'none'
  return { state, stage: waiting }
}

export function AgentCards({ jobs, clip }: { jobs: Job[]; clip: Clip }) {
  const mine = jobs.filter((j) => forClip(j, clip))
  const active = jobs.find((j) => j.status === 'running' || j.status === 'queued' || j.status === 'paused')
  const cancel = useMutation({ mutationFn: (id: number) => api.cancelJob(id) })
  return (
    <Section
      title="Agents"
      aside={active && (
        <button className="btn h-8 px-3" disabled={cancel.isPending} onClick={() => cancel.mutate(active.id)}>
          Cancel this run
        </button>
      )}
    >
      <ul className="grid gap-2 sm:grid-cols-2">
        {AGENTS.map((a) => {
          const job = mine.find((j) => j.stages.some((s) => a.stages.includes(s.name)))
          const got = job ? read(job.stages.filter((s) => a.stages.includes(s.name)), job) : null
          // the clip changed after its last final render, so that file is gone
          const state: State = !got ? 'none' : a.id === 'qa' && got.state === 'done' && !clip.final?.exists ? 'outdated' : got.state
          const [label, tone] = LABEL[state]
          return (
            <li key={a.id} className="rounded-lg border border-line px-3 py-2.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-medium">{a.name}</span>
                <Badge tone={tone}>{label}</Badge>
              </div>
              <p className="mt-1 text-xs leading-relaxed text-faint">{a.does}</p>
              {got && state !== 'none' && (
                <p className={`mt-1 break-words text-xs ${state === 'failed' ? 'text-bad' : 'text-soft'}`}>
                  {state === 'outdated' ? 'The clip changed after its last final render.' : got.stage.message ?? ''}
                  {state === 'done' && job && <span className="text-faint"> · {ago(job.updated_at)}</span>}
                </p>
              )}
              {state === 'running' && got && <div className="mt-2"><ProgressBar value={got.stage.progress} active /></div>}
            </li>
          )
        })}
      </ul>
    </Section>
  )
}
