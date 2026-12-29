import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, type DayFigures, type Figure, type FigureSource, type MonetizationProgram, type Performance as Perf, type PerformanceShort, type ThresholdProgress } from '../api'
import { Learning } from '../components/Learning'
import { ago } from '../format'
import type { Tone } from '../format'
import { Badge, Empty, ErrorNote, PageHeader, Section, Spinner } from '../ui'

const SOURCE: Record<FigureSource, { label: string; tone: Tone; help: string }> = {
  actual: { label: 'actual', tone: 'good', help: "YouTube's own figure (or a sum or average of them)" },
  estimated: { label: 'estimated', tone: 'warn', help: 'Worked out or rounded; not an exact figure' },
  unavailable: { label: 'unavailable', tone: 'neutral', help: 'YouTube gave no figure; it is not shown as zero' },
}

export function SourceTag({ source }: { source: FigureSource }) {
  const s = SOURCE[source]
  return (
    <span title={s.help}>
      <Badge tone={s.tone}>{s.label}</Badge>
    </span>
  )
}

const num = (v: number | null | undefined, digits = 0) =>
  v == null ? '—' : v.toLocaleString(undefined, { maximumFractionDigits: digits })

function Card({ label, f, digits = 0, suffix = '' }: { label: string; f: Figure | undefined; digits?: number; suffix?: string }) {
  if (!f) return null
  return (
    <div className="card p-4">
      <div className="flex items-start justify-between gap-2">
        <p className="text-xs text-soft">{label}</p>
        <SourceTag source={f.source} />
      </div>
      <p className="mt-2 text-2xl font-semibold tabular-nums">
        {f.value == null ? '—' : `${num(f.value, digits)}${suffix}`}
      </p>
      <p className="mt-1 text-xs text-faint">
        {f.note ?? (f.n != null ? `From ${f.n} of ${f.of} Shorts with figures` : '')}
        {f.note && f.n != null ? ` · ${f.n} of ${f.of} Shorts` : ''}
      </p>
    </div>
  )
}

export default function Performance() {
  const q = useQuery({ queryKey: ['performance'], queryFn: api.performance, refetchInterval: 30_000 })
  return (
    <div>
      <PageHeader
        title="Performance"
        subtitle="How your uploaded Shorts are doing, from your own YouTube Analytics. Figures are fetched only when you ask, and each one says whether it is actual, estimated or unavailable."
      />
      {q.isPending ? <Spinner /> : q.isError ? <ErrorNote>{q.error.message}</ErrorNote> : <Body p={q.data} />}
    </div>
  )
}

function Body({ p }: { p: Perf }) {
  return (
    <div className="space-y-6">
      <Collection p={p} />
      <MonetizationTracker />
      <div className="grid gap-3 sm:grid-cols-5">
        {(['generated', 'approved', 'uploaded', 'scheduled', 'public'] as const).map((k) => (
          <div key={k} className="card p-4">
            <p className="text-xs capitalize text-soft">{k === 'public' ? 'Public on YouTube' : k}</p>
            <p className="mt-2 text-2xl font-semibold tabular-nums">{p.counts[k]}</p>
            <p className="mt-1 text-xs text-faint">Counted by ClipForge</p>
          </div>
        ))}
      </div>
      {!p.has_data ? (
        <Empty title="No figures yet">
          {p.counts.uploaded === 0
            ? 'Upload a Short to your channel first; figures appear here after a fetch.'
            : 'Turn collection on, connect YouTube Analytics and press Fetch figures. Nothing is shown until YouTube gives real figures.'}
        </Empty>
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Card label="Views" f={p.cards.views} />
            <Card label="Engaged views" f={p.cards.engagedViews} />
            <Card label="Subscribers gained" f={p.cards.subscribersGained} />
            <Card label="Average views per Short" f={p.cards.averageViews} digits={1} />
            <Card label="Average percentage viewed" f={p.cards.averageViewPercentage} digits={1} suffix="%" />
            <Card label="Average view duration" f={p.cards.averageViewDuration} digits={1} suffix=" s" />
            <Card label="Still watching at 3 s (average)" f={p.cards.retention3s} digits={0} suffix="%" />
            <Card label="Likes" f={p.cards.likes} />
            <Card label="Comments" f={p.cards.comments} />
          </div>
          <div className="card flex items-start justify-between gap-3 p-4 text-sm">
            <div>
              <p className="font-medium">Viewed vs swiped away</p>
              <p className="mt-1 text-soft">{p.cards.swipedAway?.note}</p>
            </div>
            <SourceTag source="unavailable" />
          </div>
          {p.totals && <Totals t={p.totals} />}
          <Trends series={p.series} />
          <Ranked p={p} />
          <AllShorts shorts={p.shorts} tooNewDays={p.too_new_days} />
        </>
      )}
      {p.counts.public > 0 && <Learning />}
    </div>
  )
}

