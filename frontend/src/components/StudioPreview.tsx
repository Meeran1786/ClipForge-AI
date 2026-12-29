import { useEffect, useImperativeHandle, useRef, useState, type Ref } from 'react'
import type { Clip, Project, TimelinePiece } from '../api'
import { Empty } from '../ui'

export interface PreviewHandle { seek: (t: number) => void }

const length = (p: TimelinePiece) => p.src_out - p.src_in
const JOIN = 0.01  // a playhead this close to a join shows the piece it opens

/** The rendered preview, or the draft: the source's preview copy played piece by piece, so a cut can be judged before rendering. */
export function StudioPreview({ ref, project, clip, pieces, colours, draft, busy, time, onTime }: {
  ref: Ref<PreviewHandle>; project: Project; clip: Clip; pieces: TimelinePiece[]; colours: (number[] | null)[]; draft: boolean; busy: boolean; time: number; onTime: (t: number) => void
}) {
  const video = useRef<HTMLVideoElement>(null)
  const index = useRef(0)
  const [playing, setPlaying] = useState(false)
  const [failed, setFailed] = useState(false)

  const starts = pieces.map((_, i) => pieces.slice(0, i).reduce((n, p) => n + length(p), 0))
  const seek = (t: number) => {
    const v = video.current
    if (!v) return
    if (draft) {
      let i = pieces.findIndex((p, n) => t < starts[n] + length(p) - JOIN)
      if (i < 0) i = pieces.length - 1
      index.current = i
      v.currentTime = Math.min(pieces[i].src_in + Math.max(0, t - starts[i]), pieces[i].src_out - 0.01)
    } else v.currentTime = t
    onTime(t)
  }
  useImperativeHandle(ref, () => ({ seek }))

  // the draft follows the edit: stop, and stay at the same place in the clip
  const shape = JSON.stringify(pieces.map((p) => [p.src_in, p.src_out]))
  useEffect(() => {
    if (!draft) return
    video.current?.pause()
    seek(Math.min(time, pieces.reduce((n, p) => n + length(p), 0)))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shape, draft])

  useEffect(() => {
    if (!draft || !playing) return
    let frame = 0
    const tick = () => {
      const v = video.current
      const p = pieces[index.current]
      if (v && p && !v.seeking) {
        if (v.currentTime >= p.src_out - 0.02) {
          if (index.current + 1 < pieces.length) {
            index.current += 1
            v.currentTime = pieces[index.current].src_in
          } else v.pause()
        } else onTime(starts[index.current] + Math.max(0, v.currentTime - p.src_in))
      }
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draft, playing, shape])

  if (!draft && !clip.has_vertical)
    return <Empty title="No rendered preview yet">{busy ? 'Rendering…' : 'It appears here after the clip is rendered.'}</Empty>

  if (!draft)
    return (
      <video ref={video} key="rendered" className="mx-auto aspect-[9/16] max-h-[560px] rounded-md bg-black" controls preload="metadata"
        src={`/api/projects/${project.id}/clips/${clip.id}/vertical?v=${encodeURIComponent(project.updated_at)}`}
        onLoadedMetadata={(e) => { if (time > 0) e.currentTarget.currentTime = time }}
        onTimeUpdate={(e) => onTime(e.currentTarget.currentTime)} />
    )
  const under = pieces.findIndex((p, n) => time < starts[n] + length(p) - JOIN)
  const colour = colours[under < 0 ? pieces.length - 1 : under]
  return (
    <div>
      {colour && (
        <svg aria-hidden="true" className="absolute h-0 w-0">
          <filter id="draft-colour" colorInterpolationFilters="sRGB"><feColorMatrix type="matrix" values={colour.join(' ')} /></filter>
        </svg>
      )}
      <video ref={video} key="draft" className="w-full rounded-md bg-black" style={colour ? { filter: 'url(#draft-colour)' } : undefined} preload="auto" playsInline
        src={`/api/projects/${project.id}/proxy`} onLoadedMetadata={() => seek(time)} onError={() => setFailed(true)}
        onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)} />
      {failed ? <p className="mt-2 text-sm text-bad">The preview copy of this video can’t be played.</p> : (
        <button type="button" className="btn mt-2 w-full" onClick={() => {
          const v = video.current
          if (!v) return
          if (playing) { v.pause(); return }
          const last = pieces.length - 1
          if (index.current >= last && v.currentTime >= pieces[last].src_out - 0.05) seek(0)
          void v.play().catch(() => setFailed(true))
        }}>{playing ? 'Pause' : 'Play the draft'}</button>
      )}
      <p className="hint">The order, cuts and colour only. Framing, captions, music, zoom and transitions appear after rendering.</p>
    </div>
  )
}
