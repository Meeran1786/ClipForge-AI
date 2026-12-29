import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { api, type Daily } from '../api'
import { duration } from '../format'
import { Badge, ErrorNote, Section, Spinner } from '../ui'

function List({ title, count, empty, children }: { title: string; count?: number; empty: string; children: ReactNode[] }) {
  return (
    <div>
      <div className="mb-2 flex items-center justify-between text-xs font-medium text-soft">
        <span>{title}</span>
        {count != null && <Badge>{count}</Badge>}
      </div>
      {children.length ? <ul className="space-y-1.5 text-sm">{children}</ul> : <p className="text-sm text-faint">{empty}</p>}
    </div>
  )
}

/** The daily view: what is worth looking at today. It lists; it never starts, makes or posts anything. */
export function Today() {
  const q = useQuery({ queryKey: ['daily'], queryFn: api.daily, refetchInterval: 30_000 })
  if (q.isPending) return <Spinner />
  if (q.isError) return <ErrorNote>{q.error.message}</ErrorNote>
  return <Body d={q.data} />
}

function Body({ d }: { d: Daily }) {
  const qc = useQueryClient()
  const target = useMutation({ mutationFn: api.setDailyTarget, onSuccess: (r) => qc.setQueryData(['daily'], r) })
  const t = d.target
  return (
    <Section
      title="Today"
      aside={
        <div className="flex items-center gap-2 text-xs text-soft">
          <span title={t.note}>Target {t.today} of</span>
          <select className="input h-7 w-auto px-2 text-xs" value={t.per_day} aria-label="Daily target"
            onChange={(e) => target.mutate(Number(e.target.value))}>
            {[0, 1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
          <span>a day</span>
        </div>
      }
    >
      <p className="mb-4 text-xs text-faint">{t.note}</p>
      <div className="grid gap-6 md:grid-cols-2">
        <List title="Best unused moments" empty="No unused moments.">
          {d.candidates.map((c) => (
            <li key={c.moment_id} className="flex items-center justify-between gap-2">
              <Link className="min-w-0 truncate hover:underline" to={`/analysis/${c.project_id}`}>
                {c.project} · {duration(c.start)}–{duration(c.end)} · {c.category}
              </Link>
              <span className="shrink-0 tabular-nums text-soft" title="Moment score: an estimate, not a prediction">{c.score}</span>
            </li>
          ))}
        </List>
        <List title="Clips waiting for your review" count={d.review_total} empty="Nothing waiting.">
          {d.review.map((c) => (
            <li key={c.clip_id} className="flex items-center justify-between gap-2">
              <Link className="min-w-0 truncate hover:underline" to={`/analysis/${c.project_id}`}>
                {c.title || `${c.project} · clip ${c.clip_id}`}
              </Link>
              <span className="shrink-0 tabular-nums text-soft">{c.score ?? '—'}</span>
            </li>
          ))}
        </List>
        <List title="Approved and rendered, not yet uploaded" count={d.ready_total} empty="None ready.">
          {d.ready.map((c) => (
            <li key={c.clip_id} className="flex items-center justify-between gap-2">
              <Link className="min-w-0 truncate hover:underline" to="/shorts">{c.title || `${c.project} · clip ${c.clip_id}`}</Link>
              {c.quality != null && <span className="shrink-0 text-xs text-soft">quality {c.quality}</span>}
            </li>
          ))}
        </List>
        <List title="Scheduled (not yet public)" empty="Nothing scheduled.">
          {d.scheduled.map((r) => (
            <li key={r.clip_id} className="flex items-center justify-between gap-2">
              <span className="min-w-0 truncate">{r.title || r.project}</span>
              <span className="shrink-0 text-xs text-soft">{new Date(r.publish_at).toLocaleString()}</span>
            </li>
          ))}
        </List>
      </div>
      {d.recent.length > 0 && (
        <div className="mt-6">
          <List title="Recent results (last 14 days)" empty="">
            {d.recent.map((s) => (
              <li key={s.clip_id} className="flex items-center justify-between gap-2">
                <span className="min-w-0 truncate">{s.title}</span>
                <span className="shrink-0 text-xs text-soft">
                  {s.metrics.views == null ? 'no figures yet' : `${s.metrics.views.toLocaleString()} views`}
                  {s.too_new ? ' · too new' : ''}
                </span>
              </li>
            ))}
          </List>
          <Link to="/performance" className="mt-2 inline-block text-xs text-soft hover:underline">All figures on Performance →</Link>
        </div>
      )}
    </Section>
  )
}
