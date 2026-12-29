import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { Empty, ErrorNote, JobPanel, PageHeader, Section, Spinner } from '../ui'

/** 11.10: every job, across projects: what is running, what waits and in which order, and what finished lately. */
export default function Queue() {
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: () => api.jobs() })
  const projects = useQuery({ queryKey: ['projects'], queryFn: api.projects })
  const name = (id: number | null) => (id == null ? null : projects.data?.find((p) => p.id === id)?.title ?? `Project ${id}`)
  if (jobs.isPending) return <Spinner />
  if (jobs.isError) return <ErrorNote>{jobs.error.message}</ErrorNote>
  const active = jobs.data
    .filter((j) => ['running', 'queued', 'paused'].includes(j.status))
    .sort((a, b) => (a.status === 'running' ? -1 : b.status === 'running' ? 1 : (a.queue_position ?? 99) - (b.queue_position ?? 99)))
  const recent = jobs.data.filter((j) => !['running', 'queued', 'paused'].includes(j.status)).slice(0, 15)
  const link = (id: number | null) =>
    id == null ? null : <Link className="text-xs text-soft hover:text-ink" to={`/analysis/${id}`}>{name(id)}</Link>
  return (
    <>
      <PageHeader title="Processing queue" subtitle="One job runs at a time; the rest wait in line. Pause, move up or cancel them here." />
      <div className="space-y-6">
        <Section title={`Now and next (${active.length})`}>
          {active.length === 0 ? <Empty title="Nothing is processing">New projects and re-renders show up here.</Empty> : (
            <ul className="space-y-5">
              {active.map((j) => <li key={j.id}>{link(j.project_id)}<JobPanel job={j} /></li>)}
            </ul>
          )}
        </Section>
        <Section title="Finished lately">
          {recent.length === 0 ? <Empty title="No finished jobs yet" /> : (
            <ul className="space-y-5">
              {recent.map((j) => <li key={j.id}>{link(j.project_id)}<JobPanel job={j} /></li>)}
            </ul>
          )}
        </Section>
      </div>
    </>
  )
}
