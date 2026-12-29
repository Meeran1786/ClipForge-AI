import { useQuery } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { api, type CaptionAnimation, type CaptionPreset, type Clip, type ClipCamera, type ColourLook, type Project, type TimelineDoc, type TimelineOp, type TimelinePiece, type Transition } from '../api'
import { CAPTION_ANIMATIONS, duration as clock } from '../format'
import { ColourForm } from './ColourForm'
import { PieceMotion } from './PieceMotion'
import { Badge, ErrorNote, Section } from '../ui'

type Word = { s: number; e: number; w: string }
const r2 = (t: number) => Math.round(t * 100) / 100
const len = (p: TimelinePiece) => p.src_out - p.src_in
const PLAIN: ClipCamera = { x: 0, y: 0, zoom: 1, push_in: null }
const MARK: Record<Transition, string> = { cut: '', crossfade: '⤫', dip: '●' }

/** An edge inside a word moves to that word's nearer end, so a drag doesn't cut a word by accident. */
function offWord(t: number, words: Word[]) {
  const w = words.find((x) => x.s < t && t < x.e)
  return r2(w ? (t - w.s < w.e - t ? w.s : w.e) : t)
}

export interface Draft {
  doc: TimelineDoc
  colours: (number[] | null)[]
  looks: ColourLook[]
  changes: number  // steps not applied yet
  problems: string[]
  notes: string[]
  refused: string | null
  checking: boolean
  can: { undo: boolean; redo: boolean }
  add: (ops: TimelineOp[]) => void
  undo: () => void
  redo: () => void
  discard: () => void
  apply: (cutAnyway: boolean) => void
  applying: boolean
  error: string | null
}

