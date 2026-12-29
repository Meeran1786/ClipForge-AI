import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, type ProjectOptions, type SourceKind } from '../api'
import { OptionsForm, optionsError } from '../components/OptionsForm'
import { RightsFields, type RightsValue } from '../components/RightsFields'
import { downloadBlocker, SOURCE_LABEL } from '../format'
import { Badge, ErrorNote, PageHeader, Section, Spinner } from '../ui'

function platformOf(url: string): Exclude<SourceKind, 'local'> | null {
  let host: string
  try {
    const u = new URL(url.trim())
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return null
    host = u.hostname.toLowerCase()
  } catch {
    return null
  }
  const is = (h: string) => host === h || host.endsWith(`.${h}`)
  if (is('youtube.com') || is('youtu.be')) return 'youtube'
  if (is('twitch.tv')) return 'twitch'
  if (is('kick.com')) return 'kick'
  return null
}

export default function NewProject() {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const system = useQuery({ queryKey: ['system'], queryFn: api.system, staleTime: 60_000 })
  const defaults = useQuery({ queryKey: ['defaults'], queryFn: api.defaults })

  const [source, setSource] = useState<'url' | 'local'>('url')
  const [url, setUrl] = useState('')
  const [path, setPath] = useState('')
  const [title, setTitle] = useState('')
  const [rights, setRights] = useState<RightsValue>({ status: 'unverified', creator: '', note: '' })
  const [options, setOptions] = useState<ProjectOptions | null>(null)
  const [permissionId, setPermissionId] = useState<number | null>(null)
  const approved = useQuery({ queryKey: ['approved-streamers'], queryFn: api.approvedStreamers })
  const choosePermission = (id: string) => {
    const st = approved.data?.find((a) => String(a.id) === id)
    setPermissionId(st ? st.id : null)
    setRights(st ? { status: 'creator_permission', creator: st.name, note: st.note } : { status: 'unverified', creator: '', note: '' })
  }

  useEffect(() => {
    if (defaults.data && options === null) setOptions(defaults.data)
  }, [defaults.data, options])

  const pick = useMutation({
    mutationFn: api.pickFile,
    onSuccess: (r) => {
      if (r.path) setPath((p) => (p.trim() ? `${p.trimEnd()}\n${r.path}` : r.path!))
    },
  })

  const create = useMutation({
    mutationFn: api.createProject,
    onSuccess: (project) => {
      void qc.invalidateQueries({ queryKey: ['projects'] })
      void qc.invalidateQueries({ queryKey: ['stats'] })
      navigate(`/analysis/${project.id}`)
    },
  })
  const batch = useMutation({
    mutationFn: api.createProjects,
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: ['projects'] })
      void qc.invalidateQueries({ queryKey: ['stats'] })
      if (r.skipped.length === 0) navigate('/')
    },
  })

  if (!options || !system.data) {
    if (defaults.isError) return <ErrorNote>{defaults.error.message}</ErrorNote>
    if (system.isError) return <ErrorNote>{system.error.message}</ErrorNote>
    return <Spinner />
  }

  const lines = (source === 'url' ? url : path).split(/\r?\n/).map((l) => l.trim()).filter(Boolean)
  const several = lines.length > 1
  const platform = platformOf(lines[0] ?? '')
  const badLink = source === 'url' ? lines.find((l) => platformOf(l) === null) : undefined
  const sourceError =
    lines.length === 0
      ? source === 'url' ? 'Paste a video link.' : 'Choose a video file.'
      : badLink !== undefined
        ? `${several ? `“${badLink}” is` : 'That is'} not a YouTube, Twitch or Kick link. For other videos, use a local file.`
        : lines.length > 20
          ? 'At most 20 videos at once.'
          : null
  const problem = sourceError ?? optionsError(options)
  const blocker = source === 'url' ? downloadBlocker(rights.status, rights.creator, rights.note) : null

  const shared = {
    creator: rights.status === 'own' ? undefined : rights.creator.trim() || undefined,
    rights_status: rights.status,
    rights_note: rights.status === 'own' ? undefined : rights.note.trim() || undefined,
    rights_expires: rights.status === 'own' ? null : rights.expires || null,
    rights_restrictions: rights.status === 'own' ? undefined : rights.restrictions?.trim() || undefined,
    options,
  }
  const item = (l: string) => (source === 'url' ? { source, url: l } : { source, path: l })
  const send = (allowDuplicate = false, only?: string[]) => {
    if (several || only) {
      batch.mutate({ ...shared, items: (only ?? lines).map(item), allow_duplicate: allowDuplicate })
      return
    }
    create.mutate({ ...shared, ...item(lines[0]), title: title.trim() || undefined,
      permission_id: permissionId ?? undefined, allow_duplicate: allowDuplicate })
  }
  const duplicate = create.isError && create.error.message.startsWith('Already a project')

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (problem) return
    send()
  }

  return (
    <form onSubmit={submit} className="max-w-3xl">
      <PageHeader title="New project" subtitle="One long video per project. ClipForge finds the moments worth turning into Shorts." />

      <div className="space-y-6">
        <Section title="Video">
          <div className="mb-5 inline-flex rounded-lg border border-line bg-bg p-1" role="tablist" aria-label="Video source">
            {(['url', 'local'] as const).map((s) => (
              <button
                key={s}
                type="button"
                role="tab"
                aria-selected={source === s}
                onClick={() => setSource(s)}
                className={`cursor-pointer rounded-md px-4 py-1.5 text-sm transition-colors ${
                  source === s ? 'bg-raised font-medium text-ink' : 'text-soft hover:text-ink'
                }`}
              >
                {s === 'url' ? 'Video link' : 'File on this computer'}
              </button>
            ))}
          </div>

          {source === 'url' ? (
            <div>
              <label className="label" htmlFor="url">
                YouTube, Twitch or Kick link
              </label>
              <div className="flex items-center gap-3">
                <textarea
                  id="url"
                  className="input h-auto min-h-10 py-2"
                  rows={several ? Math.min(lines.length + 1, 8) : 1}
                  placeholder="https://www.youtube.com/watch?v=…"
                  value={url}
                  onChange={(e) => setUrl(e.target.value)}
                  autoFocus
                />
                {platform && !several && <Badge tone="good">{SOURCE_LABEL[platform]}</Badge>}
                {several && <Badge tone="info">{lines.length} videos</Badge>}
              </div>
              <p className="hint">One link per line to add several videos: each becomes its own project with the settings below, processed one after another.</p>
              <p className="hint">
                Public videos and finished stream recordings only. ClipForge does not sign in, so private,
                members-only and age-restricted videos need to be added as a file instead.
              </p>
            </div>
          ) : (
            <div>
              <label className="label" htmlFor="path">
                Video file
              </label>
              <div className="flex gap-2">
                <textarea
                  id="path"
                  className="input h-auto min-h-10 py-2"
                  rows={several ? Math.min(lines.length + 1, 8) : 1}
                  placeholder="D:\Videos\stream.mp4"
                  value={path}
                  onChange={(e) => setPath(e.target.value)}
                />
                <button type="button" className="btn h-10 shrink-0" onClick={() => pick.mutate()} disabled={pick.isPending}>
                  {pick.isPending ? 'Choosing…' : 'Browse…'}
                </button>
              </div>
              {pick.isError && <p className="mt-1.5 text-xs text-bad">{pick.error.message}</p>}
              <p className="hint">
                The file is read where it is, not copied. Browse again, or put one path per line, to add several.
                Supported: {system.data.video_extensions.join(' ')}
              </p>
            </div>
          )}

          {!several && <div className="mt-5">
            <label className="label" htmlFor="title">
              Project name <span className="font-normal text-faint">(optional)</span>
            </label>
            <input
              id="title"
              className="input"
              placeholder={source === 'local' ? 'Defaults to the file name' : "Defaults to the video's title"}
              value={title}
              maxLength={300}
              onChange={(e) => setTitle(e.target.value)}
            />
          </div>}
        </Section>

        <Section title="Whose footage is this?">
          {approved.data && approved.data.length > 0 && (
            <div className="mb-5">
              <label className="label" htmlFor="permission">Permission recorded on the Permissions page</label>
              <select id="permission" className="input" value={permissionId ?? ''} onChange={(e) => choosePermission(e.target.value)}>
                <option value="">None: fill in the rights below</option>
                {approved.data.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name} ({a.platform}){a.conditions ? ` · ${a.conditions}` : ''}
                  </option>
                ))}
              </select>
              <p className="hint">
                ClipForge checks that the video really is from this streamer before downloading it. A link with their
                channel name in it is matched automatically.
              </p>
            </div>
          )}
          <RightsFields value={rights} onChange={(r) => { setRights(r); setPermissionId(null) }} />
          {source === 'url' && blocker && (
            <div className="mt-4 rounded-lg border border-accent/30 bg-accent/10 px-3.5 py-2.5 text-sm text-accent">
              This link will be saved but not downloaded. {blocker} You can also add the video as a file later.
            </div>
          )}
        </Section>

        <Section title="What to make">
          <OptionsForm value={options} categories={system.data.categories} onChange={setOptions} />
        </Section>

        {create.isError && (
          <ErrorNote>
            {create.error.message}
            {duplicate && (
              <button type="button" className="btn ml-3 h-8 px-3" onClick={() => send(true)}>Add anyway</button>
            )}
          </ErrorNote>
        )}
        {batch.isError && <ErrorNote>{batch.error.message}</ErrorNote>}
        {batch.data && batch.data.skipped.length > 0 && (
          <div className="rounded-lg border border-line p-3 text-sm">
            <p>{batch.data.created.length} project(s) added and queued. Not added:</p>
            <ul className="mt-1 list-disc pl-5 text-soft">
              {batch.data.skipped.map((s, i) => <li key={i}>{s.item.url ?? s.item.path}: {s.reason}</li>)}
            </ul>
            {batch.data.skipped.some((s) => s.duplicate) && (
              <button type="button" className="btn mt-2" onClick={() => send(true, batch.data!.skipped.filter((s) => s.duplicate).map((s) => (s.item.url ?? s.item.path)!))}>
                Add the repeated videos anyway
              </button>
            )}
          </div>
        )}

        <div className="flex items-center gap-4 pb-8">
          <button type="submit" className="btn btn-primary h-10 px-5" disabled={problem !== null || create.isPending || batch.isPending}>
            {create.isPending || batch.isPending
              ? 'Creating…'
              : several
                ? `Create ${lines.length} projects`
                : source === 'local'
                  ? 'Create project and prepare video'
                : blocker
                  ? 'Save project without downloading'
                  : 'Create project and download'}
          </button>
          {problem && <span className="text-sm text-soft">{problem}</span>}
        </div>
      </div>
    </form>
  )
}