function Collection({ p }: { p: Perf }) {
  const qc = useQueryClient()
  const [msg, setMsg] = useState<string | null>(null)
  const refresh = () => void qc.invalidateQueries({ queryKey: ['performance'] })
  const toggle = useMutation({ mutationFn: api.analyticsCollection, onSuccess: refresh })
  const connect = useMutation({ mutationFn: api.analyticsConnect, onSuccess: ({ url }) => window.open(url, '_blank', 'noopener') })
  const disconnect = useMutation({ mutationFn: api.analyticsDisconnect, onSuccess: refresh })
  const fetchNow = useMutation({
    mutationFn: api.analyticsFetch,
    onSuccess: (r) => {
      setMsg(r.cached ? 'Already fetched today. Press Refresh to fetch again.' : 'Fetching… figures appear when the job ends.')
      refresh()
    },
  })
  const wipe = useMutation({
    mutationFn: api.analyticsDeleteAll,
    onSuccess: () => {
      setMsg('Every stored figure was deleted.')
      refresh()
    },
  })
  const a = p.analytics
  const err = toggle.error ?? connect.error ?? disconnect.error ?? fetchNow.error ?? wipe.error
  return (
    <Section
      title="YouTube Analytics"
      aside={
        <div className="flex gap-2">
          <Badge tone={a.enabled ? 'good' : 'neutral'}>{a.enabled ? 'Collection on' : 'Collection off'}</Badge>
          <Badge tone={a.connected ? 'good' : 'neutral'}>{a.connected ? 'Connected' : 'Not connected'}</Badge>
        </div>
      }
    >
      <p className="mb-3 text-sm text-soft">
        Read-only access, separate from uploading and Gmail. Turn on the YouTube Analytics API in your Google Cloud
        project, then connect: you sign in on Google's own page. Nothing is fetched while collection is off, and no
        figure is sent to an AI.
      </p>
      <div className="flex flex-wrap gap-2">
        <button className="btn" disabled={toggle.isPending} onClick={() => toggle.mutate(!a.enabled)}>
          {a.enabled ? 'Turn collection off' : 'Turn collection on'}
        </button>
        {a.connected ? (
          <button className="btn" disabled={disconnect.isPending} onClick={() => disconnect.mutate()}>Disconnect</button>
        ) : (
          <button className="btn" disabled={connect.isPending} onClick={() => connect.mutate()}>Connect YouTube Analytics</button>
        )}
        <button className="btn btn-primary" disabled={!a.enabled || !a.connected || fetchNow.isPending}
          onClick={() => fetchNow.mutate(false)}>Fetch figures</button>
        <button className="btn" disabled={!a.enabled || !a.connected || fetchNow.isPending}
          onClick={() => fetchNow.mutate(true)}>Refresh</button>
        <button className="btn btn-danger" disabled={wipe.isPending}
          onClick={() => window.confirm('Delete every stored figure? This cannot be undone.') && wipe.mutate()}>
          Delete all figures
        </button>
      </div>
      <p className="mt-2 text-xs text-faint">
        {a.state.last_fetch ? `Last fetched ${ago(a.state.last_fetch)}. ` : 'Never fetched. '}
        YouTube's figures arrive a day or two late; Shorts under 7 days old are marked “too new”.
      </p>
      {connect.isSuccess && !a.connected && (
        <p className="mt-2 text-xs text-soft">Google's sign-in opened in a new tab. When it says “Analytics connected”, come back here.</p>
      )}
      {msg && <p className="mt-2 text-xs text-soft">{msg}</p>}
      {a.state.last_error && <div className="mt-3"><ErrorNote>Last fetch: {a.state.last_error}</ErrorNote></div>}
      {err && <div className="mt-3"><ErrorNote>{err.message}</ErrorNote></div>}
    </Section>
  )
}