export function StudioTimeline({ project, clip, draft, busy, time, onSeek }: {
  project: Project; clip: Clip; draft: Draft; busy: boolean; time: number; onSeek: (t: number) => void
}) {
  const { doc } = draft
  const pieces = doc.video.items
  const [picked, setPicked] = useState<string | null>(null)
  const [anyway, setAnyway] = useState(false)
  const [drag, setDrag] = useState<{ id: string; side: 'in' | 'out'; from: number; t: number; x: number; scale: number } | null>(null)
  const bar = useRef<HTMLDivElement>(null)
  const transcript = useQuery({ queryKey: ['transcript-words', project.id], queryFn: () => api.transcriptWords(project.id), staleTime: 60_000 })
  const words: Word[] = (transcript.data?.segments ?? []).flatMap((s) => s.words ?? [])
  const videoEnd = project.media?.duration ?? Infinity

  const shown = drag ? pieces.map((p) => (p.id === drag.id ? { ...p, [drag.side === 'in' ? 'src_in' : 'src_out']: drag.t } : p)) : pieces
  const total = pieces.reduce((n, p) => n + len(p), 0)
  const startOf = (list: TimelinePiece[], i: number) => list.slice(0, i).reduce((n, p) => n + len(p), 0)
  const at = Math.max(0, pieces.findIndex((p) => p.id === picked))
  const piece = pieces[at]
  const under = pieces.findIndex((p, i) => time >= startOf(pieces, i) && time < startOf(pieces, i) + len(p))
  const splitAt = under < 0 ? null : r2(pieces[under].src_in + time - startOf(pieces, under))
  const canSplit = under >= 0 && splitAt !== null && splitAt - pieces[under].src_in >= 0.3 && pieces[under].src_out - splitAt >= 0.3
  const locked = busy || draft.checking || draft.applying

  const grab = (e: React.PointerEvent, p: TimelinePiece, side: 'in' | 'out') => {
    if (locked || !bar.current) return
    e.preventDefault()
    e.stopPropagation()
    e.currentTarget.setPointerCapture(e.pointerId)
    setPicked(p.id)
    const t = side === 'in' ? p.src_in : p.src_out
    setDrag({ id: p.id, side, from: t, t, x: e.clientX, scale: total / bar.current.clientWidth })
  }
  const pull = (e: React.PointerEvent, p: TimelinePiece) => {
    if (!drag) return
    const t = drag.from + (e.clientX - drag.x) * drag.scale
    setDrag({ ...drag, t: r2(drag.side === 'in' ? Math.min(Math.max(0, t), p.src_out - 0.3) : Math.max(Math.min(videoEnd, t), p.src_in + 0.3)) })
  }
  const drop = () => {
    if (!drag) return
    const t = offWord(drag.t, words)
    if (Math.abs(t - drag.from) > 0.01) draft.add([{ op: 'TRIM_CLIP', id: drag.id, [drag.side === 'in' ? 'src_in' : 'src_out']: t }])
    setDrag(null)
  }

  return (
    <Section
      title="Timeline"
      aside={
        <span className="flex items-center gap-2 text-xs text-soft">
          <span className="tabular-nums">{pieces.length} piece(s) · {total.toFixed(1)} s</span>
          {draft.changes > 0 && <Badge tone="warn">{draft.changes} change(s) not applied</Badge>}
        </span>
      }
    >
      <div className="flex flex-wrap gap-2">
        <button className="btn h-8 px-3" disabled={locked || !canSplit} title="Split the piece under the playhead"
          onClick={() => draft.add([{ op: 'SPLIT_CLIP', id: pieces[under].id, at: splitAt! }])}>Split at playhead</button>
        <button className="btn h-8 px-3" disabled={locked || at === 0} onClick={() => draft.add([{ op: 'MOVE_CLIP', id: piece.id, to: at - 1 }])}>Move earlier</button>
        <button className="btn h-8 px-3" disabled={locked || at >= pieces.length - 1} onClick={() => draft.add([{ op: 'MOVE_CLIP', id: piece.id, to: at + 1 }])}>Move later</button>
        <button className="btn btn-danger h-8 px-3" disabled={locked || pieces.length < 2} onClick={() => draft.add([{ op: 'REMOVE_CLIP', id: piece.id }])}>Remove</button>
        <span className="flex-1" />
        <button className="btn h-8 px-3" disabled={locked || !draft.can.undo} onClick={draft.undo}
          title={draft.changes > 0 ? 'Take back your last change' : 'Go back to the version before and render it again'}>
          {draft.changes > 0 || !draft.can.undo ? 'Undo' : 'Undo and re-render'}
        </button>
        <button className="btn h-8 px-3" disabled={locked || !draft.can.redo} onClick={draft.redo}>Redo</button>
      </div>

      <div ref={bar} className="relative mt-4 h-20 select-none overflow-hidden rounded-md bg-bg" role="group" aria-label="Pieces, in playing order">
        {shown.map((p, i) => {
          const said = words.filter((w) => w.s >= p.src_in && w.s < p.src_out).map((w) => w.w).join(' ')
          const on = p.id === piece?.id
          return (
            <div key={p.id} className="absolute inset-y-0 px-px"
              style={{ left: `${(startOf(shown, i) / total) * 100}%`, width: `${(len(p) / total) * 100}%` }}>
              <button type="button" aria-pressed={on} aria-label={`Piece ${i + 1}, ${len(p).toFixed(1)} seconds`}
                className={`h-full w-full cursor-pointer overflow-hidden rounded border px-3 py-1.5 text-left ${on ? 'border-accent bg-accent/10' : 'border-line bg-raised hover:border-faint'}`}
                onClick={(e) => {
                  setPicked(p.id)
                  const box = e.currentTarget.getBoundingClientRect()
                  const share = e.clientX ? Math.min(1, Math.max(0, (e.clientX - box.left) / box.width)) : 0
                  onSeek(startOf(pieces, i) + share * len(p))
                }}>
                <span className="block truncate text-xs font-medium">
                  {i + 1} {i > 0 && <span title="Joined with a transition">{MARK[p.transition_in ?? doc.video.transition]}</span>}
                </span>
                <span className="block truncate text-[11px] tabular-nums text-soft">{clock(p.src_in)} · {len(p).toFixed(1)} s</span>
                <span className="block truncate text-[11px] text-faint">
                  {p.colour ? '◐ ' : ''}{p.move ? '⤢ ' : ''}{p.effects.length > 0 ? '✦ ' : ''}{p.text ? `T “${p.text.text}” ` : ''}{said || 'No speech'}
                </span>
              </button>
              {(['in', 'out'] as const).map((side) => (
                <span key={side} aria-hidden="true" title="Drag to trim"
                  className={`absolute inset-y-1 w-2 cursor-ew-resize touch-none rounded bg-faint/50 hover:bg-accent ${side === 'in' ? 'left-0.5' : 'right-0.5'}`}
                  onPointerDown={(e) => grab(e, p, side)} onPointerMove={(e) => pull(e, p)} onPointerUp={drop} onPointerCancel={() => setDrag(null)} />
              ))}
            </div>
          )
        })}
        {!drag && total > 0 && (
          <span aria-hidden="true" className="pointer-events-none absolute inset-y-0 w-0.5 bg-ink"
            style={{ left: `calc(${Math.min(100, (time / total) * 100)}% - 1px)` }} />
        )}
      </div>
      <p className="hint tabular-nums">
        {drag ? `New ${drag.side === 'in' ? 'start' : 'end'}: ${drag.t.toFixed(2)} s in the video` : `Playhead at ${time.toFixed(1)} s. Click a piece to select it; drag its ends to trim.`}
      </p>

      {draft.refused && <div className="mt-3"><ErrorNote>That change can’t be made: {draft.refused}</ErrorNote></div>}
      {draft.error && <div className="mt-3"><ErrorNote>{draft.error}</ErrorNote></div>}
      {draft.notes.map((n) => <p key={n} className="mt-2 text-sm text-accent">{n}</p>)}
      {draft.changes === 0 && (clip.captions?.texts ?? []).filter((t) => t.note).map((t) => (
        <p key={t.at} className="mt-2 text-sm text-soft">Text “{t.text}”: {t.note}</p>
      ))}
      {draft.changes > 0 && draft.problems.map((p) => <p key={p} className="mt-2 text-sm text-accent">{p}</p>)}
      {draft.changes > 0 && draft.problems.length > 0 && (
        <label className="mt-1 flex items-center gap-2 text-sm">
          <input type="checkbox" checked={anyway} onChange={(e) => setAnyway(e.target.checked)} /> Cut here anyway
        </label>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button className="btn btn-primary" disabled={locked || draft.changes === 0 || (draft.problems.length > 0 && !anyway)}
          onClick={() => draft.apply(anyway)}>
          {draft.applying ? 'Applying…' : 'Apply and re-render'}
        </button>
        <button className="btn" disabled={locked || draft.changes === 0} onClick={draft.discard}>Discard changes</button>
        <span className="text-xs text-faint">{busy ? 'Wait for the current run to finish before editing.' : 'Never asks the AI.'}</span>
      </div>

      {piece && (
        <div className="mt-5 grid gap-6 border-t border-line pt-4 lg:grid-cols-2">
          <div className="space-y-5">
          <PieceForm key={`${piece.id}-${piece.src_in}-${piece.src_out}-${JSON.stringify(piece.camera)}`} n={at + 1} piece={piece} first={at === 0}
            track={doc.video.transition} words={words} locked={locked} onOps={draft.add} />
          <ColourForm key={`${piece.id}-${JSON.stringify([piece.colour, doc.video.colour])}`} title={`Colour for piece ${at + 1}`} looks={draft.looks} own={piece.colour}
            base={doc.video.colour} unset="The clip’s colour" locked={locked} onChange={(colour) => draft.add([{ op: 'SET_COLOUR', id: piece.id, colour }])} />
          <ColourForm key={`all-${JSON.stringify(doc.video.colour)}`} title="Colour for the whole clip" looks={draft.looks} own={doc.video.colour}
            base={null} unset="As filmed" locked={locked} onChange={(colour) => draft.add([{ op: 'SET_COLOUR', colour }])} />
          </div>
          <div className="space-y-5">
            <PieceMotion key={`${piece.id}-${JSON.stringify([piece.camera, piece.move, piece.effects, piece.text])}`} n={at + 1} piece={piece} words={words}
              locked={locked} playhead={under === at ? splitAt : null} onOps={draft.add} />
            <AddPiece lines={transcript.data?.segments ?? []} locked={locked}
              onAdd={(a, b) => draft.add([{ op: 'ADD_CLIP', src_in: r2(a), src_out: r2(b), at: at + 1 }])} n={at + 1} />
            <WholeClip key={JSON.stringify([doc.music_gap_db, doc.video.camera, doc.caption_style])} project={project} clip={clip} doc={doc} locked={locked} onOps={draft.add} />
          </div>
        </div>
      )}
    </Section>
  )
}

function PieceForm({ n, piece, first, track, words, locked, onOps }: {
  n: number; piece: TimelinePiece; first: boolean; track: Transition; words: Word[]; locked: boolean; onOps: (ops: TimelineOp[]) => void
}) {
  const [edge, setEdge] = useState<'in' | 'out'>('in')
  const [cam, setCam] = useState<ClipCamera>(piece.camera ?? PLAIN)
  const near = words.filter((w) => w.e > piece.src_in - 6 && w.s < piece.src_out + 6)
  const trim = (side: 'in' | 'out', t: number) => {
    if (Number.isFinite(t) && Math.abs(t - (side === 'in' ? piece.src_in : piece.src_out)) > 0.001)
      onOps([side === 'in' ? { op: 'TRIM_CLIP', id: piece.id, src_in: Math.max(0, r2(t)) } : { op: 'TRIM_CLIP', id: piece.id, src_out: r2(t) }])
  }
  const saveCam = () => {
    if (JSON.stringify(cam) !== JSON.stringify(piece.camera ?? PLAIN)) onOps([{ op: 'SET_CAMERA', id: piece.id, camera: { ...cam, push_in: null } }])
  }
  return (
    <div>
      <h3 className="text-sm font-semibold">Piece {n}</h3>
      <div className="mt-2 grid grid-cols-2 gap-3">
        {(['in', 'out'] as const).map((side) => {
          const value = side === 'in' ? piece.src_in : piece.src_out
          const name = side === 'in' ? 'Start' : 'End'
          return (
            <div key={side}>
              <label className="label" htmlFor={`piece-${side}`}>{name} (s in the video)</label>
              <div className="flex items-center gap-1">
                <button type="button" className="btn px-2" aria-label={`${name} 0.1 s earlier`} disabled={locked} onClick={() => trim(side, value - 0.1)}>−</button>
                <input id={`piece-${side}`} className="input text-center tabular-nums" inputMode="decimal" defaultValue={value.toFixed(2)} disabled={locked}
                  onBlur={(e) => {
                    const typed = e.target.value
                    e.target.value = value.toFixed(2)  // an accepted change brings its own value; a refused one leaves the old
                    if (typed !== value.toFixed(2)) trim(side, Number(typed))
                  }}
                  onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur() }} />
                <button type="button" className="btn px-2" aria-label={`${name} 0.1 s later`} disabled={locked} onClick={() => trim(side, value + 0.1)}>+</button>
              </div>
            </div>
          )
        })}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
        <span className="text-soft">Clicking a word sets the</span>
        {(['in', 'out'] as const).map((m) => (
          <button key={m} type="button" aria-pressed={edge === m} onClick={() => setEdge(m)}
            className={`rounded-full border px-2.5 py-0.5 ${edge === m ? 'border-accent bg-accent/15 text-accent' : 'border-line text-soft'}`}>
            {m === 'in' ? 'start' : 'end'}
          </button>
        ))}
      </div>
      <div className="mt-2 flex max-h-32 flex-wrap gap-1 overflow-y-auto rounded-md border border-line p-2 text-sm">
        {near.length === 0 && <span className="text-faint">No speech near this piece.</span>}
        {near.map((w) => (
          <button key={w.s} type="button" disabled={locked} title={`${w.s.toFixed(2)}–${w.e.toFixed(2)} s`}
            className={`rounded px-1 hover:bg-raised ${w.s >= piece.src_in - 0.02 && w.s < piece.src_out ? 'bg-accent/15 text-ink' : 'text-faint'}`}
            onClick={() => trim(edge, edge === 'in' ? w.s : w.e)}>{w.w}</button>
        ))}
      </div>
      {!first && (
        <div className="mt-3">
          <label className="label" htmlFor="piece-join">Join with the piece before</label>
          <select id="piece-join" className="input" disabled={locked} value={piece.transition_in ?? track}
            onChange={(e) => onOps([{ op: 'SET_TRANSITION', id: piece.id, kind: e.target.value as Transition }])}>
            <option value="cut">Straight cut</option>
            <option value="crossfade">Crossfade</option>
            <option value="dip">Dip to black</option>
          </select>
        </div>
      )}
      <fieldset className="mt-3 space-y-1 text-sm" disabled={locked}>
        <legend className="label">Camera for this piece</legend>
        {([['zoom', 'Zoom', 1, 2.5, 0.05], ['x', 'Left / right', -0.5, 0.5, 0.01], ['y', 'Up / down', -0.5, 0.5, 0.01]] as const).map(([k, label, min, max, step]) => (
          <label key={k} className="flex items-center gap-3">
            <span className="w-20 shrink-0 text-soft">{label}</span>
            <input type="range" className="w-full accent-accent" min={min} max={max} step={step} value={cam[k]}
              onChange={(e) => setCam({ ...cam, [k]: e.target.valueAsNumber })} onPointerUp={saveCam} onKeyUp={saveCam} />
            <span className="w-12 shrink-0 text-right tabular-nums">{k === 'zoom' ? `${cam.zoom.toFixed(2)}×` : `${Math.round(cam[k] * 100)}%`}</span>
          </label>
        ))}
        {piece.camera && (
          <button type="button" className="text-xs text-accent hover:underline" onClick={() => onOps([{ op: 'SET_CAMERA', id: piece.id, camera: null }])}>
            Use the clip’s camera instead
          </button>
        )}
      </fieldset>
    </div>
  )
}

