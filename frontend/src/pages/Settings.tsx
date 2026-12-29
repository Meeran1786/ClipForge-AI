import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { type ReactNode, useEffect, useState } from 'react'
import { api, type ProjectOptions } from '../api'
import { OptionsForm, optionsError } from '../components/OptionsForm'
import { StorageSettings } from '../components/Storage'
import { YouTubeChannel } from '../components/YouTubeChannel'
import { SCORE_LABEL, SCORE_SOURCE_LABEL } from '../format'
import { Badge, Empty, ErrorNote, JobPanel, PageHeader, Section, Spinner } from '../ui'

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex justify-between gap-4 py-2 text-sm">
      <dt className="shrink-0 text-soft">{label}</dt>
      <dd className="min-w-0 break-words text-right">{children}</dd>
    </div>
  )
}

function Defaults({ categories }: { categories: string[] }) {
  const qc = useQueryClient()
  const defaults = useQuery({ queryKey: ['defaults'], queryFn: api.defaults })
  const [draft, setDraft] = useState<ProjectOptions | null>(null)

  useEffect(() => {
    if (defaults.data && draft === null) setDraft(defaults.data)
  }, [defaults.data, draft])

  const save = useMutation({
    mutationFn: api.saveDefaults,
    onSuccess: (saved) => {
      qc.setQueryData(['defaults'], saved)
      setDraft(saved)
    },
  })

  if (defaults.isError) return <ErrorNote>{defaults.error.message}</ErrorNote>
  if (!draft || !defaults.data) return <Spinner />
  const problem = optionsError(draft)
  const changed = JSON.stringify(draft) !== JSON.stringify(defaults.data)

  return (
    <>
      <OptionsForm value={draft} categories={categories} onChange={(next) => { save.reset(); setDraft(next) }} />
      <div className="mt-6 flex items-center gap-4">
        <button
          className="btn btn-primary"
          disabled={!changed || problem !== null || save.isPending}
          onClick={() => save.mutate(draft)}
        >
          {save.isPending ? 'Saving…' : 'Save defaults'}
        </button>
        {problem ? (
          <span className="text-sm text-soft">{problem}</span>
        ) : save.isError ? (
          <span className="text-sm text-bad">{save.error.message}</span>
        ) : save.isSuccess && !changed ? (
          <span className="text-sm text-good">Saved</span>
        ) : null}
      </div>
    </>
  )
}

const WEIGHT_LABEL = SCORE_LABEL
const toPercent = (w: Record<string, number>) =>
  Object.fromEntries(Object.entries(w).map(([k, v]) => [k, Math.round(v * 10000) / 100]))

type Model = 'v1' | 'v2' | 'v3'
const MODEL_NAME: Record<Model, string> = { v1: 'model 1', v2: 'model 2', v3: 'model 3' }

const MODEL_TEXT: Record<Model, string> = {
  v1: 'Model 1 (original): eight AI marks and two measured.',
  v2: 'Model 2: adds payoff and dialogue (AI) and activity (measured, a supporting part). A moment without speech leaves dialogue out; unreliable motion leaves activity out. Neither is counted as zero.',
  v3: 'Model 3: model 2 plus pace (measured, a supporting part): how often the picture changes (cuts, fades, sudden camera moves) compared with the rest of the video. A video analysed before fades and camera moves were measured leaves pace out.',
}

/** Which score model ranks the moments. Switching re-scores every stored moment without the AI, and switching
 * back gives the earlier scores exactly. Nothing switches by itself. */
function ScoreModel() {
  const qc = useQueryClient()
  const current = useQuery({ queryKey: ['weights'], queryFn: api.weights })
  const [confirm, setConfirm] = useState<Model | null>(null)
  const change = useMutation({
    mutationFn: (m: Model) => api.setScoreModel(m),
    onSuccess: (saved) => {
      qc.setQueryData(['weights'], saved)
      setConfirm(null)
      void qc.invalidateQueries({ queryKey: ['project'] })
      void qc.invalidateQueries({ queryKey: ['moments'] })
    },
  })
  if (current.isError) return <ErrorNote>{current.error.message}</ErrorNote>
  if (!current.data) return <Spinner />
  const active = current.data.model
  return (
    <div className="mb-6 rounded-lg border border-line p-4">
      <p className="label">Score model in use</p>
      <div className="space-y-2">
        {(['v1', 'v2', 'v3'] as const).map((m) => (
          <label key={m} className="flex items-start gap-2 text-sm">
            <input
              type="radio"
              name="score-model"
              className="mt-1"
              checked={(confirm ?? active) === m}
              onChange={() => setConfirm(m === active ? null : m)}
            />
            <span>
              {MODEL_TEXT[m]} {m === active && <Badge tone="info">In use</Badge>}
            </span>
          </label>
        ))}
      </div>
      {confirm && (
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <button className="btn btn-primary" disabled={change.isPending} onClick={() => change.mutate(confirm)}>
            {change.isPending ? 'Re-scoring…' : `Use ${MODEL_NAME[confirm]} and re-score`}
          </button>
          <button className="btn" onClick={() => setConfirm(null)}>Cancel</button>
          <span className="text-xs text-soft">
            Every moment is re-scored from its stored parts; the AI is not asked. You can switch back at any time.
          </span>
        </div>
      )}
      {change.isError && <p className="mt-2 text-sm text-bad">{change.error.message}</p>}
    </div>
  )
}

