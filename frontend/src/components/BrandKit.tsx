import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { ApiError, api, LAYOUT_LABEL, type BrandFields, type BrandProfile, type Layout } from '../api'
import { Badge, ErrorNote, Spinner } from '../ui'

const EMPTY: BrandFields = {
  name: '', creator_name: '', caption_preset: null, caption_font: null, caption_color: null, highlight_color: null,
  layout: null, title_tone: '', thumbnail_font: null, thumbnail_color: null,
  watermark: { enabled: true, corner: 'top_right', opacity: 80, size: 120 },
}
const CORNER_LABEL = { top_right: 'Top right', top_left: 'Top left', bottom_left: 'Bottom left' } as const

function Colour({ label, value, onChange }: { label: string; value: string | null; onChange: (v: string | null) => void }) {
  return (
    <label className="block">
      <span className="label">{label}</span>
      <div className="flex items-center gap-2">
        <input type="color" className="input h-10 w-14 p-1" value={value ?? '#FFFFFF'} onChange={(e) => onChange(e.target.value.toUpperCase())} />
        {value ? <button type="button" className="text-xs text-soft hover:text-ink" onClick={() => onChange(null)}>Use the style's own</button>
          : <span className="text-xs text-faint">The style's own</span>}
      </div>
    </label>
  )
}

function Editor({ start, onDone }: { start: BrandProfile | null; onDone: () => void }) {
  const qc = useQueryClient()
  const [f, setF] = useState<BrandFields>(start ?? EMPTY)
  const presets = useQuery({ queryKey: ['caption-presets'], queryFn: api.captionPresets })
  const set = (patch: Partial<BrandFields>) => setF({ ...f, ...patch })
  const save = useMutation({
    mutationFn: () => (start ? api.updateBrand(start.id, f) : api.createBrand(f)),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['brands'] })
      onDone()
    },
  })
  const fonts = presets.data?.fonts.map((x) => x.name) ?? []
  return (
    <div className="space-y-3 rounded-lg border border-line p-4">
      <div className="grid grid-cols-2 gap-3">
        <label className="block"><span className="label">Profile name</span>
          <input className="input" maxLength={60} value={f.name} onChange={(e) => set({ name: e.target.value })} /></label>
        <label className="block"><span className="label">Creator name</span>
          <input className="input" maxLength={80} value={f.creator_name} onChange={(e) => set({ creator_name: e.target.value })} /></label>
        <label className="block"><span className="label">Caption style</span>
          <select className="input" value={f.caption_preset ?? ''} onChange={(e) => set({ caption_preset: (e.target.value || null) as BrandFields['caption_preset'] })}>
            <option value="">Keep the project's</option>
            {presets.data?.presets.map((p) => <option key={p.name} value={p.name}>{p.label}</option>)}
          </select></label>
        <label className="block"><span className="label">Caption font</span>
          <select className="input" value={f.caption_font ?? ''} onChange={(e) => set({ caption_font: e.target.value || null })}>
            <option value="">The style's own</option>
            {fonts.map((x) => <option key={x}>{x}</option>)}
          </select></label>
        <Colour label="Caption colour" value={f.caption_color} onChange={(v) => set({ caption_color: v })} />
        <Colour label="Spoken-word colour" value={f.highlight_color} onChange={(v) => set({ highlight_color: v })} />
        <label className="block"><span className="label">Layout</span>
          <select className="input" value={f.layout ?? ''} onChange={(e) => set({ layout: (e.target.value || null) as Layout | null })}>
            <option value="">Keep the project's</option>
            {Object.entries(LAYOUT_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select></label>
        <label className="block"><span className="label">Thumbnail font</span>
          <select className="input" value={f.thumbnail_font ?? ''} onChange={(e) => set({ thumbnail_font: e.target.value || null })}>
            <option value="">Default</option>
            {fonts.map((x) => <option key={x}>{x}</option>)}
          </select></label>
        <Colour label="Thumbnail text colour" value={f.thumbnail_color} onChange={(v) => set({ thumbnail_color: v })} />
      </div>
      <label className="block"><span className="label">Tone for titles (sent to the AI with the clip)</span>
        <input className="input" maxLength={200} value={f.title_tone} placeholder="e.g. dry humour, no hype"
          onChange={(e) => set({ title_tone: e.target.value })} /></label>
      <fieldset className="rounded-md border border-line p-3">
        <legend className="px-1 text-sm font-medium">Logo watermark</legend>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={f.watermark.enabled} onChange={(e) => set({ watermark: { ...f.watermark, enabled: e.target.checked } })} />
          Put the logo on every Short
        </label>
        <div className="mt-2 grid grid-cols-3 gap-3">
          <label className="block"><span className="label">Corner</span>
            <select className="input" value={f.watermark.corner} onChange={(e) => set({ watermark: { ...f.watermark, corner: e.target.value as BrandFields['watermark']['corner'] } })}>
              {Object.entries(CORNER_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select></label>
          <label className="block"><span className="label">Opacity {f.watermark.opacity}%</span>
            <input type="range" min={10} max={100} value={f.watermark.opacity} className="w-full"
              onChange={(e) => set({ watermark: { ...f.watermark, opacity: Number(e.target.value) } })} /></label>
          <label className="block"><span className="label">Height {f.watermark.size} px</span>
            <input type="range" min={60} max={260} value={f.watermark.size} className="w-full"
              onChange={(e) => set({ watermark: { ...f.watermark, size: Number(e.target.value) } })} /></label>
        </div>
        <p className="hint mt-1">Never over a face, the captions, the PART label, the credit or the opening title: if the chosen corner is
          not clear for the whole clip the next clear one is used, and if none is, the logo is left off and the Short says why.
          No bottom-right corner: YouTube's buttons are there.</p>
      </fieldset>
      {save.isError && <ErrorNote>{save.error.message}</ErrorNote>}
      <div className="flex gap-2">
        <button type="button" className="btn btn-primary" disabled={!f.name.trim() || save.isPending} onClick={() => save.mutate()}>
          {save.isPending ? 'Saving…' : start ? 'Save profile' : 'Create profile'}
        </button>
        <button type="button" className="btn" onClick={onDone}>Cancel</button>
      </div>
    </div>
  )
}

function Row({ b, onEdit }: { b: BrandProfile; onEdit: () => void }) {
  const qc = useQueryClient()
  const [ask, setAsk] = useState<string | null>(null)
  const refresh = () => void qc.invalidateQueries({ queryKey: ['brands'] })
  const logo = useMutation({ mutationFn: (file: File) => api.uploadBrandLogo(b.id, file), onSuccess: refresh })
  const remove = useMutation({
    mutationFn: (confirm: boolean) => api.deleteBrand(b.id, confirm),
    onSuccess: refresh,
    onError: (e) => e instanceof ApiError && e.status === 409 && setAsk(e.message),
  })
  return (
    <li className="rounded-lg border border-line p-3">
      <div className="flex flex-wrap items-center gap-3">
        {b.has_logo ? <img src={api.brandLogoUrl(b.id, b.updated_at)} alt="" className="h-10 w-10 rounded object-contain" />
          : <div className="h-10 w-10 rounded bg-raised" />}
        <div className="min-w-0 flex-1 basis-40">
          <div className="font-medium">{b.name}</div>
          <div className="truncate text-xs text-faint">
            {b.used_by.length ? `Used by ${b.used_by.length} project(s)` : 'Not used yet'}
            {b.title_tone && ` · tone: ${b.title_tone}`}
          </div>
        </div>
        {b.watermark.enabled && b.has_logo && <Badge tone="info">Watermark</Badge>}
        <label className="btn cursor-pointer">
          {logo.isPending ? 'Adding…' : b.has_logo ? 'Change logo' : 'Add logo'}
          <input type="file" accept=".png,.jpg,.jpeg,.webp" className="hidden"
            onChange={(e) => e.target.files?.[0] && logo.mutate(e.target.files[0])} />
        </label>
        <button type="button" className="btn" onClick={onEdit}>Edit</button>
        <button type="button" className="btn" onClick={() => remove.mutate(false)}>Delete</button>
      </div>
      {logo.isError && <div className="mt-2"><ErrorNote>{logo.error.message}</ErrorNote></div>}
      {ask && (
        <div className="mt-2 rounded-md border border-bad/30 bg-bad/10 p-2 text-sm">
          {ask}
          <div className="mt-2 flex gap-2">
            <button type="button" className="btn" onClick={() => { setAsk(null); remove.mutate(true) }}>Delete anyway</button>
            <button type="button" className="btn" onClick={() => setAsk(null)}>Keep it</button>
          </div>
        </div>
      )}
    </li>
  )
}

/** Settings → Brand kits: profiles reused across projects. */
export function BrandKit() {
  const brands = useQuery({ queryKey: ['brands'], queryFn: api.brands })
  const [editing, setEditing] = useState<BrandProfile | 'new' | null>(null)
  if (brands.isPending) return <Spinner />
  if (brands.isError) return <ErrorNote>{brands.error.message}</ErrorNote>
  return (
    <div className="space-y-3">
      <p className="text-sm text-soft">
        A creator's look, kept once and used on any project: caption style and colours, layout, a tone for the AI's
        titles, the thumbnail look and a logo watermark. Pick one under a project's clip settings.
      </p>
      {brands.data.length > 0 && <ul className="space-y-2">{brands.data.map((b) => <Row key={b.id} b={b} onEdit={() => setEditing(b)} />)}</ul>}
      {editing ? (
        <Editor key={editing === 'new' ? 'new' : editing.id} start={editing === 'new' ? null : editing} onDone={() => setEditing(null)} />
      ) : (
        <button type="button" className="btn" onClick={() => setEditing('new')}>New brand profile</button>
      )}
    </div>
  )
}

/** The project's brand profile. Choosing one copies its caption look and layout into the options. */
export function BrandPicker({ value, onChange }: { value: number | null | undefined; onChange: (id: number | null, b: BrandProfile | null) => void }) {
  const brands = useQuery({ queryKey: ['brands'], queryFn: api.brands })
  if (!brands.data || brands.data.length === 0) return null
  return (
    <label className="block">
      <span className="label">Brand profile</span>
      <select className="input" value={value ?? ''} onChange={(e) => {
        const id = e.target.value ? Number(e.target.value) : null
        onChange(id, brands.data.find((b) => b.id === id) ?? null)
      }}>
        <option value="">None</option>
        {brands.data.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
      </select>
      <span className="hint">Fills the caption style and layout below (you can still change them), and adds its watermark and title tone.</span>
    </label>
  )
}
