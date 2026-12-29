import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type Project, type ShortRow } from '../api'
import { fileSize, moment } from '../format'
import { ErrorNote, Section, Spinner } from '../ui'

/** On every page: posted Shorts are about to be deleted, so download them now. */
export function DeletionNotice() {
  const cleanup = useQuery({ queryKey: ['cleanup'], queryFn: api.cleanup, refetchInterval: 60_000 })
  const leaving = cleanup.data?.shorts ?? []
  if (leaving.length === 0) return null
  return (
    <div role="status" className="mb-6 flex flex-wrap items-center gap-3 rounded-lg border border-accent/30 bg-accent/10 px-4 py-3 text-sm">
      <span className="min-w-0 flex-1 basis-64">
        {leaving.length === 1
          ? `Your posted Short “${leaving[0].title ?? 'Untitled'}” will be deleted from this computer on ${moment(leaving[0].remove_at)}.`
          : `${leaving.length} posted Shorts will be deleted from this computer, the first on ${moment(leaving[0].remove_at)}.`}{' '}
        Download what you want to keep.
      </span>
      {leaving.length === 1 && (
        <a className="btn btn-primary h-8 px-3" href={`/api/projects/${leaving[0].project_id}/clips/${leaving[0].clip_id}/final?download=1`}>
          Download
        </a>
      )}
      <Link className="btn h-8 px-3" to="/shorts">See Shorts</Link>
    </div>
  )
}

export function StorageSettings() {
  const qc = useQueryClient()
  const cleanup = useQuery({ queryKey: ['cleanup'], queryFn: api.cleanup })
  const save = useMutation({
    mutationFn: api.saveCleanup,
    onSuccess: (d) => {
      qc.setQueryData(['cleanup'], d)
      void qc.invalidateQueries({ queryKey: ['project'] })
      void qc.invalidateQueries({ queryKey: ['shorts'] })
    },
  })
  const d = cleanup.data
  const total = d?.originals.reduce((sum, o) => sum + o.bytes, 0) ?? 0
  return (
    <Section title="Storage">
      {cleanup.isError ? <ErrorNote>{cleanup.error.message}</ErrorNote> : !d ? <Spinner /> : (
        <>
          <div className="space-y-4">
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-0.5 accent-accent" checked={d.settings.originals} disabled={save.isPending}
                onChange={(e) => save.mutate({ originals: e.target.checked })} />
              <span>
                Delete original videos {d.hours} hours after their Shorts are finished
                <span className="hint block">
                  Waits until every approved Short is rendered. Clips, Shorts and transcripts stay. Videos you added
                  from your own disk are never deleted.
                </span>
              </span>
            </label>
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-0.5 accent-accent" checked={d.settings.shorts} disabled={save.isPending}
                onChange={(e) => save.mutate({ shorts: e.target.checked })} />
              <span>
                Delete posted Shorts {d.hours} hours after they go live
                <span className="hint block">
                  Waits until the Short is public on every account it was sent to, and reminds you to download it
                  first. Posts online, their figures and exported copies are not touched.
                </span>
              </span>
            </label>
          </div>
          {save.isError && <div className="mt-3"><ErrorNote>{save.error.message}</ErrorNote></div>}
          <div className="mt-5 border-t border-line pt-4">
            <div className="flex justify-between text-xs font-medium text-soft">
              <span>Downloaded original videos</span>
              <span className="tabular-nums">{fileSize(total || null)}</span>
            </div>
            {d.originals.length === 0 ? (
              <p className="mt-2 text-sm text-faint">None on this computer.</p>
            ) : (
              <ul className="mt-2 divide-y divide-line text-sm">
                {d.originals.map((o) => (
                  <li key={o.project_id} className="flex items-baseline justify-between gap-3 py-2">
                    <span className="min-w-0">
                      <Link className="break-words hover:underline" to={`/analysis/${o.project_id}`}>{o.title}</Link>
                      {o.remove_at && <span className="block text-xs text-accent">Will be deleted {moment(o.remove_at)}</span>}
                    </span>
                    <span className="shrink-0 tabular-nums text-soft">{fileSize(o.bytes)}</span>
                  </li>
                ))}
              </ul>
            )}
            <p className="hint">Open a project to delete its original now.</p>
          </div>
        </>
      )}
    </Section>
  )
}