function AddPiece({ lines, locked, onAdd, n }: {
  lines: { id: number; start: number; end: number; text: string; words?: Word[] | null }[]; locked: boolean; onAdd: (a: number, b: number) => void; n: number
}) {
  const [find, setFind] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const hits = lines.filter((l) => l.text.toLowerCase().includes(find.trim().toLowerCase()))
  const a = Number(from), b = Number(to)
  return (
    <div>
      <h3 className="text-sm font-semibold">Add a piece after piece {n}</h3>
      <label className="label mt-2" htmlFor="find-line">Find a line in the video</label>
      <input id="find-line" className="input" value={find} placeholder="Type a word that is said" onChange={(e) => setFind(e.target.value)} />
      <ul className="mt-2 max-h-40 overflow-y-auto rounded-md border border-line">
        {hits.length === 0 && <li className="px-3 py-2 text-sm text-faint">{lines.length ? 'No line has that.' : 'This video has no transcript.'}</li>}
        {hits.slice(0, 100).map((l) => (
          <li key={l.id}>
            <button type="button" disabled={locked} className="flex w-full cursor-pointer gap-3 px-3 py-1.5 text-left text-sm text-soft hover:bg-raised hover:text-ink disabled:cursor-not-allowed"
              onClick={() => onAdd(l.words?.[0]?.s ?? l.start, l.words?.[l.words.length - 1]?.e ?? l.end)}>
              <span className="shrink-0 text-xs leading-5 tabular-nums text-faint">{clock(l.start)}</span>{l.text}
            </button>
          </li>
        ))}
      </ul>
      {hits.length > 100 && <p className="hint">Showing the first 100 of {hits.length} lines.</p>}
      <div className="mt-2 flex items-center gap-2 text-sm">
        <span className="shrink-0 text-soft">Or from</span>
        <input className="input h-9" inputMode="decimal" aria-label="From, in seconds" placeholder="s" value={from} onChange={(e) => setFrom(e.target.value)} />
        <span className="text-soft">to</span>
        <input className="input h-9" inputMode="decimal" aria-label="To, in seconds" placeholder="s" value={to} onChange={(e) => setTo(e.target.value)} />
        <button type="button" className="btn" disabled={locked || !from || !to || !(b > a)} onClick={() => onAdd(a, b)}>Add</button>
      </div>
    </div>
  )
}

