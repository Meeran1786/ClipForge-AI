import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { api, type Clip, type Project, type TitleSpec } from '../api'
import { Badge, ErrorNote, Section, Spinner } from '../ui'

const POSITIONS: { id: TitleSpec['position']; label: string }[] = [
  { id: 'top', label: 'Top' },
  { id: 'centre', label: 'Centre' },
  { id: 'bottom', label: 'Bottom' },
]
const IN_LABEL: Record<TitleSpec['animation_in'], string> = { pop: 'Pop in', fade: 'Fade in', slide: 'Slide up', none: 'None' }
const OUT_LABEL: Record<TitleSpec['animation_out'], string> = { fade: 'Fade out', slide: 'Slide away', none: 'None' }
const BG_LABEL: Record<TitleSpec['background'], string> = { none: 'None (outline only)', box: 'Box behind the text', band: 'Full-width band' }

function Field({ label, children, hint }: { label: string; children: React.ReactNode; hint?: string }) {
  return (
    <label className="block">
      <span className="label">{label}</span>
      {children}
      {hint && <span className="hint">{hint}</span>}
    </label>
  )
}

/** The rendered still: the real compositor and caption renderer, refreshed as the settings change. */
function LivePreview({ project, clip, spec, at }: { project: Project; clip: Clip; spec: TitleSpec; at: number }) {
  const [shot, setShot] = useState<{ url: string; moved: string | null } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const last = useRef<string | null>(null)
  const key = JSON.stringify({ spec, at })

  useEffect(() => {
    if (!spec.text.trim() || !spec.enabled) return
    const timer = window.setTimeout(() => {
      last.current = key
      setLoading(true)
      api
        .titlePreview(project.id, clip.id, spec, at)
        .then((s) => {
          if (last.current !== key) return URL.revokeObjectURL(s.url)
          setShot((old) => {
            if (old) URL.revokeObjectURL(old.url)
            return s
          })
          setError(null)
        })
        .catch((e: Error) => last.current === key && setError(e.message))
        .finally(() => last.current === key && setLoading(false))
    }, 450)
    return () => window.clearTimeout(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, project.id, clip.id])

  if (!spec.enabled || !spec.text.trim())
    return <p className="text-xs text-faint">Write a title to see it on this Short.</p>
  return (
    <div>
      <div className="relative mx-auto aspect-[9/16] w-full max-w-[260px] overflow-hidden rounded-md bg-black">
        {shot && <img src={shot.url} alt={`Preview at ${at.toFixed(1)} s`} className="h-full w-full object-contain" />}
        {(loading || !shot) && !error && (
          <div className="absolute inset-0 grid place-items-center bg-black/30"><Spinner /></div>
        )}
      </div>
      {shot?.moved && <p className="mt-2 text-xs text-accent">{shot.moved}</p>}
      {error && <p className="mt-2 text-xs text-bad">{error}</p>}
    </div>
  )
}

export function TitlePanel({ project, clip, busy }: { project: Project; clip: Clip; busy: boolean }) {
  const qc = useQueryClient()
  const key = ['title', project.id, clip.id]
  const q = useQuery({ queryKey: key, queryFn: () => api.title(project.id, clip.id) })
  const [edit, setEdit] = useState<TitleSpec | null>(null)
  const [at, setAt] = useState(1.5)
  useEffect(() => setEdit(q.data?.title ?? null), [q.data])

  const save = useMutation({
    mutationFn: (t: TitleSpec) => api.saveTitle(project.id, clip.id, t),
    onSuccess: (s) => {
      qc.setQueryData(key, s)
      void qc.invalidateQueries({ queryKey: ['clips', project.id] })
    },
  })
  const render = useMutation({
    mutationFn: () => api.renderFinal(project.id, [clip.id]),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['jobs', project.id] }),
  })
  const logo = useMutation({
    mutationFn: (f: File) => api.uploadTitleLogo(project.id, f),
    onSuccess: (r) => {
      qc.setQueryData(key, (old: typeof q.data) => (old ? { ...old, logos: r.logos } : old))
      setEdit((e) => (e ? { ...e, logo: r.logo } : e))
    },
  })

  if (q.isPending || !edit || !q.data) return <Section title="Opening title"><Spinner /></Section>
  const d = q.data
  const t = edit
  const set = (patch: Partial<TitleSpec>) => setEdit({ ...t, ...patch })
  const dirty = JSON.stringify(t) !== JSON.stringify(d.title)
  const maxAt = Math.max(0.1, Math.min(d.length, t.seconds + 0.5) - 0.05)
  const shownAt = Math.min(at, maxAt)
  const err = save.error ?? render.error ?? logo.error
  const on = t.enabled && t.text.trim() !== ''

  return (
    <Section
      title="Opening title"
      aside={on ? <Badge tone="good">On · {t.seconds.toFixed(1)} s</Badge> : <Badge>Off</Badge>}
    >
      <p className="mb-3 text-xs leading-relaxed text-soft">
        Your own words over the first seconds of this Short. It is burned into the final MP4, placed clear of the
        captions, faces and YouTube's buttons. Leave the title empty for no title.
      </p>

      <label className="mb-3 flex items-center gap-2 text-sm">
        <input type="checkbox" checked={t.enabled} onChange={(e) => set({ enabled: e.target.checked })} />
        Show a title on this Short
      </label>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_260px]">
        <div className="space-y-3">
          <Field label="Title">
            <input className="input" maxLength={90} placeholder="e.g. His robbery went wrong SO fast" value={t.text}
              onChange={(e) => set({ text: e.target.value })} />
          </Field>
          <Field label="Subtitle (optional)">
            <input className="input" maxLength={90} placeholder="e.g. wait for the ending" value={t.subtitle}
              onChange={(e) => set({ subtitle: e.target.value })} />
          </Field>

          <div>
            <span className="label">Style</span>
            <div className="flex flex-wrap gap-1.5">
              {Object.entries(d.presets).map(([id, p]) => {
                const { label, ...look } = p
                return (
                  <button key={id} className="btn h-7 px-2.5 text-xs" onClick={() => set(look)}>{label}</button>
                )
              })}
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <Field label={`Shown for ${t.seconds.toFixed(1)} s`} hint="From the first frame. 3 s is the default.">
              <input type="range" className="w-full" min={d.limits.seconds[0]} max={d.limits.seconds[1]} step={0.1}
                value={t.seconds} onChange={(e) => set({ seconds: Number(e.target.value) })} />
            </Field>
            <div>
              <span className="label">Position</span>
              <div className="flex gap-1">
                {POSITIONS.map((p) => (
                  <button key={p.id} aria-pressed={t.position === p.id}
                    className={`btn h-8 flex-1 px-2 text-xs ${t.position === p.id ? 'btn-primary' : ''}`}
                    onClick={() => set({ position: p.id })}>{p.label}</button>
                ))}
              </div>
            </div>
            <Field label="Font">
              <select className="input" value={t.font} onChange={(e) => set({ font: e.target.value })}>
                {d.fonts.map((f) => <option key={f} value={f}>{f}</option>)}
              </select>
            </Field>
            <Field label={`Size ${t.size}`}>
              <input type="range" className="w-full" min={d.limits.size[0]} max={d.limits.size[1]} value={t.size}
                onChange={(e) => set({ size: Number(e.target.value) })} />
            </Field>
            <Field label="Title colour">
              <input type="color" className="h-8 w-full" value={t.text_color} onChange={(e) => set({ text_color: e.target.value.toUpperCase() })} />
            </Field>
            <Field label="Subtitle and accent colour">
              <input type="color" className="h-8 w-full" value={t.subtitle_color} onChange={(e) => set({ subtitle_color: e.target.value.toUpperCase() })} />
            </Field>
            <Field label={`Outline ${t.outline}`}>
              <div className="flex items-center gap-2">
                <input type="range" className="w-full" min={0} max={14} value={t.outline} onChange={(e) => set({ outline: Number(e.target.value) })} />
                <input type="color" aria-label="Outline colour" className="h-8 w-10" value={t.outline_color}
                  onChange={(e) => set({ outline_color: e.target.value.toUpperCase() })} />
              </div>
            </Field>
            <Field label={`Shadow ${t.shadow}`}>
              <input type="range" className="w-full" min={0} max={10} value={t.shadow} onChange={(e) => set({ shadow: Number(e.target.value) })} />
            </Field>
            <Field label="Background">
              <select className="input" value={t.background} onChange={(e) => set({ background: e.target.value as TitleSpec['background'] })}>
                {Object.entries(BG_LABEL).map(([id, l]) => <option key={id} value={id}>{l}</option>)}
              </select>
            </Field>
            {t.background !== 'none' && (
              <Field label={`Background ${t.background_opacity}% opaque`}>
                <div className="flex items-center gap-2">
                  <input type="range" className="w-full" min={0} max={100} value={t.background_opacity}
                    onChange={(e) => set({ background_opacity: Number(e.target.value) })} />
                  <input type="color" aria-label="Background colour" className="h-8 w-10" value={t.background_color}
                    onChange={(e) => set({ background_color: e.target.value.toUpperCase() })} />
                </div>
              </Field>
            )}
            <Field label="Entry">
              <select className="input" value={t.animation_in} onChange={(e) => set({ animation_in: e.target.value as TitleSpec['animation_in'] })}>
                {Object.entries(IN_LABEL).map(([id, l]) => <option key={id} value={id}>{l}</option>)}
              </select>
            </Field>
            <Field label="Exit">
              <select className="input" value={t.animation_out} onChange={(e) => set({ animation_out: e.target.value as TitleSpec['animation_out'] })}>
                {Object.entries(OUT_LABEL).map(([id, l]) => <option key={id} value={id}>{l}</option>)}
              </select>
            </Field>
          </div>

          <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={t.uppercase} onChange={(e) => set({ uppercase: e.target.checked })} /> Capitals
            </label>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={t.accent_bar} onChange={(e) => set({ accent_bar: e.target.checked })} /> Accent bar
            </label>
          </div>

          <div>
            <span className="label">Logo (optional)</span>
            <div className="flex flex-wrap items-center gap-2">
              <select aria-label="Logo" className="input h-8 w-auto py-0 text-xs" value={t.logo ?? ''}
                onChange={(e) => set({ logo: e.target.value || null })}>
                <option value="">No logo</option>
                {d.logos.map((l) => <option key={l} value={l}>{l}</option>)}
              </select>
              {t.logo && <img src={api.titleLogoUrl(project.id, t.logo)} alt="" className="h-8 rounded bg-black/40 p-0.5" />}
              <label className="btn h-8 cursor-pointer px-3 text-xs">
                {logo.isPending ? 'Adding…' : 'Add image'}
                <input type="file" accept=".png,.jpg,.jpeg,.webp" className="hidden"
                  onChange={(e) => e.target.files?.[0] && logo.mutate(e.target.files[0])} />
              </label>
            </div>
            <span className="hint">Shown above the title. A PNG with a transparent background looks best. Use only images you own.</span>
          </div>
        </div>

        <div>
          <span className="label">Live preview at {shownAt.toFixed(1)} s</span>
          <LivePreview project={project} clip={clip} spec={t} at={shownAt} />
          <input type="range" aria-label="Preview time" className="mt-2 w-full" min={0} max={maxAt} step={0.05}
            value={shownAt} onChange={(e) => setAt(Number(e.target.value))} />
          <div className="mt-1 flex gap-1">
            {[['Entry', Math.min(0.15, maxAt)], ['Middle', Math.min(t.seconds / 2, maxAt)], ['Exit', Math.max(0, Math.min(t.seconds - 0.12, maxAt))], ['After', maxAt]].map(
              ([label, v]) => (
                <button key={label as string} className="btn h-7 flex-1 px-1 text-[11px]" onClick={() => setAt(v as number)}>{label}</button>
              ),
            )}
          </div>
          <p className="hint mt-1">Drawn by the same renderer as the final Short, with this clip's captions.</p>
        </div>
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-3">
        <button className="btn btn-primary h-8 px-3" disabled={!dirty || save.isPending} onClick={() => save.mutate(t)}>
          {save.isPending ? 'Saving…' : 'Save title'}
        </button>
        {dirty && <button className="btn h-8 px-3" onClick={() => setEdit(d.title)}>Undo changes</button>}
        <button className="btn h-8 px-3" disabled={busy || render.isPending || dirty || clip.review !== 'approved'}
          onClick={() => render.mutate()}>
          Render the final Short
        </button>
        {clip.review !== 'approved' && <span className="text-xs text-faint">Approve the clip to render it.</span>}
        {d.render_needed && <span className="text-xs text-accent">The title changed since the last render.</span>}
        {d.in_final && !d.render_needed && (
          <span className="text-xs text-good">
            In the final Short: {d.in_final.seconds} s, {d.in_final.position}{d.in_final.moved ? ` (${d.in_final.moved})` : ''}
          </span>
        )}
      </div>
      {err && <div className="mt-3"><ErrorNote>{err.message}</ErrorNote></div>}
    </Section>
  )
}
