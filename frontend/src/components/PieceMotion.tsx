import { useState } from 'react'
import type { ClipCamera, EffectKind, PieceText, TextAnimation, TimelineOp, TimelinePiece } from '../api'
import { EFFECTS, TEXT_ANIMATIONS } from '../format'

const PLAIN: ClipCamera = { x: 0, y: 0, zoom: 1, push_in: null }
const NEW_TEXT: PieceText = { text: '', delay: 0, seconds: 2.5, animation: 'pop', position: 'top' }
const r2 = (t: number) => Math.round(t * 100) / 100

/** What moves on one piece: its camera, effects at one moment, and a text. */
export function PieceMotion({ n, piece, words, locked, playhead, onOps }: {
  n: number; piece: TimelinePiece; words: { s: number; e: number; w: string }[]; locked: boolean
  playhead: number | null  // where the playhead is, in seconds of the video, when it is in this piece
  onOps: (ops: TimelineOp[]) => void
}) {
  const start = piece.camera ?? PLAIN
  const [end, setEnd] = useState<ClipCamera>(piece.move ?? start)
  const [kind, setKind] = useState<EffectKind>('punch')
  const [text, setText] = useState<PieceText>(piece.text ?? NEW_TEXT)
  const move = (to: ClipCamera | null) => onOps([{ op: 'SET_MOVE', id: piece.id, to }])
  const saveEnd = () => { if (JSON.stringify(end) !== JSON.stringify(piece.move)) move({ ...end, push_in: null }) }
  const near = (at: number) => words.find((w) => at >= w.s - 0.05 && at < w.e)?.w
  const textChanged = JSON.stringify(text) !== JSON.stringify(piece.text ?? NEW_TEXT)
  return (
    <fieldset disabled={locked} className="space-y-4 text-sm">
      <legend className="text-sm font-semibold">Motion and text for piece {n}</legend>
      <div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-soft">Camera move</span>
          <button type="button" className="btn h-8 px-3" onClick={() => move({ ...start, zoom: Math.min(2.5, r2(start.zoom * 1.25)), push_in: null })}>Slowly closer</button>
          <button type="button" className="btn h-8 px-3" onClick={() => {
            const near = Math.min(2.5, r2(start.zoom * 1.25))
            onOps([{ op: 'SET_CAMERA', id: piece.id, camera: { ...start, zoom: near, push_in: null } }, { op: 'SET_MOVE', id: piece.id, to: { ...start, push_in: null } }])
          }}>Slowly wider</button>
          {piece.move && <button type="button" className="text-xs text-accent hover:underline" onClick={() => move(null)}>Keep it still</button>}
        </div>
        {piece.move && (
          <div className="mt-2 space-y-1">
            <p className="text-xs text-faint">Where the camera has got to by the end of the piece. It starts from the piece’s own camera.</p>
            {([['zoom', 'Zoom', 1, 2.5, 0.05], ['x', 'Left / right', -0.5, 0.5, 0.01], ['y', 'Up / down', -0.5, 0.5, 0.01]] as const).map(([k, label, min, max, step]) => (
              <label key={k} className="flex items-center gap-3">
                <span className="w-20 shrink-0 text-soft">{label}</span>
                <input type="range" className="w-full accent-accent" aria-label={`${label} at the end`} min={min} max={max} step={step} value={end[k]}
                  onChange={(e) => setEnd({ ...end, [k]: e.target.valueAsNumber })} onPointerUp={saveEnd} onKeyUp={saveEnd} />
                <span className="w-12 shrink-0 text-right tabular-nums">{k === 'zoom' ? `${end.zoom.toFixed(2)}×` : `${Math.round(end[k] * 100)}%`}</span>
              </label>
            ))}
          </div>
        )}
      </div>

      <div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="text-soft" htmlFor="piece-effect">Effect</label>
          <select id="piece-effect" className="input h-8 w-auto py-0" value={kind} onChange={(e) => setKind(e.target.value as EffectKind)}>
            {Object.entries(EFFECTS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
          </select>
          <button type="button" className="btn h-8 px-3" disabled={playhead === null || piece.effects.length >= 4}
            onClick={() => onOps([{ op: 'SET_EFFECTS', id: piece.id, effects: [...piece.effects, { kind, at: playhead! }] }])}>
            Add at playhead
          </button>
          {playhead === null && <span className="text-xs text-faint">Click inside piece {n} to place the playhead.</span>}
        </div>
        <ul className="mt-2 space-y-1">
          {piece.effects.map((e, i) => (
            <li key={`${e.kind}-${e.at}`} className="flex items-center gap-2">
              <span>{EFFECTS[e.kind]}</span>
              <span className="text-xs tabular-nums text-faint">{(e.at - piece.src_in).toFixed(1)} s into the piece{near(e.at) ? `, on “${near(e.at)}”` : ''}</span>
              <button type="button" className="text-xs text-accent hover:underline" aria-label={`Remove ${EFFECTS[e.kind]}`}
                onClick={() => onOps([{ op: 'SET_EFFECTS', id: piece.id, effects: piece.effects.filter((_, j) => j !== i) }])}>Remove</button>
            </li>
          ))}
        </ul>
      </div>

      <div>
        <label className="label" htmlFor="piece-text">Text on screen</label>
        <input id="piece-text" className="input" maxLength={60} value={text.text} placeholder="For example: Two years later"
          onChange={(e) => setText({ ...text, text: e.target.value })} />
        <div className="mt-2 grid grid-cols-2 gap-2">
          <select className="input h-9" aria-label="How the text comes in" value={text.animation} onChange={(e) => setText({ ...text, animation: e.target.value as TextAnimation })}>
            {Object.entries(TEXT_ANIMATIONS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
          </select>
          <select className="input h-9" aria-label="Where the text goes" value={text.position} onChange={(e) => setText({ ...text, position: e.target.value as PieceText['position'] })}>
            <option value="top">Top</option><option value="centre">Middle</option><option value="bottom">Bottom</option>
          </select>
          <label className="flex items-center gap-2"><span className="text-soft">After</span>
            <input type="number" className="input h-9" min={0} max={60} step={0.1} value={text.delay} onChange={(e) => setText({ ...text, delay: e.target.valueAsNumber || 0 })} /> s</label>
          <label className="flex items-center gap-2"><span className="text-soft">For</span>
            <input type="number" className="input h-9" min={1} max={6} step={0.1} value={text.seconds} onChange={(e) => setText({ ...text, seconds: e.target.valueAsNumber || 1 })} /> s</label>
        </div>
        <div className="mt-2 flex items-center gap-3">
          <button type="button" className="btn h-8 px-3" disabled={!text.text.trim() || !textChanged}
            onClick={() => onOps([{ op: 'SET_TEXT', id: piece.id, text }])}>{piece.text ? 'Change text' : 'Add text'}</button>
          {piece.text && <button type="button" className="text-xs text-accent hover:underline" onClick={() => onOps([{ op: 'SET_TEXT', id: piece.id, text: null }])}>Remove text</button>}
        </div>
        <p className="hint">Your own words, not a caption. It is moved if it would cover a face, the captions or a label. Motion and text show after rendering, not in the draft.</p>
      </div>
    </fieldset>
  )
}
