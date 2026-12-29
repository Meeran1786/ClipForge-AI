import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { ApiError, api, type Clip, type Project, type TimelineCheck, type TimelineOp, type TimelineState } from '../api'
import { AgentCards, forClip } from '../components/AgentCards'
import { DirectorPanel } from '../components/DirectorPanel'
import { StudioRunPanel } from '../components/StudioRunPanel'
import { StudioPreview, type PreviewHandle } from '../components/StudioPreview'
import { StudioTimeline, type Draft } from '../components/StudioTimeline'
import { ErrorNote, Section, Spinner } from '../ui'
import { ClipWorkspace, clipLabel, FinalPanel, useStartedJob } from './ClipEditor'

/** The owner's changes since the last render. The server checks each one against the timeline's rules; none is stored until applied. */
function useDraft(project: Project, clip: Clip, base: TimelineState): Draft {
  const refresh = useStartedJob(project)
  const [steps, setSteps] = useState<TimelineOp[][]>([])
  const [undone, setUndone] = useState<TimelineOp[][]>([])
  const [checked, setChecked] = useState<TimelineCheck | null>(null)
  const [refused, setRefused] = useState<string | null>(null)

  const started = () => {
    setSteps([])
    setUndone([])
    setChecked(null)
    refresh()
  }
  const check = useMutation({
    mutationFn: (v: { steps: TimelineOp[][]; undone: TimelineOp[][] }) =>
      v.steps.length ? api.checkTimeline(project.id, clip.id, v.steps.flat()) : Promise.resolve(null),
    onSuccess: (result, v) => {
      if (result && !result.ok) {
        // the server names pieces by id; the page numbers them in playing order
        const items = (checked?.timeline ?? base.timeline).video.items
        setRefused(result.refused.map((r) => r.reason.replace(/\bp\d+\b/g, (id) => {
          const i = items.findIndex((p) => p.id === id)
          return i < 0 ? 'you added' : String(i + 1)
        })).join('; '))
        return
      }
      setRefused(null)
      setSteps(v.steps)
      setUndone(v.undone)
      setChecked(result)
    },
  })
  const apply = useMutation({ mutationFn: (anyway: boolean) => api.applyTimeline(project.id, clip.id, steps.flat(), anyway), onSuccess: started })
  const step = useMutation({ mutationFn: (to: 'undo' | 'redo') => api.stepTimeline(project.id, clip.id, to), onSuccess: started })
  const failed = check.error ?? apply.error ?? step.error
  const problems = apply.error instanceof ApiError ? (apply.error.body as { problems?: string[] } | null)?.problems : undefined

  return {
    doc: checked?.timeline ?? base.timeline,
    colours: checked?.colours ?? base.colours,
    looks: base.looks,
    changes: steps.length,
    problems: checked?.problems ?? problems ?? [],
    notes: checked?.notes ?? base.notes,
    refused,
    checking: check.isPending,
    can: { undo: steps.length > 0 || base.can_undo, redo: undone.length > 0 || (steps.length === 0 && base.can_redo) },
    add: (ops) => check.mutate({ steps: [...steps, ops], undone: [] }),
    undo: () => (steps.length ? check.mutate({ steps: steps.slice(0, -1), undone: [...undone, steps[steps.length - 1]] }) : step.mutate('undo')),
    redo: () => (undone.length ? check.mutate({ steps: [...steps, undone[undone.length - 1]], undone: undone.slice(0, -1) }) : step.mutate('redo')),
    discard: () => check.mutate({ steps: [], undone: [] }),
    apply: (anyway) => apply.mutate(anyway),
    applying: apply.isPending || step.isPending,
    error: failed ? failed.message : null,
  }
}

