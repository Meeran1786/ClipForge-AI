import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type LinkedAccount, type SocialPlatform } from '../api'
import { PostLine } from '../components/PostPanel'
import { Badge, Empty, ErrorNote, PageHeader, Section, Spinner } from '../ui'

const HOW: Record<SocialPlatform['id'], { needs: string; steps: string[]; portal?: string; keys?: [string, string] }> = {
  youtube: {
    needs: 'Uses the Google Cloud client from Settings. Choose a different Google account or channel each time you connect.',
    steps: [],
  },
  instagram: {
    needs: 'Business or creator accounts, each connected to a Facebook Page you manage. One sign-in links every account you tick.',
    portal: 'https://developers.facebook.com/apps',
    keys: ['App ID', 'App secret'],
    steps: [
      'Create an app in Meta for Developers and add Facebook Login for Business and the Instagram API to it.',
      'Allow instagram_basic, instagram_content_publish, pages_show_list, pages_read_engagement and business_management (needed when a business portfolio owns the Page). For your own accounts the standard access is enough.',
      'If Meta asks for a redirect address, use the one below. Then copy the App ID and App secret here.',
    ],
  },
  facebook: {
    needs: 'Facebook Pages you manage, not personal profiles. Uses the same Meta app as Instagram. One sign-in links every Page you tick.',
    portal: 'https://developers.facebook.com/apps',
    steps: [
      'In your Meta app, add the use case “Manage everything on your Page” and allow pages_manage_posts, pages_show_list, pages_read_engagement and business_management.',
      'Publish the app. While it is in development mode, only people with a role on the app can see what it posts.',
      'Connect, and keep every business and Page ticked that Instagram uses too.',
    ],
  },
  linkedin: {
    needs: 'Personal profiles. LinkedIn asks you to sign in again every 60 days.',
    portal: 'https://www.linkedin.com/developers/apps',
    keys: ['Client ID', 'Client secret'],
    steps: [
      'Create an app in LinkedIn Developers.',
      'Under Products, add “Share on LinkedIn” and “Sign In with LinkedIn using OpenID Connect”.',
      'Under Auth, add the redirect address below. Then copy the Client ID and Client secret here.',
    ],
  },
  x: {
    needs: 'X links the account you are signed in to at x.com. To add another one, switch accounts there first. X charges you for each post: about $0.015, or $0.20 if the text has a link.',
    portal: 'https://console.x.com',
    keys: ['Client ID', 'Client secret'],
    steps: [
      'Create one app in X’s developer console. It works for all your X accounts.',
      'In its user authentication settings choose “Read and write” and “Web App, Automated App or Bot”, and add the redirect address below exactly as it is.',
      'Buy a small amount of credits. Before you save a card, check the auto-recharge amount and set a spending limit.',
      'Copy the OAuth 2.0 Client ID and Client secret here (not the API key).',
    ],
  },
}

function Account({ a }: { a: LinkedAccount }) {
  const qc = useQueryClient()
  const [sure, setSure] = useState(false)
  const unlink = useMutation({
    mutationFn: () => api.unlinkAccount(a.id),
    onSuccess: (d) => {
      qc.setQueryData(['accounts'], d)
      void qc.invalidateQueries({ queryKey: ['posts'] })
    },
  })
  return (
    <li className="py-2.5">
      <div className="flex flex-wrap items-center gap-2">
        {a.url ? (
          <a className="text-sm font-medium hover:underline" href={a.url} target="_blank" rel="noreferrer">{a.name}</a>
        ) : (
          <span className="text-sm font-medium">{a.name}</span>
        )}
        {a.problem ? <Badge tone="bad">Connect again</Badge> : <Badge tone="good">Linked</Badge>}
        {a.expires_at && !a.problem && (
          <span className="text-xs text-faint">Sign in again before {new Date(a.expires_at).toLocaleDateString()}</span>
        )}
        <span className="ml-auto flex gap-2">
          {sure ? (
            <>
              <button className="btn btn-danger h-8 px-3" disabled={unlink.isPending} onClick={() => unlink.mutate()}>
                Unlink and cancel its waiting posts
              </button>
              <button className="btn h-8 px-3" onClick={() => setSure(false)}>Keep</button>
            </>
          ) : (
            <button className="btn h-8 px-3" aria-label={`Unlink ${a.name}`} onClick={() => setSure(true)}>Unlink</button>
          )}
        </span>
      </div>
      {a.problem && <p className="mt-1 text-xs text-bad">{a.problem}</p>}
      {unlink.error && <div className="mt-2"><ErrorNote>{unlink.error.message}</ErrorNote></div>}
    </li>
  )
}

