import { useQuery } from '@tanstack/react-query'
import { useRef } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { MomentsPanel } from '../components/MomentsPanel'
import { Empty, ErrorNote, PageHeader, Section, Spinner } from '../ui'

/** 11.10: the moments found in a project, on their own page (the same panel as on the project page). */
export default function Moments() {
  const [params, setParams] = useSearchParams()
  const projects = useQuery({ queryKey: ['projects'], queryFn: api.projects })
  const withMoments = (projects.data ?? []).filter((p) => p.analysis?.moments)
  const id = Number(params.get('project')) || withMoments[0]?.id
  const project = withMoments.find((p) => p.id === id)
  const moments = useQuery({
    queryKey: ['moments', id, project?.updated_at],
    queryFn: () => api.moments(id!),
    enabled: !!project,
  })
  const jobs = useQuery({ queryKey: ['jobs', id], queryFn: () => api.jobs(id!), enabled: !!project })
  const busy = (jobs.data ?? []).some((j) => ['queued', 'running', 'paused'].includes(j.status))
  const video = useRef<HTMLVideoElement>(null)
  const play = (t: number) => {
    const v = video.current
    if (!v) return
    v.currentTime = t
    v.scrollIntoView({ behavior: 'smooth', block: 'center' })
    void v.play().catch(() => undefined)
  }

  if (projects.isPending) return <Spinner />
  if (projects.isError) return <ErrorNote>{projects.error.message}</ErrorNote>
  return (
    <>
      <PageHeader
        title="Detected moments"
        subtitle="What the AI picked in each video, with its Moment Score and reasons. The score is an estimate, never a prediction."
        actions={withMoments.length > 0 && (
          <select className="input w-auto max-w-[16rem]" value={id} aria-label="Project"
            onChange={(e) => setParams({ project: e.target.value })}>
            {withMoments.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
          </select>
        )}
      />
      {!project ? (
        <Empty title="No moments yet">Moments appear here once a project has been analysed. <Link className="underline" to="/new">Start a project</Link>.</Empty>
      ) : (
        <div className="space-y-6">
          {project.has_proxy && (
            <Section title={project.title} aside={<Link className="text-xs text-soft hover:text-ink" to={`/analysis/${project.id}`}>Open the project</Link>}>
              <video ref={video} key={project.id} className="aspect-video w-full rounded-md bg-black" controls preload="metadata"
                poster={project.has_thumbnail ? `/api/projects/${project.id}/thumbnail` : undefined}
                src={`/api/projects/${project.id}/proxy`} />
            </Section>
          )}
          {moments.isPending ? <Spinner /> : moments.isError ? <ErrorNote>{moments.error.message}</ErrorNote> : (
            <MomentsPanel project={project} moments={moments.data} busy={busy} onPlay={play} />
          )}
        </div>
      )}
    </>
  )
}
