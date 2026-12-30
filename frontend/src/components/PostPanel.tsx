import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type ShortRow, type SocialPost } from '../api'
import { Badge, ErrorNote } from '../ui'

const when = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })

function status(p: SocialPost): { tone: 'good' | 'bad' | 'warn' | 'info'; text: string } {
  if (p.state === 'posted') return { tone: 'good', text: `Posted ${when(p.posted_at ?? p.due_at)}` }
  if (p.state === 'set') return new Date(p.due_at) > new Date()
    ? { tone: 'good', text: `Goes public ${when(p.due_at)}` }
    : { tone: 'good', text: `Set to go public ${when(p.due_at)}` }
  if (p.state === 'sending') return { tone: 'info', text: 'Sending' }
  if (p.state === 'scheduled') return { tone: 'info', text: p.at_once ? 'Sending soon' : `Scheduled ${when(p.due_at)}` }
  return { tone: 'bad', text: p.state === 'missed' ? `Missed ${when(p.due_at)}` : 'Not posted' }
}

/** One Short on one account: where it stands, and what can be done about it. */
export function PostLine({ post: p, titled = false }: { post: SocialPost; titled?: boolean }) {
  const qc = useQueryClient()
  const done = () => void qc.invalidateQueries({ queryKey: ['posts'] })
  const retry = useMutation({ mutationFn: () => api.retryPost(p.id), onSuccess: done })
  const cancel = useMutation({ mutationFn: () => api.cancelPost(p.id), onSuccess: done })
  const st = status(p)
  const wrong = p.state === 'failed' || p.state === 'missed'
  const err = retry.error ?? cancel.error
  return (
    <li className="py-2 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="min-w-0">
          {titled && <span className="font-medium">{p.title} · </span>}
          {p.platform_name} · {p.account_name}
        </span>
        <Badge tone={st.tone}>{st.text}</Badge>
        <span className="ml-auto flex gap-2">
          {p.url && <a className="btn h-7 px-2 text-xs" href={p.url} target="_blank" rel="noreferrer">Open</a>}
          {wrong && (
            <button className="btn h-7 px-2 text-xs" disabled={retry.isPending} onClick={() => retry.mutate()}>
              {p.platform === 'youtube' && !p.at_once && new Date(p.due_at) > new Date() ? 'Try again' : 'Post now'}
            </button>
          )}
          {(wrong || p.state === 'scheduled' || (p.state === 'set' && new Date(p.due_at) > new Date())) && (
            <button className="btn h-7 px-2 text-xs" disabled={cancel.isPending} onClick={() => cancel.mutate()}>
              {wrong ? 'Dismiss' : 'Cancel'}
            </button>
          )}
        </span>
      </div>
      {p.note && <p className={`mt-1 text-xs ${wrong ? 'text-bad' : 'text-accent'}`}>{p.note}</p>}
      {err && <div className="mt-2"><ErrorNote>{err.message}</ErrorNote></div>}
    </li>
  )
}

type When = 'slot' | 'at' | 'now'