function PlatformCard({ p, accounts, main }: { p: SocialPlatform; accounts: LinkedAccount[]; main: { title: string; url: string } | null }) {
  const qc = useQueryClient()
  const how = HOW[p.id]
  const [open, setOpen] = useState(false)
  const [id, setId] = useState('')
  const [secret, setSecret] = useState('')
  const save = useMutation({
    mutationFn: () => api.saveAccountKeys(p.id as 'instagram' | 'linkedin' | 'x', id.trim(), secret.trim()),
    onSuccess: (d) => {
      qc.setQueryData(['accounts'], d)
      setId('')
      setSecret('')
      setOpen(false)
    },
  })
  const connect = useMutation({
    mutationFn: () => api.connectAccount(p.id),
    onSuccess: ({ url }) => {
      window.open(url, '_blank', 'noopener')
    },
  })
  const showSetup = how.steps.length > 0 && (open || !p.ready)
  return (
    <Section
      title={p.name}
      aside={
        <span className="flex gap-2">
          {how.steps.length > 0 && p.ready && (
            <button className="btn h-8 px-3" onClick={() => setOpen(!open)}>
              {open ? 'Close setup' : how.keys ? 'Change app keys' : 'Setup steps'}
            </button>
          )}
          <button className="btn btn-primary h-8 px-3" disabled={!p.ready || connect.isPending} onClick={() => connect.mutate()}>
            {accounts.length || main ? 'Add another' : 'Connect'}
          </button>
        </span>
      }
    >
      <p className="text-xs text-soft">{how.needs}</p>
      {p.id === 'youtube' && !p.ready && (
        <p className="mt-2 text-xs text-accent">
          Add the Google Cloud client in <Link className="underline" to="/settings">Settings</Link> first.
        </p>
      )}
      {p.id === 'facebook' && !p.ready && (
        <p className="mt-2 text-xs text-accent">Add your Meta app's keys under Instagram first.</p>
      )}
      {(accounts.length > 0 || main) && (
        <ul className="mt-2 divide-y divide-line">
          {main && (
            <li className="flex flex-wrap items-center gap-2 py-2.5">
              <a className="text-sm font-medium hover:underline" href={main.url} target="_blank" rel="noreferrer">{main.title}</a>
              <Badge tone="info">Main channel</Badge>
              <Link className="ml-auto text-xs text-soft hover:text-ink" to="/settings">Manage in Settings</Link>
            </li>
          )}
          {accounts.map((a) => <Account key={a.id} a={a} />)}
        </ul>
      )}
      {showSetup && (
        <div className="mt-4 border-t border-line pt-4">
          <p className="mb-2 text-sm font-medium">One-time setup</p>
          <ol className="list-decimal space-y-1 pl-5 text-sm text-soft">
            {how.steps.map((s) => <li key={s}>{s}</li>)}
          </ol>
          {how.keys ? (
            <>
              <p className="mt-3 text-xs text-soft">
                Redirect address: <code className="select-all break-all text-ink">{p.redirect_uri}</code>
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                <input aria-label={`${p.name} ${how.keys[0]}`} className="input min-w-0 flex-1" placeholder={how.keys[0]} value={id}
                  autoComplete="off" onChange={(e) => setId(e.target.value)} />
                <input aria-label={`${p.name} ${how.keys[1]}`} className="input min-w-0 flex-1" placeholder={how.keys[1]} value={secret}
                  type="password" autoComplete="off" onChange={(e) => setSecret(e.target.value)} />
                <button className="btn" disabled={!id.trim() || !secret.trim() || save.isPending} onClick={() => save.mutate()}>Save</button>
                <a className="btn" href={how.portal} target="_blank" rel="noreferrer">Open {p.id === 'instagram' ? 'Meta' : p.name} apps</a>
              </div>
              <p className="hint mt-2">The keys stay on this computer, in ClipForge's data folder.</p>
            </>
          ) : (
            <a className="btn mt-3" href={how.portal} target="_blank" rel="noreferrer">Open Meta apps</a>
          )}
        </div>
      )}
      {connect.isSuccess && <p className="mt-3 text-xs text-soft">The sign-in opened in a new tab. The account appears here when it is done.</p>}
      {(save.error ?? connect.error) && <div className="mt-3"><ErrorNote>{(save.error ?? connect.error)?.message}</ErrorNote></div>}
    </Section>
  )
}

/** Every linked account, how to add more, and what is waiting to go out to them. */
export default function Accounts() {
  const data = useQuery({ queryKey: ['accounts'], queryFn: api.accounts })
  const posts = useQuery({ queryKey: ['posts'], queryFn: api.posts, refetchInterval: 60_000 })
  if (data.isPending) return <Spinner />
  if (data.isError) return <ErrorNote>{data.error.message}</ErrorNote>
  const d = data.data
  const waiting = (posts.data ?? []).filter((p) => p.state === 'scheduled' || p.state === 'sending'
    || (p.state === 'set' && new Date(p.due_at) > new Date())).reverse()
  const wrong = (posts.data ?? []).filter((p) => p.state === 'failed' || p.state === 'missed')
  const out = (posts.data ?? []).filter((p) => !waiting.includes(p) && !wrong.includes(p)).slice(0, 20)
  return (
    <>
      <PageHeader title="Accounts" subtitle="Link as many accounts as you like, then post a Short to several of them from YouTube publishing." />
      <div className="space-y-6">
        {wrong.length > 0 && (
          <Section title={`Needs you (${wrong.length})`}>
            <ul className="divide-y divide-line">{wrong.map((p) => <PostLine key={p.id} post={p} titled />)}</ul>
          </Section>
        )}
        <Section title={`Waiting to go out (${waiting.length})`}>
          <p className="mb-2 text-xs text-soft">
            Keep this computer on and ClipForge running at the time of an Instagram, Facebook, LinkedIn or X post. YouTube holds its
            own videos, so those go public either way.
          </p>
          {waiting.length === 0 ? (
            <Empty title="Nothing is waiting">Choose accounts and a time under a finished Short in <Link className="text-accent hover:underline" to="/shorts">YouTube publishing</Link>.</Empty>
          ) : (
            <ul className="divide-y divide-line">{waiting.map((p) => <PostLine key={p.id} post={p} titled />)}</ul>
          )}
        </Section>
        {d.platforms.map((p) => (
          <PlatformCard key={p.id} p={p} accounts={d.accounts.filter((a) => a.platform === p.id)}
            main={p.id === 'youtube' ? d.main_channel : null} />
        ))}
        {out.length > 0 && (
          <Section title="Posted lately">
            <ul className="divide-y divide-line">{out.map((p) => <PostLine key={p.id} post={p} titled />)}</ul>
          </Section>
        )}
        {posts.isError && <ErrorNote>{posts.error.message}</ErrorNote>}
      </div>
    </>
  )
}