/** The project page's line about the original video: delete it, or get it back. */
export function OriginalVideoControl({ project, busy }: { project: Project; busy: boolean }) {
  const qc = useQueryClient()
  const [confirming, setConfirming] = useState(false)
  const original = useQuery({ queryKey: ['project', project.id, 'original'], queryFn: () => api.original(project.id) })
  const refresh = () => {
    setConfirming(false)
    void qc.invalidateQueries({ queryKey: ['project', project.id] })
    void qc.invalidateQueries({ queryKey: ['jobs', project.id] })
    void qc.invalidateQueries({ queryKey: ['cleanup'] })
    void qc.invalidateQueries({ queryKey: ['system'] })
  }
  const remove = useMutation({ mutationFn: () => api.deleteOriginal(project.id), onSuccess: refresh })
  const again = useMutation({ mutationFn: () => api.originalAgain(project.id), onSuccess: refresh })
  const o = original.data
  if (!o || (!o.exists && !o.removed_at)) return null
  const error = remove.error ?? again.error

  return (
    <div className="mt-4 border-t border-line pt-4 text-sm">
      {o.removed_at ? (
        <>
          <p className="text-soft">
            The original video was deleted {moment(o.removed_at)}, freeing {fileSize(o.freed)}. Finished Shorts are kept;
            to render new ones in full quality, download it again.
          </p>
          <button className="btn mt-3" disabled={busy || again.isPending} onClick={() => again.mutate()}>
            Download original again
          </button>
        </>
      ) : confirming ? (
        <>
          <p>
            Delete the original video ({fileSize(o.bytes)})? Clips, finished Shorts and the transcript stay. To render
            more Shorts later, ClipForge has to download it again, which only works while it is still online.
          </p>
          <div className="mt-3 flex gap-2">
            <button className="btn btn-danger" disabled={remove.isPending} onClick={() => remove.mutate()}>
              {remove.isPending ? 'Deleting…' : 'Yes, delete it'}
            </button>
            <button className="btn" onClick={() => setConfirming(false)}>Keep</button>
          </div>
        </>
      ) : (
        <>
          {o.remove_at && <p className="mb-3 text-accent">The original will be deleted {moment(o.remove_at)}.</p>}
          <button className="btn" disabled={busy || o.blocker !== null} onClick={() => setConfirming(true)}>
            Delete original video ({fileSize(o.bytes)})
          </button>
          {o.blocker && !busy && <p className="hint">{o.blocker}</p>}
        </>
      )}
      {error && <div className="mt-3"><ErrorNote>{error.message}</ErrorNote></div>}
    </div>
  )
}

/** On a Short's card: when its file goes, that it went, or a button to delete it now. */
export function ShortFileControl({ row }: { row: ShortRow }) {
  const qc = useQueryClient()
  const [confirming, setConfirming] = useState(false)
  const remove = useMutation({
    mutationFn: () => api.deleteShortFile(row.project.id, row.id),
    onSuccess: () => {
      setConfirming(false)
      void qc.invalidateQueries({ queryKey: ['shorts'] })
      void qc.invalidateQueries({ queryKey: ['cleanup'] })
    },
  })
  const c = row.cleanup
  if (c?.removed_at)
    return <p className="text-xs text-soft">The finished file was deleted from this computer {moment(c.removed_at)}. Its preview and record stay.</p>
  if (!row.final?.exists) return null
  return (
    <div className="space-y-2 text-xs">
      {c?.remove_at && (
        <p className="rounded-md border border-accent/30 bg-accent/10 px-3 py-2 text-accent">
          Posted. This file will be deleted from this computer {moment(c.remove_at)}. Download it to keep a copy.
        </p>
      )}
      {confirming ? (
        <div className="flex flex-wrap items-center gap-2">
          <span>Delete the finished file from this computer? Anything already posted stays online.</span>
          <button className="btn btn-danger h-8 px-3" disabled={remove.isPending} onClick={() => remove.mutate()}>
            {remove.isPending ? 'Deleting…' : 'Yes, delete it'}
          </button>
          <button className="btn h-8 px-3" onClick={() => setConfirming(false)}>Keep</button>
        </div>
      ) : (
        <button className="text-soft hover:text-ink" onClick={() => setConfirming(true)}>
          Delete file ({fileSize(row.final.size_bytes)})
        </button>
      )}
      {remove.isError && <ErrorNote>{remove.error.message}</ErrorNote>}
    </div>
  )
}