function Studio({ project, clips, clip, base }: { project: Project; clips: Clip[]; clip: Clip; base: TimelineState }) {
  const [, setParams] = useSearchParams()
  const jobs = useQuery({ queryKey: ['jobs', project.id], queryFn: () => api.jobs(project.id) })
  const busy = (jobs.data ?? []).some((j) => j.status === 'running' || j.status === 'queued' || j.status === 'paused')
  const run = jobs.data?.find((j) => j.kind === 'agent_edit')
  const director = jobs.data?.find((j) => j.kind === 'director' && j.params?.clip_id === clip.id)
  const rendering = (jobs.data ?? []).some((j) => (j.status === 'running' || j.status === 'queued') && forClip(j, clip) && j.stages.some((x) => x.name === 'captions'))
  const draft = useDraft(project, clip, base)
  const player = useRef<PreviewHandle>(null)
  const [time, setTime] = useState(0)
  const [asDraft, setAsDraft] = useState(false)
  const changed = draft.changes > 0
  const open = (id: number) => {
    if (!changed || window.confirm('Leave this clip? Your timeline changes that aren’t applied are lost.'))
      setParams({ project: String(project.id), clip: String(id) })
  }
  useEffect(() => setAsDraft(changed), [changed])  // an edit shows as a draft at once; back to the render when there is none

  return (
    <div className="space-y-6">
      <StudioRunPanel project={project} clips={clips} job={run} current={clip.id} onOpen={open} />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,360px)_1fr]">
        <Section
          title="Preview"
          aside={
            <select aria-label="Clip" className="input h-8 w-auto py-0 text-xs" value={clip.id}
              onChange={(e) => open(Number(e.target.value))}>
              {clips.map((c) => <option key={c.id} value={c.id}>{clipLabel(c)}</option>)}
            </select>
          }
        >
          <div className="mb-3 flex gap-2" role="group" aria-label="What to preview">
            {([[false, 'Rendered'], [true, 'Draft cut']] as const).map(([v, label]) => (
              <button key={label} type="button" aria-pressed={asDraft === v} onClick={() => setAsDraft(v)}
                className={`rounded-full border px-3 py-1 text-sm ${asDraft === v ? 'border-accent bg-accent/15 text-accent' : 'border-line text-soft hover:text-ink'}`}>
                {label}
              </button>
            ))}
          </div>
          <StudioPreview ref={player} project={project} clip={clip} pieces={draft.doc.video.items} colours={draft.colours} draft={asDraft} busy={busy} time={time} onTime={setTime} />
          {rendering && !asDraft && clip.has_vertical && <p className="mt-2 text-sm text-accent">Rendering the new version. Until it finishes, this is the one before.</p>}
          {changed && !asDraft && <p className="mt-2 text-sm text-accent">This is the last render, without your unapplied changes.</p>}
        </Section>
        <DirectorPanel key={clip.id} project={project} clip={clip} job={director} busy={busy} unsaved={changed} />
      </div>
      <StudioTimeline project={project} clip={clip} draft={draft} busy={busy} time={time} onSeek={(t) => (player.current ? player.current.seek(t) : setTime(t))} />
      <div className="grid gap-6 xl:grid-cols-2">
        <AgentCards jobs={jobs.data ?? []} clip={clip} />
        <div className="space-y-3">
          <FinalPanel project={project} clip={clip} busy={busy} />
          <p className="text-xs text-faint">
            Layout, title and caption word fixes are in the{' '}
            <Link className="text-accent hover:underline" to={`/editor?project=${project.id}&clip=${clip.id}`}>Clip editor</Link>.
          </p>
        </div>
      </div>
    </div>
  )
}

function Loaded({ project, clips, clip }: { project: Project; clips: Clip[]; clip: Clip }) {
  const q = useQuery({
    queryKey: ['timeline', clip.id, project.updated_at],
    queryFn: () => api.timeline(project.id, clip.id),
    placeholderData: (old, prev) => (prev?.queryKey[1] === clip.id ? old : undefined),
  })
  if (q.isError) return <ErrorNote>{q.error.message}</ErrorNote>
  if (!q.data) return <Spinner />
  // a new stored version starts the draft again; a mere status change doesn't
  return <Studio key={`${clip.id}-${JSON.stringify(q.data.timeline)}`} project={project} clips={clips} clip={clip} base={q.data} />
}

export default function AgentStudio() {
  return <ClipWorkspace view="studio">{(project, clips, clip) => <Loaded project={project} clips={clips} clip={clip} />}</ClipWorkspace>
}
