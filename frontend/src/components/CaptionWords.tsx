import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, type Clip, type Project } from '../api'
import { Badge, ErrorNote, Section } from '../ui'

/** 11.3: key words to emphasise (only words said in the clip) and a translation sent with consent. */
export function CaptionWords({ project, clip, busy }: { project: Project; clip: Clip; busy: boolean }) {
  const qc = useQueryClient()
  const caps = clip.captions
  const chosen = caps?.chosen_key_words ?? []
  const suggested = (clip.suggestions?.key_words ?? []).filter((w) => !chosen.includes(w))
  const [typed, setTyped] = useState('')
  const [language, setLanguage] = useState('')
  const [consent, setConsent] = useState(false)
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['project', project.id] })
    void qc.invalidateQueries({ queryKey: ['clips', project.id] })
  }
  const save = useMutation({ mutationFn: (words: string[]) => api.setKeyWords(project.id, clip.id, words), onSuccess: refresh })
  const translate = useMutation({ mutationFn: () => api.translate(project.id, language.trim(), [clip.id]), onSuccess: refresh })
  const drop = useMutation({ mutationFn: () => api.deleteTranslation(project.id, clip.id), onSuccess: refresh })
  if (!caps || caps.lines.length === 0) return null
  const tr = caps.translation

  return (
    <Section title="Key words and translation">
      <p className="text-sm text-soft">
        Key words are drawn in the emphasis colour. Only words said in this clip are kept; the words themselves never change.
      </p>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {chosen.map((w) => (
          <button key={w} type="button" disabled={busy || save.isPending} onClick={() => save.mutate(chosen.filter((x) => x !== w))}
            className="rounded-full border border-accent bg-accent/15 px-2.5 py-0.5 text-sm text-accent" title="Remove">
            {w} ×
          </button>
        ))}
        {suggested.map((w) => (
          <button key={w} type="button" disabled={busy || save.isPending} onClick={() => save.mutate([...chosen, w])}
            className="rounded-full border border-line px-2.5 py-0.5 text-sm text-soft hover:text-ink" title="Suggested by Suggest hooks: add">
            + {w}
          </button>
        ))}
      </div>
      <form className="mt-2 flex gap-2" onSubmit={(e) => {
        e.preventDefault()
        if (typed.trim()) save.mutate([...chosen, ...typed.split(/[\s,]+/).filter(Boolean)])
        setTyped('')
      }}>
        <input className="input" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Add a word said in the clip" />
        <button type="submit" className="btn" disabled={busy || save.isPending}>Add</button>
      </form>
      {save.data && save.data.not_said.length > 0 && (
        <p className="hint mt-1">Not said in this clip, so not used: {save.data.not_said.join(', ')}</p>
      )}
      {save.isError && <div className="mt-2"><ErrorNote>{save.error.message}</ErrorNote></div>}

      <div className="mt-5 border-t border-line pt-4">
        <p className="text-sm font-medium">Translated captions</p>
        {tr ? (
          <div className="mt-1 text-sm">
            <Badge tone="info">{tr.language}</Badge> <span className="text-soft">by {tr.by}, {tr.lines.length} lines.</span>
            {caps.translated ? <span className="ml-1 text-good">Burned in.</span>
              : <span className="ml-1 text-faint">Shown only if "Use translated captions" is on in the caption style.</span>}
            <ul className="mt-2 max-h-32 space-y-0.5 overflow-auto text-xs text-soft">
              {tr.lines.map((ln, i) => <li key={i}>{ln.text}</li>)}
            </ul>
            <button type="button" className="btn mt-2" disabled={drop.isPending} onClick={() => drop.mutate()}>Remove translation</button>
          </div>
        ) : (
          <p className="hint mt-1">None yet. The original captions are always kept.</p>
        )}
        <div className="mt-3 flex gap-2">
          <input className="input" value={language} onChange={(e) => setLanguage(e.target.value)} placeholder="Language, e.g. Spanish" />
          <button type="button" className="btn" disabled={!consent || language.trim().length < 2 || busy || translate.isPending}
            onClick={() => translate.mutate()}>
            {translate.isPending ? 'Sending…' : 'Translate'}
          </button>
        </div>
        <label className="mt-2 flex items-start gap-2 text-xs text-soft">
          <input type="checkbox" className="mt-0.5" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
          Send this clip's caption lines ({caps.lines.length}) to the AI provider for translation. Nothing else is sent.
        </label>
        {translate.isError && <div className="mt-2"><ErrorNote>{translate.error.message}</ErrorNote></div>}
      </div>
    </Section>
  )
}