function ScoreWeights({ model }: { model: Model }) {
  const qc = useQueryClient()
  const current = useQuery({ queryKey: ['weights'], queryFn: api.weights })
  const [draft, setDraft] = useState<Record<string, number> | null>(null)
  const set = current.data ? (model === 'v1' ? current.data : current.data[model]) : null

  useEffect(() => {
    if (set && draft === null) setDraft(toPercent(set.weights))
  }, [set, draft])

  const save = useMutation({
    mutationFn: (w: Record<string, number>) => api.saveWeights(w, model),
    onSuccess: (saved) => {
      qc.setQueryData(['weights'], saved)
      setDraft(toPercent(model === 'v1' ? saved.weights : saved[model].weights))
      void qc.invalidateQueries({ queryKey: ['project'] })
      void qc.invalidateQueries({ queryKey: ['moments'] })
    },
  })

  if (current.isError) return <ErrorNote>{current.error.message}</ErrorNote>
  if (!draft || !current.data || !set) return <Spinner />
  const total = Math.round(Object.values(draft).reduce((a, b) => a + (Number.isFinite(b) ? b : 0), 0) * 100) / 100
  const valid = Object.values(draft).every((v) => Number.isFinite(v) && v >= 0) && total > 0
  const inUse = current.data.model === model

  return (
    <>
      {model === 'v1' ? (
        <p className="mb-4 text-sm text-soft">
          Each moment gets eight marks out of ten from the AI and two measured from its sound and picture; “setup and
          payoff” also takes in a check of the transcript. The score is their weighted average, worked out here, so
          changing a weight re-scores every moment at once without asking the AI again. {current.data.note}
        </p>
      ) : model === 'v3' ? (
        <p className="mb-4 text-sm text-soft">
          Model 3's weights were made once from your model 2 weights ({current.data.v3.rule ?? 'each × 0.97, plus pace'}
          {current.data.v3.made_at ? `, on ${current.data.v3.made_at.slice(0, 10)}` : ''}). Your model 1 and model 2
          weights are kept exactly as they are. Switching to model 3 measures pace for stored moments from the video
          signals already saved; nothing is read from the video again and the AI is not asked. {current.data.note}
        </p>
      ) : (
        <p className="mb-4 text-sm text-soft">
          Model 2's weights were made once from your model 1 weights ({current.data.v2.rule ?? 'each × 0.85, plus the new parts'}
          {current.data.v2.made_at ? `, on ${current.data.v2.made_at.slice(0, 10)}` : ''}). Your model 1 weights are kept
          exactly as they are. {current.data.note}
        </p>
      )}
      {!inUse && (
        <p className="mb-3 text-xs text-faint">This model is not in use: saving keeps the weights but does not re-score.</p>
      )}
      <div className="space-y-2.5">
        {Object.keys(draft).map((key) => (
          <div key={key} className="flex items-center gap-3">
            <label htmlFor={`w-${model}-${key}`} className="w-36 shrink-0 text-sm">
              {WEIGHT_LABEL[key] ?? key}
              <span className="block text-[10px] text-faint">
                {SCORE_SOURCE_LABEL[current.data.source?.[key] ?? 'ai']}
                {key === 'activity' || key === 'pace' ? ', supporting' : ''}
              </span>
            </label>
            <input
              id={`w-${model}-${key}`}
              type="number"
              min={0}
              max={100}
              step={0.01}
              className="input h-9 w-24 tabular-nums"
              value={Number.isNaN(draft[key]) ? '' : draft[key]}
              onChange={(e) => {
                save.reset()
                setDraft({ ...draft, [key]: e.target.valueAsNumber })
              }}
            />
            <span className="min-w-0 text-xs text-faint">{current.data.meaning[key]}</span>
          </div>
        ))}
      </div>
      <div className="mt-5 flex flex-wrap items-center gap-3">
        <button className="btn btn-primary" disabled={!valid || save.isPending} onClick={() => save.mutate(draft)}>
          {save.isPending ? 'Saving…' : 'Save weights'}
        </button>
        <button
          className="btn"
          disabled={save.isPending}
          onClick={() => {
            save.reset()
            setDraft(toPercent(set.defaults))
          }}
        >
          Reset to defaults
        </button>
        <span className="text-sm text-soft">
          {!valid
            ? 'Weights must be zero or more, and not all zero.'
            : save.isError
              ? save.error.message
              : save.isSuccess
                ? 'Saved'
                : Math.abs(total - 100) < 0.05
                  ? 'Total 100'
                  : `Total ${total}: scaled to 100 when saved`}
        </span>
      </div>
    </>
  )
}