function Totals({ t }: { t: DayFigures }) {
  const rows: [string, string][] = [
    ['subscriberCount', 'Subscribers (total)'],
    ['subscribersGained_28d', 'Gained, 28 days'],
    ['subscribersLost_28d', 'Lost, 28 days'],
    ['views_28d', 'Views, 28 days'],
  ]
  return (
    <Section title="Channel" aside={<span className="text-xs text-faint">as of {t.day}</span>}>
      <div className="grid gap-4 sm:grid-cols-4">
        {rows.map(([k, label]) => (
          <div key={k}>
            <div className="flex items-center gap-2 text-xs text-soft">{label} <SourceTag source={t.sources[k] ?? 'unavailable'} /></div>
            <p className="mt-1 text-xl font-semibold tabular-nums">{num(t.metrics[k])}</p>
          </div>
        ))}
      </div>
      {t.sources.subscriberCount !== 'estimated' && typeof t.metrics.subscriberCount_why === 'string' && (
        <p className="mt-3 text-xs text-soft">Subscribers (total) is unavailable: {t.metrics.subscriberCount_why}</p>
      )}
      {t.sources.subscriberCount === 'estimated' && (
        <p className="mt-3 text-xs text-faint">YouTube rounds the subscriber total to three significant figures; gains and losses are exact.</p>
      )}
    </Section>
  )
}

/** A small hand-drawn line chart; gaps where YouTube gave no figure. */
export function LineChart({ points, height = 120 }: { points: { x: string; y: number | null }[]; height?: number }) {
  const W = 640
  const vals = points.map((p) => p.y).filter((v): v is number => v != null)
  if (vals.length < 2) return <p className="text-sm text-soft">Not enough days with figures to draw a trend.</p>
  const max = Math.max(...vals, 1)
  const step = W / Math.max(1, points.length - 1)
  let d = ''
  let pen = false
  points.forEach((p, i) => {
    if (p.y == null) {
      pen = false
      return
    }
    const x = i * step
    const y = height - 8 - (p.y / max) * (height - 16)
    d += `${pen ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`
    pen = true
  })
  return (
    <svg viewBox={`0 0 ${W} ${height}`} className="h-32 w-full" preserveAspectRatio="none" role="img"
      aria-label={`Trend from ${points[0].x} to ${points[points.length - 1].x}, highest ${max}`}>
      <line x1="0" x2={W} y1={height - 8} y2={height - 8} stroke="currentColor" className="text-line" />
      <path d={d} fill="none" stroke="currentColor" strokeWidth="2" className="text-accent" vectorEffect="non-scaling-stroke" />
    </svg>
  )
}

