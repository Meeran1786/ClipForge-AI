import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { api, type Clip, type Project, type ThumbDesign } from '../api'
import { Badge, ErrorNote, Section, Spinner } from '../ui'

const PART_LABEL = { sharpness: 'Sharp', brightness: 'Light', face: 'Face', clear: 'No caption' } as const

/** Thumbnail studio (11.4): real frames of the final Short, ranked by measurement; the owner's design. */
export function ThumbnailPanel({ project, clip }: { project: Project; clip: Clip }) {
  const qc = useQueryClient()
  const key = ['thumbnail', project.id, clip.id]
  const state = useQuery({ queryKey: key, queryFn: () => api.thumbnail(project.id, clip.id) })
  const [draft, setDraft] = useState<ThumbDesign | null>(null)
  const data = state.data

  useEffect(() => {
    if (data && draft === null) {
      const best = data.candidates[0]
      setDraft(data.design ?? { ...data.defaults, t: best ? best.t : 0 })
    }
  }, [data, draft])

  const done = (s: Awaited<ReturnType<typeof api.thumbnail>>) => qc.setQueryData(key, s)
  const find = useMutation({
    mutationFn: () => api.thumbnailCandidates(project.id, clip.id),
    onSuccess: (s) => {
      done(s)
      if (s.candidates[0] && draft && !s.design) setDraft({ ...draft, t: s.candidates[0].t })
    },
  })
  const make = useMutation({ mutationFn: (d: ThumbDesign) => api.saveThumbnail(project.id, clip.id, d), onSuccess: done })
  const send = useMutation({
    mutationFn: () => api.sendThumbnail(project.id, clip.id),
    onSuccess: done,
    onSettled: () => void qc.invalidateQueries({ queryKey: key }),
  })

  if (state.isPending) return <Section title="Thumbnail"><Spinner /></Section>
  if (state.isError || !data) return <Section title="Thumbnail"><ErrorNote>{state.error?.message ?? 'Could not load'}</ErrorNote></Section>
  if (!data.has_final)
    return (
      <Section title="Thumbnail">
        <p className="text-sm text-soft">Render the final Short first: thumbnails are taken from its frames.</p>
      </Section>
    )
  const set = (patch: Partial<ThumbDesign>) => draft && setDraft({ ...draft, ...patch })
  const made = data.made_at && 'landscape' in data.files

  return (
    <Section title="Thumbnail">
      <p className="mb-3 text-sm text-soft">
        Real frames of this Short, ranked by what can be measured: sharpness, light, a face and its size, and no
        caption on screen. Nothing is generated. You choose; the ranking is only a suggestion.
      </p>
      <button type="button" className="btn" disabled={find.isPending} onClick={() => find.mutate()}>
        {find.isPending ? 'Looking at frames…' : data.candidates.length ? 'Find frames again' : 'Find frames'}
      </button>
      {data.stale && <p className="hint mt-2">The Short was rendered again since these frames were taken. Find them again.</p>}
      {find.isError && <div className="mt-3"><ErrorNote>{find.error.message}</ErrorNote></div>}

      {data.candidates.length > 0 && draft && (
        <>
          <div className="mt-4 grid grid-cols-4 gap-2">
            {data.candidates.map((c, i) => (
              <button
                key={c.file}
                type="button"
                onClick={() => set({ t: c.t })}
                title={`${c.t.toFixed(1)} s · ${Object.entries(c.parts).map(([k, v]) => `${PART_LABEL[k as keyof typeof PART_LABEL]} ${v}/10`).join(', ')}`}
                className={`overflow-hidden rounded-md border-2 text-left ${Math.abs(draft.t - c.t) < 0.005 ? 'border-accent' : 'border-transparent'}`}
              >
                <img src={api.thumbFrameUrl(project.id, clip.id, c.file)} alt={`Frame at ${c.t.toFixed(1)} s`} className="aspect-[9/16] w-full object-cover" />
                <div className="px-1 py-0.5 text-[11px] leading-tight">
                  <span className="font-medium">{c.score}</span>
                  {i === 0 && <span className="text-good"> best</span>}
                  <span className="block truncate text-faint">{c.notes.join(', ') || `${c.t.toFixed(1)} s`}</span>
                </div>
              </button>
            ))}
          </div>
          <p className="hint mt-1">{data.not_measured}</p>

          <div className="mt-4 grid gap-3">
            <label className="block">
              <span className="label">Your words (optional)</span>
              <input className="input" maxLength={60} value={draft.text} onChange={(e) => set({ text: e.target.value })}
                placeholder="A few words, or none" />
            </label>
            <div className="grid grid-cols-3 gap-2">
              <label className="block">
                <span className="label">Place</span>
                <select className="input" value={draft.position} onChange={(e) => set({ position: e.target.value as ThumbDesign['position'] })}>
                  <option value="top">Top</option>
                  <option value="centre">Centre</option>
                  <option value="bottom">Bottom</option>
                </select>
              </label>
              <label className="block">
                <span className="label">Font</span>
                <select className="input" value={draft.font} onChange={(e) => set({ font: e.target.value })}>
                  {data.fonts.map((f) => <option key={f}>{f}</option>)}
                </select>
              </label>
              <label className="block">
                <span className="label">Colour</span>
                <input type="color" className="input h-10 p-1" value={draft.text_color} onChange={(e) => set({ text_color: e.target.value.toUpperCase() })} />
              </label>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <label className="block">
                <span className="label">Size</span>
                <input type="range" min={40} max={180} value={draft.size} onChange={(e) => set({ size: Number(e.target.value) })} className="w-full" />
              </label>
              <label className="block">
                <span className="label">Logo</span>
                <select className="input" value={draft.logo ?? ''} onChange={(e) => set({ logo: e.target.value || null })}>
                  <option value="">None</option>
                  {data.logos.map((l) => <option key={l} value={l}>{l.replace(/^logo_/, '')}</option>)}
                </select>
              </label>
            </div>
            {data.logos.length === 0 && <p className="hint">Add a logo under Opening title to use it here.</p>}
            <button type="button" className="btn btn-primary" disabled={make.isPending} onClick={() => make.mutate(draft)}>
              {make.isPending ? 'Drawing…' : `Make thumbnail from ${draft.t.toFixed(1)} s`}
            </button>
            {make.isError && <ErrorNote>{make.error.message}</ErrorNote>}
          </div>
        </>
      )}

      {made && data.made_at && (
        <div className="mt-5">
          <div className="flex items-end gap-3">
            <img src={api.thumbImageUrl(project.id, clip.id, 'landscape', data.made_at)} alt="Thumbnail 1280×720" className="w-2/3 rounded-md" />
            <img src={api.thumbImageUrl(project.id, clip.id, 'vertical', data.made_at)} alt="Thumbnail 1080×1920" className="w-1/4 rounded-md" />
          </div>
          <p className="hint mt-1">1280×720 for YouTube and 1080×1920, under 2 MB. Both go into the export folder with the Short.</p>
          {data.video_id ? (
            <div className="mt-3">
              <button type="button" className="btn" disabled={send.isPending} onClick={() => send.mutate()}>
                {send.isPending ? 'Sending…' : 'Send to YouTube'}
              </button>
              <span className="hint ml-2">Sent once, when you press it. YouTube may not show custom thumbnails for Shorts.</span>
              {data.youtube && (
                <div className="mt-2 text-sm">
                  <Badge tone={data.youtube.status === 'sent' ? 'good' : 'bad'}>
                    {data.youtube.status === 'sent' ? 'Sent' : data.youtube.status === 'refused' ? 'Refused by YouTube' : 'Not sent'}
                  </Badge>
                  {data.youtube.error && <span className="ml-2 text-soft">{data.youtube.error}</span>}
                </div>
              )}
            </div>
          ) : (
            <p className="hint mt-2">After the Short is uploaded, you can send this thumbnail to YouTube from here.</p>
          )}
        </div>
      )}
    </Section>
  )
}