function WholeClip({ project, clip, doc, locked, onOps }: {
  project: Project; clip: Clip; doc: TimelineDoc; locked: boolean; onOps: (ops: TimelineOp[]) => void
}) {
  const presets = useQuery({ queryKey: ['caption-presets'], queryFn: api.captionPresets, staleTime: Infinity })
  const [gap, setGap] = useState(doc.music_gap_db ?? project.options.music_gap_db)
  const push = doc.video.camera?.push_in ?? null
  const saveGap = () => { if (gap !== (doc.music_gap_db ?? project.options.music_gap_db)) onOps([{ op: 'SET_MUSIC_LEVEL', gap_db: gap }]) }
  return (
    <fieldset disabled={locked} className="space-y-2 text-sm">
      <legend className="mb-2 text-sm font-semibold">Whole clip</legend>
      <label className="flex items-center gap-3">
        <span className="w-28 shrink-0 text-soft">Caption style</span>
        <select className="input h-9" value={doc.caption_style?.preset ?? ''}
          onChange={(e) => onOps([{ op: 'SET_CAPTION_STYLE', style: e.target.value === '' ? null
            : { ...(doc.caption_style ?? project.options.caption_style), preset: e.target.value as CaptionPreset } }])}>
          <option value="">The project’s style</option>
          {presets.data?.presets.map((p) => <option key={p.name} value={p.name}>{p.label}</option>)}
        </select>
      </label>
      <label className="flex items-center gap-3">
        <span className="w-28 shrink-0 text-soft">Captions come in</span>
        <select className="input h-9" value={(doc.caption_style ?? project.options.caption_style).animation ?? ''}
          onChange={(e) => onOps([{ op: 'SET_CAPTION_STYLE', style: { ...(doc.caption_style ?? project.options.caption_style), animation: (e.target.value || null) as CaptionAnimation | null } }])}>
          <option value="">As the style has it</option>
          {CAPTION_ANIMATIONS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </select>
      </label>
      <label className="flex items-center gap-3">
        <span className="w-28 shrink-0 text-soft">Slow push-in</span>
        <select className="input h-9" value={push === null ? '' : String(push)}
          onChange={(e) => onOps([{ op: 'SET_CAMERA', camera: { ...(doc.video.camera ?? PLAIN), push_in: e.target.value === '' ? null : e.target.value === 'true' } }])}>
          <option value="">The project’s setting</option>
          <option value="true">On</option>
          <option value="false">Off</option>
        </select>
      </label>
      <label className="flex items-center gap-3">
        <span className="w-28 shrink-0 text-soft">Music under speech</span>
        <input type="range" className="w-full accent-accent" min={6} max={30} value={gap} onChange={(e) => setGap(e.target.valueAsNumber)} onPointerUp={saveGap} onKeyUp={saveGap} />
        <span className="w-12 shrink-0 text-right tabular-nums">−{gap} dB</span>
      </label>
      {!clip.music?.used && <p className="hint">This clip has no music now, so the level changes nothing yet.</p>}
    </fieldset>
  )
}
