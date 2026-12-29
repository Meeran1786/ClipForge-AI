import { useState } from 'react'
import type { Colour, ColourLook } from '../api'

const NATURAL: Colour = { brightness: 0, contrast: 1, saturation: 1, warmth: 0 }
const SLIDERS = [['brightness', 'Brightness', -0.2, 0.2, 0.01], ['contrast', 'Contrast', 0.6, 1.5, 0.01],
  ['saturation', 'Saturation', 0, 2, 0.01], ['warmth', 'Cool / warm', -1, 1, 0.01]] as const
const same = (a: Colour, b: Colour) => SLIDERS.every(([k]) => Math.abs(a[k] - b[k]) < 1e-6)

/** The picture's colour, for one piece or the whole clip: a look to start from, and four sliders. */
export function ColourForm({ title, looks, own, base, unset, locked, onChange }: {
  title: string; looks: ColourLook[]; own: Colour | null; base: Colour | null; unset: string; locked: boolean; onChange: (c: Colour | null) => void
}) {
  const start = own ?? base ?? NATURAL
  const [now, setNow] = useState<Colour>(start)
  const save = () => { if (!same(now, start)) onChange(now) }
  const picked = own ? looks.find((l) => same(l.colour, own))?.id ?? 'custom' : ''
  return (
    <fieldset disabled={locked} className="space-y-1 text-sm">
      <legend className="mb-2 text-sm font-semibold">{title}</legend>
      <select className="input h-9" aria-label={`${title}: look`} value={picked}
        onChange={(e) => onChange(looks.find((l) => l.id === e.target.value)?.colour ?? null)}>
        <option value="">{unset}</option>
        {looks.filter((l) => base !== null || l.id !== 'natural' || picked === 'natural').map((l) => <option key={l.id} value={l.id}>{l.label}</option>)}
        {picked === 'custom' && <option value="custom" disabled>Custom</option>}
      </select>
      {SLIDERS.map(([k, label, min, max, step]) => (
        <label key={k} className="flex items-center gap-3">
          <span className="w-20 shrink-0 text-soft">{label}</span>
          <input type="range" className="w-full accent-accent" min={min} max={max} step={step} value={now[k]}
            onChange={(e) => setNow({ ...now, [k]: e.target.valueAsNumber })} onPointerUp={save} onKeyUp={save} />
          <span className="w-12 shrink-0 text-right tabular-nums">{Math.round(now[k] * 100)}%</span>
        </label>
      ))}
    </fieldset>
  )
}