function ScoreSettings() {
  const [tab, setTab] = useState<Model>('v1')
  return (
    <>
      <ScoreModel />
      <div className="mb-4 flex flex-wrap gap-2">
        {(['v1', 'v2', 'v3'] as const).map((m) => (
          <button key={m} className={`btn ${tab === m ? 'btn-primary' : ''}`} onClick={() => setTab(m)}>
            {`Model ${m.slice(1)} weights`}
          </button>
        ))}
      </div>
      <ScoreWeights key={tab} model={tab} />
    </>
  )
}

function SelfTest() {
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: () => api.jobs() })
  const start = useMutation({ mutationFn: () => api.selfTest(6) })
  const latest = jobs.data?.find((j) => j.kind === 'selftest')
  const busy = latest?.status === 'running' || latest?.status === 'queued' || latest?.status === 'paused'

  return (
    <Section
      title="Pipeline self-test"
      aside={
        <button className="btn h-8 px-3" onClick={() => start.mutate()} disabled={busy || start.isPending}>
          {latest ? 'Run again' : 'Run self-test'}
        </button>
      }
    >
      <p className="mb-5 text-sm text-soft">
        Checks that FFmpeg works, renders a one-second captioned vertical test Short, and checks storage. The last two
        stages only wait a few seconds each, so you can watch progress, cancel, or close the app mid-run and see it
        continue when you start it again.
      </p>
      {start.isError && (
        <div className="mb-4">
          <ErrorNote>{start.error.message}</ErrorNote>
        </div>
      )}
      {latest ? <JobPanel job={latest} /> : <Empty title="The self-test has not been run" />}
    </Section>
  )
}

export default function Settings() {
  const system = useQuery({ queryKey: ['system'], queryFn: api.system, staleTime: 60_000 })

  if (system.isPending) return <Spinner />
  if (system.isError) return <ErrorNote>{system.error.message}</ErrorNote>
  const s = system.data
  const lowDisk = s.disk_free_gb < 10

  return (
    <>
      <PageHeader title="Settings" subtitle="This computer, your default clip settings, and a pipeline check." />
      <div className="grid gap-6 lg:grid-cols-2">
        <div className="space-y-6">
          <Section title="This computer">
            <dl className="divide-y divide-line">
              <Row label="ClipForge AI">Version {s.version}</Row>
              <Row label="FFmpeg">
                {s.ffmpeg && s.ffprobe ? <><Badge tone="good">Installed</Badge> <span className="break-all text-xs text-faint">{s.ffmpeg}</span></> : <Badge tone="bad">Missing</Badge>}
              </Row>
              <Row label="Python">{s.python}</Row>
              <Row label="Data folder">{s.data_dir}</Row>
              <Row label="Free space">
                <span className={lowDisk ? 'text-accent' : ''}>
                  {s.disk_free_gb} GB of {s.disk_total_gb} GB
                </span>
              </Row>
              <Row label="AI for picking moments">
                {s.gemini_route === 'api' ? 'Gemini API key' : 'Antigravity sign-in'}
                {s.ai_models && <span className="text-faint"> · {s.ai_models}</span>}
              </Row>
              <Row label="Speech-to-text">
                On this computer <span className="text-faint">· {s.speech_model} model</span>
              </Row>
              <Row label="Caption fonts">
                {s.fonts_installed === s.fonts_total ? (
                  <Badge tone="good">{s.fonts_installed} installed</Badge>
                ) : (
                  <Badge tone="bad">
                    {s.fonts_installed} of {s.fonts_total} installed
                  </Badge>
                )}
              </Row>
            </dl>
            {lowDisk && (
              <p className="mt-3 text-xs text-accent">
                Free space is low. A three-hour video plus its working files can need 10 GB or more.
              </p>
            )}
          </Section>

          <StorageSettings />

          <YouTubeChannel />

          <Section title="Moved">
            <p className="text-sm text-soft">
              Brand kits and the music library have their own pages now: <Link className="text-ink underline" to="/brand">Brand kit</Link>
              {' '}and <Link className="text-ink underline" to="/music">Music library</Link>.
            </p>
          </Section>

          <Section title="Not built yet">
            <ul className="space-y-2 text-sm text-soft">
              <li>Choosing the AI provider and models here (set in the .env file for now)</li>
              <li>The export folder is set with CLIPFORGE_EXPORT_DIR in the .env file</li>
            </ul>
          </Section>
        </div>

        <div className="space-y-6">
          <Section title="Default clip settings">
            <p className="mb-5 text-sm text-soft">New projects start with these. Each project can change them.</p>
            <Defaults categories={s.categories} />
          </Section>
          <Section title="Moment score weights">
            <ScoreSettings />
          </Section>
          <SelfTest />
        </div>
      </div>
    </>
  )
}