function Trends({ series }: { series: DayFigures[] }) {
  const [metric, setMetric] = useState('views')
  const options: [string, string][] = [
    ['views', 'Views'],
    ['engagedViews', 'Engaged views'],
    ['subscribersGained', 'Subscribers gained'],
    ['estimatedMinutesWatched', 'Minutes watched'],
  ]
  const points = series.map((d) => ({ x: d.day, y: d.sources[metric] === 'actual' ? (d.metrics[metric] ?? null) : null }))
  const missing = points.filter((p) => p.y == null).length
  return (
    <Section
      title="Channel trend (last 90 days)"
      aside={
        <select className="input h-8 w-auto" value={metric} onChange={(e) => setMetric(e.target.value)} aria-label="Figure">
          {options.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      }
    >
      {series.length === 0 ? <p className="text-sm text-soft">No daily figures yet.</p> : (
        <>
          <LineChart points={points} />
          <div className="mt-1 flex justify-between text-xs text-faint">
            <span>{series[0].day}</span>
            <span>
              Whole channel, actual daily figures{missing ? ` · ${missing} day(s) unavailable (gaps)` : ''}
            </span>
            <span>{series[series.length - 1].day}</span>
          </div>
        </>
      )}
    </Section>
  )
}

function ShortRow({ s }: { s: PerformanceShort }) {
  return (
    <tr className="border-t border-line">
      <td className="py-2 pr-3">
        {s.url ? <a className="hover:underline" href={s.url} target="_blank" rel="noreferrer">{s.title}</a> : s.title}
        <div className="text-xs text-faint">{s.project}{s.category ? ` · ${s.category}` : ''}</div>
      </td>
      <td className="py-2 pr-3 text-right tabular-nums">{num(s.metrics.views)}</td>
      <td className="py-2 pr-3 text-right tabular-nums">{num(s.views_per_day.value, 1)}</td>
      <td className="py-2 pr-3 text-right tabular-nums">{s.metrics.averageViewPercentage == null ? '—' : `${num(s.metrics.averageViewPercentage, 1)}%`}</td>
      <td className="py-2 pr-3 text-right tabular-nums">{s.metrics.retention3s == null ? '—' : `${num(s.metrics.retention3s * 100, 0)}%`}</td>
      <td className="py-2 text-right tabular-nums">{s.score ?? '—'}</td>
    </tr>
  )
}

function Table({ rows }: { rows: PerformanceShort[] }) {
  return (
    <table className="w-full text-sm">
      <thead className="text-left text-xs text-soft">
        <tr>
          <th className="pb-2 font-medium">Short</th>
          <th className="pb-2 text-right font-medium">Views</th>
          <th className="pb-2 text-right font-medium" title="Views ÷ days since it went public">Views / day</th>
          <th className="pb-2 text-right font-medium">Avg viewed</th>
          <th className="pb-2 text-right font-medium" title="Share of viewers still watching 3 seconds in (YouTube's audienceWatchRatio). Above 100% means people replayed the opening.">At 3 s</th>
          <th className="pb-2 text-right font-medium" title="ClipForge's moment score: an estimate, not a prediction">Moment score</th>
        </tr>
      </thead>
      <tbody>{rows.map((s) => <ShortRow key={s.clip_id} s={s} />)}</tbody>
    </table>
  )
}

function Ranked({ p }: { p: Perf }) {
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Section title="Best Shorts" aside={<span className="text-xs text-faint">by views per day public</span>}>
        {p.best.length ? <Table rows={p.best} /> : <p className="text-sm text-soft">No public Short older than {p.too_new_days} days has figures yet.</p>}
      </Section>
      <Section title="Weakest Shorts" aside={<span className="text-xs text-faint">by views per day public</span>}>
        {p.worst.length ? <Table rows={p.worst} /> : <p className="text-sm text-soft">Shown once more than five Shorts can be compared ({p.ranked} so far).</p>}
      </Section>
    </div>
  )
}