/** Under a finished Short: choose linked accounts, one text and a time, look at it once more, and confirm. */
export function PostPanel({ row }: { row: ShortRow }) {
  const qc = useQueryClient()
  const p = row.project
  const accounts = useQuery({ queryKey: ['accounts'], queryFn: api.accounts })
  const posts = useQuery({ queryKey: ['posts'], queryFn: api.posts, refetchInterval: 60_000 })
  const [open, setOpen] = useState(false)
  const [chosen, setChosen] = useState<number[]>([])
  const [mode, setMode] = useState<When>('slot')
  const [at, setAt] = useState('')
  const [draft, setDraft] = useState<string | null>(null)
  const [xDraft, setXDraft] = useState<string | null>(null)
  const [confirming, setConfirming] = useState(false)
  const start = useQuery({
    queryKey: ['post-text', row.id, row.meta],
    queryFn: () => api.postText(p.id, row.id),
    enabled: open,
  })
  const text = draft ?? start.data?.text ?? ''
  const xText = xDraft ?? start.data?.x_text ?? ''
  const onX = (accounts.data?.accounts ?? []).some((a) => a.platform === 'x' && chosen.includes(a.id))
  const x = useQuery({ queryKey: ['x-check', xText], queryFn: () => api.xCheck(xText), enabled: onX && !!start.data, placeholderData: (d) => d })
  const xPrice = x.data ? `$${x.data.price.toFixed(x.data.price < 0.1 ? 3 : 2)}` : ''
  const failedQc = !!row.final?.qc && !row.final.qc.passed
  const send = useMutation({
    mutationFn: () => api.makePosts(p.id, row.id, {
      account_ids: chosen, when: mode, at: mode === 'at' ? new Date(at).toISOString() : null, text, x_text: xText,
      title: row.meta?.title ?? '', confirm: true, override: failedQc,
    }),
    onSuccess: () => {
      setOpen(false)
      setChosen([])
      setConfirming(false)
      setDraft(null)
      setXDraft(null)
      void qc.invalidateQueries({ queryKey: ['posts'] })
    },
    onError: () => setConfirming(false),
  })
  if (!row.final?.exists || !accounts.data) return null
  const mine = (posts.data ?? []).filter((x) => x.clip_id === row.id && x.project_id === p.id)
  const busy = new Set(mine.filter((x) => ['scheduled', 'sending', 'set', 'posted'].includes(x.state)).map((x) => x.account_id))
  const picked = accounts.data.accounts.filter((a) => chosen.includes(a.id))
  const captioned = picked.some((a) => a.platform !== 'youtube' && a.platform !== 'x')
  const time = mode === 'now' ? 'now' : mode === 'at' ? (at ? `on ${when(new Date(at).toISOString())}` : '') : "at each account's next free posting time"

  return (
    <div className="rounded-md border border-line px-3 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-medium">Other accounts</span>
        {accounts.data.accounts.length === 0 ? (
          <span className="text-xs text-soft">
            Link more channels, Instagram, Facebook Pages, LinkedIn or X in <Link className="text-accent hover:underline" to="/accounts">Accounts</Link>.
          </span>
        ) : row.review !== 'approved' ? (
          <span className="text-xs text-soft">Approve this Short to post it.</span>
        ) : (
          <button className="btn ml-auto h-8 px-3" onClick={() => { setOpen(!open); setConfirming(false) }}>
            {open ? 'Close' : 'Post to accounts…'}
          </button>
        )}
      </div>
      {mine.length > 0 && <ul className="mt-1 divide-y divide-line">{mine.map((x) => <PostLine key={x.id} post={x} />)}</ul>}

      {open && (
        <fieldset className="mt-3 space-y-3 border-t border-line pt-3" disabled={send.isPending}>
          <div className="grid gap-1.5 sm:grid-cols-2">
            {accounts.data.accounts.map((a) => {
              const off = busy.has(a.id) || !!a.problem
              return (
                <label key={a.id} className={`flex items-start gap-2 text-sm ${off ? 'opacity-50' : ''}`}>
                  <input type="checkbox" className="mt-0.5 accent-accent" disabled={off} checked={chosen.includes(a.id)}
                    onChange={(e) => {
                      setConfirming(false)
                      setChosen(e.target.checked ? [...chosen, a.id] : chosen.filter((x) => x !== a.id))
                    }} />
                  <span>
                    {a.platform_name} · {a.name}
                    {busy.has(a.id) ? <span className="hint block">Already posted or waiting</span>
                      : a.problem && <span className="hint block">{a.problem}</span>}
                  </span>
                </label>
              )
            })}
          </div>
          {captioned && (
            <div>
              <label className="label" htmlFor={`post-text-${row.id}`}>Text for Instagram, Facebook and LinkedIn</label>
              <textarea id={`post-text-${row.id}`} className="input min-h-28 py-2 text-xs leading-relaxed" value={text}
                onChange={(e) => { setConfirming(false); setDraft(e.target.value) }} />
              <p className="hint">{text.length} characters. Keep the credit lines. YouTube channels get the Short's own title and description.</p>
            </div>
          )}
          {onX && (
            <div>
              <label className="label" htmlFor={`x-text-${row.id}`}>Text for X</label>
              <textarea id={`x-text-${row.id}`} className="input min-h-32 py-2 text-xs leading-relaxed" value={xText}
                onChange={(e) => { setConfirming(false); setXDraft(e.target.value) }} />
              {x.data && (
                <p className={`hint ${x.data.length > x.data.limit ? 'text-bad' : ''}`}>
                  {x.data.length} of {x.data.limit} characters. X charges about {xPrice} for this post
                  {x.data.links > 0 ? ' because it has a link.' : '; a link would make it $0.20.'}
                </p>
              )}
            </div>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <select aria-label="When to post" className="input h-8 w-auto py-0 text-xs" value={mode}
              onChange={(e) => { setConfirming(false); setMode(e.target.value as When) }}>
              <option value="slot">Next free posting time</option>
              <option value="at">At a chosen time</option>
              <option value="now">Now</option>
            </select>
            {mode === 'at' && (
              <input aria-label="Posting time" type="datetime-local" className="input h-8 w-auto py-0 text-xs" value={at}
                onChange={(e) => { setConfirming(false); setAt(e.target.value) }} />
            )}
            {!confirming && (
              <button className="btn btn-primary h-8 px-3" disabled={picked.length === 0 || (mode === 'at' && !at) || ((captioned || onX) && !start.data)}
                onClick={() => { send.reset(); setConfirming(true) }}>
                {mode === 'now' ? 'Post…' : 'Schedule…'}
              </button>
            )}
          </div>
          {confirming && (
            <div className="rounded-md border border-accent/40 bg-accent/5 p-3 text-sm">
              <p>
                Make “<span className="font-medium">{row.meta?.title}</span>” public {time} on{' '}
                {picked.map((a) => `${a.platform_name} · ${a.name}`).join(', ')}?
              </p>
              {failedQc && <p className="mt-1 text-xs text-bad">A quality check failed on this Short.</p>}
              {onX && x.data && <p className="mt-1 text-xs text-soft">X charges about {xPrice} for its post.</p>}
              {(captioned || onX) && mode !== 'now' && (
                <p className="mt-1 text-xs text-soft">This computer has to be on, with ClipForge running, at that time.</p>
              )}
              <div className="mt-2 flex gap-2">
                <button className="btn btn-primary h-8 px-3" onClick={() => send.mutate()}>
                  {send.isPending ? 'Saving…' : mode === 'now' ? 'Yes, post it now' : 'Yes, schedule it'}
                </button>
                <button className="btn h-8 px-3" onClick={() => setConfirming(false)}>Back</button>
              </div>
            </div>
          )}
          {send.error && <ErrorNote>{send.error.message}</ErrorNote>}
        </fieldset>
      )}
    </div>
  )
}
