import { useRef, useState } from 'react'
import { createJob } from '../api'
import { CATEGORY_LABELS, type ClipCategory, type SystemInfo } from '../types'
import { Button, Field, Icon, ProgressBar, Segmented, Spinner, Toggle } from './ui'
import { navigate } from '../App'

const LENGTH_PRESETS = {
  short: { min: 15, max: 30, label: 'Short' },
  medium: { min: 25, max: 45, label: 'Standard' },
  long: { min: 40, max: 60, label: 'Long' },
} as const

const LANGUAGES = [
  ['auto', 'Detect automatically'],
  ['en', 'English'],
  ['es', 'Spanish'],
  ['pt', 'Portuguese'],
  ['fr', 'French'],
  ['de', 'German'],
  ['hi', 'Hindi'],
  ['ar', 'Arabic'],
  ['id', 'Indonesian'],
  ['ja', 'Japanese'],
  ['ko', 'Korean'],
  ['zh', 'Chinese'],
]

export function CreateView({ system }: { system: SystemInfo | null }) {
  const [mode, setMode] = useState<'upload' | 'url'>('upload')
  const [file, setFile] = useState<File | null>(null)
  const [url, setUrl] = useState('')
  const [count, setCount] = useState(5)
  const [category, setCategory] = useState<ClipCategory>('general')
  const [length, setLength] = useState<keyof typeof LENGTH_PRESETS>('medium')
  const [framing, setFraming] = useState<'blur' | 'crop' | 'gaming'>('blur')
  const [captions, setCaptions] = useState(true)
  const [language, setLanguage] = useState('auto')
  const [passes, setPasses] = useState(3)
  const [dragging, setDragging] = useState(false)
  const [busy, setBusy] = useState(false)
  const [uploadPct, setUploadPct] = useState(0)
  const [error, setError] = useState('')
  const fileInput = useRef<HTMLInputElement>(null)

  const ready = mode === 'url' ? url.trim().length > 8 : Boolean(file)

  async function submit() {
    if (!ready || busy) return
    setBusy(true)
    setError('')
    setUploadPct(0)
    const form = new FormData()
    form.append('clip_count', String(count))
    form.append('min_length', String(LENGTH_PRESETS[length].min))
    form.append('max_length', String(LENGTH_PRESETS[length].max))
    form.append('framing', framing)
    form.append('captions', String(captions))
    form.append('language', language)
    form.append('ai_passes', String(passes))
    form.append('category', category)
    if (mode === 'url') form.append('url', url.trim())
    if (mode === 'upload' && file) form.append('file', file)
    try {
      const job = await createJob(form, setUploadPct)
      navigate(`jobs/${job.id}`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Something went wrong.')
      setBusy(false)
    }
  }

  function pickFile(selected: File | null | undefined) {
    if (!selected) return
    setFile(selected)
    setError('')
  }

  const ollamaDown = system !== null && !system.ollama.ok

  return (
    <div className="animate-rise space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white sm:text-[28px]">
            Turn long videos into ready-to-post shorts
          </h1>
          <p className="mt-1.5 text-sm text-mist-400">
            Paste a link or drop a file. The AI finds the best moments, reframes them to 9:16 and burns in captions.
          </p>
        </div>
        <span className="chip">
          <Icon name="zap" className="size-3.5 text-brand-400" />
          100% on-device
        </span>
      </header>

      {ollamaDown && (
        <div className="flex flex-wrap items-center gap-3 rounded-xl border border-amber-500/25 bg-amber-500/[0.07] px-4 py-3 text-sm text-amber-200/90">
          <Icon name="alert" className="size-4 shrink-0 text-amber-400" />
          <span className="flex-1">
            Ollama isn’t reachable at <b>{system?.settings.ollama_url}</b>. Start it, then pick a model in Settings.
          </span>
          <button onClick={() => navigate('settings')} className="cursor-pointer font-semibold text-amber-200 underline">
            Open settings
          </button>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="card p-5 sm:p-6">
          <div className="mb-5 grid grid-cols-2 gap-1.5 rounded-xl border border-ink-700 bg-ink-900 p-1.5">
            {([
              ['upload', 'Upload a file', 'upload'],
              ['url', 'Paste a link', 'link'],
            ] as const).map(([key, label, icon]) => (
              <button
                key={key}
                onClick={() => setMode(key)}
                className={`flex cursor-pointer items-center justify-center gap-2 rounded-lg px-3 py-2.5 text-sm font-semibold transition ${
                  mode === key ? 'bg-ink-700 text-white' : 'text-mist-400 hover:text-mist-200'
                }`}
              >
                <Icon name={icon} className="size-4" />
                {label}
              </button>
            ))}
          </div>

          {mode === 'upload' ? (
            <div
              onDragOver={(event) => {
                event.preventDefault()
                setDragging(true)
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(event) => {
                event.preventDefault()
                setDragging(false)
                pickFile(event.dataTransfer.files?.[0])
              }}
              onClick={() => fileInput.current?.click()}
              className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed px-6 py-10 text-center transition ${
                dragging
                  ? 'border-brand-500 bg-brand-500/[0.06]'
                  : file
                    ? 'border-ink-600 bg-ink-900/60'
                    : 'border-ink-600 bg-ink-900/40 hover:border-ink-600 hover:bg-ink-900'
              }`}
            >
              <input
                ref={fileInput}
                type="file"
                accept="video/*,.mkv,.webm,.mov,.m4v"
                className="hidden"
                onChange={(event) => pickFile(event.target.files?.[0])}
              />
              {file ? (
                <>
                  <span className="grid size-11 place-items-center rounded-xl bg-ink-800 text-brand-400">
                    <Icon name="film" className="size-5" />
                  </span>
                  <p className="mt-3 max-w-full truncate text-sm font-semibold text-white">{file.name}</p>
                  <p className="mt-1 text-xs text-mist-500">
                    {(file.size / (1024 * 1024)).toFixed(1)} MB · click to choose another
                  </p>
                </>
              ) : (
                <>
                  <span className="grid size-11 place-items-center rounded-xl bg-ink-800 text-mist-300">
                    <Icon name="upload" className="size-5" />
                  </span>
                  <p className="mt-3 text-sm font-semibold text-mist-200">Drop a video here</p>
                  <p className="mt-1 text-xs text-mist-500">MP4, MOV, MKV or WebM — or click to browse</p>
                </>
              )}
            </div>
          ) : (
            <div className="space-y-2">
              <div className="relative">
                <span className="pointer-events-none absolute top-1/2 left-3.5 -translate-y-1/2 text-mist-500">
                  <Icon name="link" className="size-4" />
                </span>
                <input
                  value={url}
                  onChange={(event) => setUrl(event.target.value)}
                  placeholder="https://www.youtube.com/watch?v=…"
                  className="input py-3.5 pl-10"
                  spellCheck={false}
                />
              </div>
              <p className="hint">
                Works with YouTube plus any site yt-dlp supports (podcasts, interviews, streams). Playlists are
                skipped — only the first video is used.
              </p>
            </div>
          )}

          <div className="divider my-5" />

          <div className="space-y-5">
            <Field
              label="What kind of video is this"
              hint="The AI only makes the clips that suit this genre"
            >
              <select
                value={category}
                onChange={(event) => setCategory(event.target.value as ClipCategory)}
                className="input py-2.5"
              >
                {(Object.keys(CATEGORY_LABELS) as ClipCategory[]).map((key) => (
                  <option key={key} value={key}>
                    {CATEGORY_LABELS[key]}
                  </option>
                ))}
              </select>
              <p className="hint mt-1.5">
                Vlogs get personal, candid beats. Stand-up gets one setup-and-punchline bit. Podcasts get hot
                takes. Rated clips from past runs in the same genre are used as a taste reference.
              </p>
            </Field>

            <Field label="How many clips" hint={`${count} clips`}>
              <Segmented
                value={count}
                onChange={setCount}
                options={[3, 5, 8, 10].map((n) => ({ value: n, label: String(n) }))}
              />
            </Field>

            <Field
              label="Clip length"
              hint={`${LENGTH_PRESETS[length].min}–${LENGTH_PRESETS[length].max}s each`}
            >
              <Segmented
                value={length}
                onChange={setLength}
                options={[
                  { value: 'short', label: 'Short', sub: '15–30s' },
                  { value: 'medium', label: 'Standard', sub: '25–45s' },
                  { value: 'long', label: 'Long', sub: '40–60s' },
                ]}
              />
            </Field>

            <Field
              label="AI review passes"
              hint={passes > 1 ? `The AI re-reads and sharpens every cut ${passes} times` : 'One pass, fastest'}
            >
              <Segmented
                value={passes}
                onChange={setPasses}
                options={[1, 2, 3].map((n) => ({ value: n, label: String(n) }))}
              />
            </Field>

            <Field label="Framing">
              <div className="grid grid-cols-3 gap-2">
                <FramingOption
                  active={framing === 'blur'}
                  onClick={() => setFraming('blur')}
                  preview="blur"
                  title="Blurred backdrop"
                  description="Full frame, never loses content"
                />
                <FramingOption
                  active={framing === 'crop'}
                  onClick={() => setFraming('crop')}
                  preview="crop"
                  title="Fill the frame"
                  description="Zoomed in, classic TikTok crop"
                />
                <FramingOption
                  active={framing === 'gaming'}
                  onClick={() => setFraming('gaming')}
                  preview="gaming"
                  title="Gaming split"
                  description="Webcam on top, gameplay below"
                />
              </div>
            </Field>

            <Field label="Captions & style">
              <div className="space-y-3 rounded-xl border border-ink-700 bg-ink-900/50 p-3.5">
                <Toggle
                  checked={captions}
                  onChange={setCaptions}
                  label="Burn in word-by-word captions"
                  description="Highlighted as they're spoken, at the bottom"
                />
                <div className="divider" />
                <label className="flex items-center justify-between gap-3">
                  <span className="text-sm font-medium text-mist-200">Spoken language</span>
                  <select
                    value={language}
                    onChange={(event) => setLanguage(event.target.value)}
                    className="input w-auto min-w-[170px] py-1.5 text-xs"
                  >
                    {LANGUAGES.map(([value, label]) => (
                      <option key={value} value={value}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            </Field>
          </div>

          {error && (
            <div className="mt-5 flex items-start gap-2.5 rounded-xl border border-red-500/25 bg-red-500/[0.07] px-3.5 py-3 text-sm text-red-200">
              <Icon name="alert" className="mt-0.5 size-4 shrink-0 text-red-400" />
              <span className="min-w-0 break-words">{error}</span>
            </div>
          )}

          <div className="mt-6 space-y-3">
            {busy && uploadPct > 0 && uploadPct < 100 && (
              <div className="space-y-1.5">
                <div className="flex justify-between text-xs text-mist-400">
                  <span>Uploading video…</span>
                  <span>{uploadPct}%</span>
                </div>
                <ProgressBar value={uploadPct} />
              </div>
            )}
            <Button variant="primary" onClick={submit} disabled={!ready || busy} className="w-full py-3.5">
              {busy ? <Spinner /> : <Icon name="sparkles" className="size-4" />}
              {busy ? 'Starting…' : 'Generate clips'}
            </Button>
            <p className="text-center text-[11px] text-mist-500">
              Transcription and clip rendering can take a few minutes on long videos.
            </p>
          </div>
        </div>

        <aside className="space-y-4">
          <div className="card p-5">
            <h2 className="text-sm font-semibold text-white">What happens next</h2>
            <ol className="mt-4 space-y-4">
              {[
                ['Transcribe', 'Whisper listens and timestamps every word.'],
                ['Find moments', 'Ollama scores the transcript and picks the strongest hooks.'],
                ['Review & tighten', 'The AI re-reads each cut and sharpens its start, end, hook and caption.'],
                ['Reframe & caption', 'FFmpeg cuts, reframes to 9:16 and burns captions.'],
              ].map(([title, body], index) => (
                <li key={title} className="flex gap-3">
                  <span className="grid size-6 shrink-0 place-items-center rounded-full border border-ink-600 bg-ink-800 text-[11px] font-bold text-brand-300">
                    {index + 1}
                  </span>
                  <span>
                    <span className="block text-[13px] font-semibold text-mist-200">{title}</span>
                    <span className="mt-0.5 block text-xs leading-relaxed text-mist-500">{body}</span>
                  </span>
                </li>
              ))}
            </ol>
          </div>

          <div className="rounded-2xl border border-ink-800 bg-gradient-to-br from-ink-850 to-ink-900 p-5">
            <div className="flex items-center gap-2 text-xs font-semibold text-mist-300">
              <Icon name="sparkles" className="size-3.5 text-brand-400" />
              Local setup
            </div>
            <p className="mt-2 text-xs leading-relaxed text-mist-500">
              Model: <b className="text-mist-300">{system?.settings.ollama_model || system?.ollama.models[0] || 'not set'}</b>
              <br />
              Whisper: <b className="text-mist-300">{system?.settings.whisper_model ?? 'small'}</b>
              <br />
              Encoder: <b className="text-mist-300">{system?.encoder === 'nvenc' ? 'NVIDIA NVENC' : 'x264 (CPU)'}</b>
            </p>
            <button
              onClick={() => navigate('settings')}
              className="mt-3 inline-flex cursor-pointer items-center gap-1 text-xs font-semibold text-brand-400 hover:text-brand-300"
            >
              Change <Icon name="arrow" className="size-3.5" />
            </button>
          </div>
        </aside>
      </div>
    </div>
  )
}

function FramingOption({
  active,
  onClick,
  preview,
  title,
  description,
}: {
  active: boolean
  onClick: () => void
  preview: 'blur' | 'crop' | 'gaming'
  title: string
  description: string
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex cursor-pointer items-center gap-3 rounded-xl border p-2.5 text-left transition ${
        active ? 'border-brand-500/60 bg-brand-500/[0.06]' : 'border-ink-700 bg-ink-900/50 hover:border-ink-600'
      }`}
    >
      <span className="relative grid h-14 w-8 shrink-0 place-items-center overflow-hidden rounded-md bg-ink-950">
        <span className="absolute inset-0 bg-gradient-to-br from-ink-600/70 to-ink-800 blur-[3px]" />
        {preview === 'blur' ? (
          <span className="relative h-[46%] w-full bg-gradient-to-br from-mist-400/70 to-mist-500/40" />
        ) : preview === 'gaming' ? (
          <>
            <span className="relative h-[40%] w-full bg-gradient-to-br from-amber-300/70 to-amber-500/40" />
            <span className="relative h-[60%] w-full bg-gradient-to-br from-mist-400/70 to-mist-500/40" />
          </>
        ) : (
          <span className="relative h-full w-full bg-gradient-to-br from-mist-400/70 to-mist-500/40" />
        )}
      </span>
      <span className="min-w-0">
        <span className={`block text-[13px] font-semibold ${active ? 'text-white' : 'text-mist-200'}`}>{title}</span>
        <span className="mt-0.5 block text-[11px] leading-snug text-mist-500">{description}</span>
      </span>
    </button>
  )
}