function AllShorts({ shorts, tooNewDays }: { shorts: PerformanceShort[]; tooNewDays: number }) {
  return (
    <Section title="Every Short on the channel" aside={<Badge>{shorts.length}</Badge>}>
      <div className="space-y-2">
        {shorts.map((s) => (
          <div key={s.clip_id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line px-3 py-2 text-sm">
            <div className="min-w-0">
              <p className="truncate font-medium">{s.title}</p>
              <p className="text-xs text-faint">
                {s.status === 'scheduled' ? 'Scheduled, not yet public' : s.status === 'public' ? `Public ${s.age_days ?? '?'} days` : 'Private'}
                {s.fetched ? ` · figures from ${s.fetched}` : ' · no figures yet'}
              </p>
            </div>
            <div className="flex items-center gap-2">
              {s.too_new && <span title={`Under ${tooNewDays} days old: too new to judge`}><Badge tone="info">too new</Badge></span>}
              <span className="tabular-nums">{num(s.metrics.views)} views</span>
              <SourceTag source={s.sources.views ?? 'unavailable'} />
            </div>
          </div>
        ))}
      </div>
    </Section>
  )
}

function Bar({ t }: { t: ThresholdProgress }) {
  const pct = t.percent ?? 0
  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <span className="text-soft">{t.label}</span>
        <span className="flex items-center gap-2">
          <span className="tabular-nums">{num(t.current)} of {num(t.target)}</span>
          <SourceTag source={t.source} />
        </span>
      </div>
      <div className="mt-1 h-2 overflow-hidden rounded-full bg-raised">
        <div className={`h-full rounded-full ${t.met ? 'bg-good' : 'bg-accent'}`} style={{ width: `${pct}%` }} />
      </div>
      {t.current != null && (
        <p className="mt-1 text-xs text-faint">
          {t.met ? 'Reached (by this estimate).' : `${num(t.remaining)} to go.`}
          {t.per_day_now != null && t.needed_per_day != null &&
            ` Your last ${t.days} days averaged ${num(t.per_day_now)} a day; holding the threshold needs about ${num(t.needed_per_day)} a day.`}
        </p>
      )}
    </div>
  )
}

function ProgramCard({ p }: { p: MonetizationProgram }) {
  const when = p.applies === 'upcoming' ? `From ${p.from}` : p.applies === 'ended' ? `Ended ${p.until}` : p.until ? `Until ${p.until}` : 'Now'
  return (
    <div className={`rounded-lg border border-line p-4 ${p.applies === 'ended' ? 'opacity-60' : ''}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="text-sm font-medium">{p.name}</p>
        <Badge tone={p.applies === 'current' ? 'info' : 'neutral'}>{when}</Badge>
      </div>
      <div className="mt-3 space-y-3">
        {p.subscribers && <Bar t={p.subscribers} />}
        {p.uploads && <Bar t={p.uploads} />}
        {p.paths.length > 1 && <p className="text-xs text-soft">and either of:</p>}
        {p.paths.map((t) => <Bar key={t.label} t={t} />)}
      </div>
      {p.note && <p className="mt-3 text-xs text-soft">{p.note}</p>}
      <a className="mt-2 inline-block text-xs text-soft hover:underline" href={p.source} target="_blank" rel="noreferrer">Source: YouTube Help</a>
    </div>
  )
}

function MonetizationTracker() {
  const q = useQuery({ queryKey: ['monetization'], queryFn: api.monetization, refetchInterval: 60_000 })
  if (q.isPending) return <Spinner />
  if (q.isError) return <ErrorNote>{q.error.message}</ErrorNote>
  const m = q.data
  const group = (g: 'entry' | 'ongoing') => m.programs.filter((p) => p.group === g)
  return (
    <Section title="Monetization tracker" aside={<span className="text-xs text-faint">thresholds checked {m.last_checked}</span>}>
      {m.check_again && (
        <div className="mb-4 rounded-lg border border-accent/30 bg-accent/10 px-3.5 py-2.5 text-sm text-accent">
          The thresholds were last checked over {m.stale_days} days ago. YouTube changes them: check the source pages
          and correct them if needed.
        </div>
      )}
      <p className="mb-4 text-sm text-soft">{m.disclaimer}</p>
      {!m.as_of && <p className="mb-4 text-sm text-soft">No channel figures yet: fetch figures above. Nothing is shown as zero.</p>}
      <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-soft">Joining the Partner Program</h3>
      <div className="grid gap-4 lg:grid-cols-3">{group('entry').map((p) => <ProgramCard key={p.id} p={p} />)}</div>
      <h3 className="mb-2 mt-6 text-xs font-semibold uppercase tracking-wide text-soft">Keeping Shorts revenue (channels already in YPP)</h3>
      <div className="grid gap-4 lg:grid-cols-3">{group('ongoing').map((p) => <ProgramCard key={p.id} p={p} />)}</div>
    </Section>
  )
}
