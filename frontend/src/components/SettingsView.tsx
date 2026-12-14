import { useEffect, useState } from 'react'
import { api } from '../api'
import type { Settings, SystemInfo } from '../types'
import { Button, Field, Icon, Spinner, Toggle } from './ui'

const WHISPER_MODELS = [
  { value: 'tiny', hint: 'Fastest, lowest accuracy. Good for testing.' },
  { value: 'base', hint: 'Quick, decent for clear speech.' },
  { value: 'small', hint: 'Recommended balance of speed and accuracy.' },
  { value: 'medium', hint: 'More accurate, noticeably slower.' },
  { value: 'large-v3', hint: 'Best accuracy. Use a GPU and expect a long wait.' },
]

const BROWSERS = [
  { value: '', label: 'Off (no cookies)' },
  { value: 'chrome', label: 'Chrome' },
  { value: 'edge', label: 'Edge' },
  { value: 'firefox', label: 'Firefox' },
  { value: 'brave', label: 'Brave' },
  { value: 'opera', label: 'Opera' },
  { value: 'vivaldi', label: 'Vivaldi' },
  { value: 'chromium', label: 'Chromium' },
  { value: 'safari', label: 'Safari' },
]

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

export function SettingsView({
  system,
  refreshSystem,
}: {
  system: SystemInfo | null
  refreshSystem: () => void
}) {
  const [settings, setSettings] = useState<Settings | null>(system?.settings ?? null)
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [checking, setChecking] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    api.settings().then(setSettings).catch(() => undefined)
  }, [])

  const models = system?.ollama.models ?? []

  function update<K extends keyof Settings>(key: K, value: Settings[K]) {
    setSettings((current) => (current ? { ...current, [key]: value } : current))
    setSaved(false)
  }

  async function save() {
    if (!settings) return
    setSaving(true)
    setError('')
    try {
      const next = await api.saveSettings(settings)
      setSettings(next)
      setSaved(true)
      refreshSystem()
      window.setTimeout(() => setSaved(false), 2500)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save settings.')
    } finally {
      setSaving(false)
    }
  }

  async function check() {
    setChecking(true)
    refreshSystem()
    window.setTimeout(() => setChecking(false), 900)
  }

  if (!settings) {
    return (
      <div className="flex items-center gap-2 text-sm text-mist-400">
        <Spinner /> Loading settings…
      </div>
    )
  }

  return (
    <div className="animate-rise space-y-6">
      <header>
        <h1 className="text-2xl font-bold tracking-tight text-white">Settings</h1>
        <p className="mt-1.5 text-sm text-mist-400">
          Everything here points at tools on your own machine. The defaults work with Ollama and Whisper out of the box.
        </p>
      </header>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="space-y-6">
          <section className="card p-5 sm:p-6">
            <div className="flex items-center justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <span className="grid size-8 place-items-center rounded-lg bg-ink-800 text-brand-300">
                  <Icon name="sparkles" className="size-4" />
                </span>
                <div>
                  <h2 className="text-sm font-semibold text-white">AI moment detection</h2>
                  <p className="text-[11px] text-mist-500">Ollama picks the clips from the transcript</p>
                </div>
              </div>
              <span
                className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-semibold ${
                  system?.ollama.ok ? 'bg-acid-400/10 text-acid-400' : 'bg-red-500/10 text-red-300'
                }`}
              >
                <span className={`size-1.5 rounded-full ${system?.ollama.ok ? 'bg-acid-400' : 'bg-red-400'}`} />
                {system?.ollama.ok ? 'Connected' : 'Offline'}
              </span>
            </div>

            <div className="mt-5 space-y-5">
              <Field label="Ollama URL">
                <input
                  className="input"
                  value={settings.ollama_url}
                  onChange={(event) => update('ollama_url', event.target.value)}
                  placeholder="http://localhost:11434"
                  spellCheck={false}
                />
              </Field>

              <Field label="Model" hint={models.length ? `${models.length} installed` : 'None found'}>
                <div className="flex gap-2">
                  <select
                    className="input"
                    value={settings.ollama_model}
                    onChange={(event) => update('ollama_model', event.target.value)}
                  >
                    <option value="">First available ({models[0] ?? 'none'})</option>
                    {models.map((model) => (
                      <option key={model} value={model}>
                        {model}
                      </option>
                    ))}
                  </select>
                  <Button onClick={check} title="Re-check Ollama" className="shrink-0 px-3">
                    {checking ? <Spinner /> : <Icon name="refresh" className="size-4" />}
                  </Button>
                </div>
              </Field>

              {system && !system.ollama.ok && (
                <p className="rounded-lg border border-ink-700 bg-ink-900/60 p-3 text-xs leading-relaxed text-mist-400">
                  Start Ollama with <code className="text-mist-200">ollama serve</code> and pull a model, for example{' '}
                  <code className="text-mist-200">ollama pull qwen2.5:7b</code>. 7B–14B models follow the JSON
                  format reliably; tiny models often don't.
                </p>
              )}
            </div>
          </section>

          <section className="card p-5 sm:p-6">
            <div className="flex items-center gap-2.5">
              <span className="grid size-8 place-items-center rounded-lg bg-ink-800 text-brand-300">
                <Icon name="film" className="size-4" />
              </span>
              <div>
                <h2 className="text-sm font-semibold text-white">Scene tagging</h2>
                <p className="text-[11px] text-mist-500">An omni model watches and listens, then reports events as text</p>
              </div>
            </div>

            <div className="mt-5 space-y-5">
              <Toggle
                checked={settings.context_tagger}
                onChange={(value) => update('context_tagger', value)}
                label="Tag laughter, applause and on-screen action"
                description="A local LFM3-Omni model scans the video first so silent action and crowd reactions reach the clipper. Needs the optional backend/requirements-omni.txt; the clipper still chooses every cut."
              />

              <Field label="Tagger model" hint="Any LFM3-Omni checkpoint that runs in Transformers">
                <input
                  className="input"
                  value={settings.context_model}
                  onChange={(event) => update('context_model', event.target.value)}
                  placeholder="LiquidAI/LFM3-Omni-2B"
                  spellCheck={false}
                />
              </Field>

              <Field
                label="Windows per video"
                hint="90 seconds of video per model call. Long videos are sampled evenly across their length."
              >
                <input
                  className="input"
                  type="number"
                  min={1}
                  max={64}
                  value={settings.context_max_windows}
                  onChange={(event) => update('context_max_windows', Number(event.target.value) || 1)}
                />
              </Field>
            </div>
          </section>

          <section className="card p-5 sm:p-6">
            <div className="flex items-center gap-2.5">
              <span className="grid size-8 place-items-center rounded-lg bg-ink-800 text-brand-300">
                <Icon name="scissors" className="size-4" />
              </span>
              <div>
                <h2 className="text-sm font-semibold text-white">Transcription</h2>
                <p className="text-[11px] text-mist-500">faster-whisper runs locally, word by word</p>
              </div>
            </div>

            <div className="mt-5 space-y-5">
              <Field label="Whisper model" hint={WHISPER_MODELS.find((m) => m.value === settings.whisper_model)?.hint}>
                <select
                  className="input"
                  value={settings.whisper_model}
                  onChange={(event) => update('whisper_model', event.target.value)}
                >
                  {WHISPER_MODELS.map((model) => (
                    <option key={model.value} value={model.value}>
                      {model.value}
                    </option>
                  ))}
                </select>
              </Field>

              <Field
                label="Device"
                hint={system?.encoder === 'nvenc' ? 'A NVIDIA GPU was found' : 'No GPU detected'}
              >
                <select
                  className="input"
                  value={settings.whisper_device}
                  onChange={(event) => update('whisper_device', event.target.value)}
                >
                  <option value="auto">Auto (try GPU, fall back to CPU)</option>
                  <option value="cpu">CPU</option>
                  <option value="cuda">NVIDIA GPU (CUDA)</option>
                </select>
              </Field>

              <Field label="Default spoken language">
                <select
                  className="input"
                  value={settings.language}
                  onChange={(event) => update('language', event.target.value)}
                >
                  {LANGUAGES.map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
          </section>

          <section className="card p-5 sm:p-6">
            <div className="flex items-center gap-2.5">
              <span className="grid size-8 place-items-center rounded-lg bg-ink-800 text-brand-300">
                <Icon name="link" className="size-4" />
              </span>
              <div>
                <h2 className="text-sm font-semibold text-white">YouTube access</h2>
                <p className="text-[11px] text-mist-500">
                  Sign-in cookies for downloads that hit YouTube's bot check
                </p>
              </div>
            </div>

            <div className="mt-5 space-y-5">
              <Field
                label="Cookies from browser"
                hint="Reads the cookies of the browser you're signed in to YouTube with. Close that browser first if the download can't read its cookie store."
              >
                <select
                  className="input"
                  value={settings.cookies_from_browser}
                  onChange={(event) => update('cookies_from_browser', event.target.value)}
                >
                  {BROWSERS.map((browser) => (
                    <option key={browser.value} value={browser.value}>
                      {browser.label}
                    </option>
                  ))}
                </select>
              </Field>

              <Field
                label="Cookie file"
                hint="Optional. Full path to an exported cookies.txt (Netscape format). Used when no browser is selected; works on a headless or remote machine."
              >
                <input
                  className="input"
                  value={settings.cookies_file}
                  onChange={(event) => update('cookies_file', event.target.value)}
                  placeholder="C:\\Users\\you\\cookies.txt"
                  spellCheck={false}
                />
              </Field>

              <p className="rounded-lg border border-ink-700 bg-ink-900/60 p-3 text-xs leading-relaxed text-mist-400">
                Seeing <span className="text-mist-200">“Sign in to confirm you're not a bot”</span>? Pick your
                browser, or export YouTube cookies with a cookies.txt extension. Keep the yt-dlp package up to
                date too: <code className="text-mist-200">uv pip install -U yt-dlp</code>.
              </p>
            </div>
          </section>

          {error && (
            <div className="rounded-xl border border-red-500/25 bg-red-500/[0.06] p-4 text-sm text-red-200">{error}</div>
          )}

          <div className="flex items-center gap-3">
            <Button variant="primary" onClick={save} disabled={saving}>
              {saving ? <Spinner /> : <Icon name="check" className="size-4" />} Save settings
            </Button>
            {saved && <span className="text-xs font-medium text-acid-400">Saved</span>}
          </div>
        </div>

        <aside className="space-y-4">
          <div className="card p-5">
            <h2 className="text-sm font-semibold text-white">This machine</h2>
            <dl className="mt-4 space-y-3 text-xs">
              <Row label="Video encoder" value={system?.encoder === 'nvenc' ? 'NVIDIA NVENC' : 'x264 (CPU)'} />
              <Row label="Worker" value={system?.worker ? 'running' : 'stopped'} />
              <Row label="Queue" value={`${system?.queue ?? 0} waiting`} />
            </dl>
          </div>

          <div className="rounded-2xl border border-ink-800 bg-ink-850/60 p-5 text-xs leading-relaxed text-mist-500">
            <div className="mb-2 flex items-center gap-2 font-semibold text-mist-300">
              <Icon name="cpu" className="size-3.5" /> Tips
            </div>
            <ul className="space-y-2">
              <li>• NVENC makes rendering several times faster on NVIDIA cards.</li>
              <li>• Whisper “small” is the sweet spot for most podcast audio.</li>
              <li>• YouTube bot check? Choose your browser under Settings → YouTube access.</li>
              <li>• Long videos are analyzed in chunks so the model never runs out of context.</li>
            </ul>
          </div>
        </aside>
      </div>
    </div>
  )
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <dt className="text-mist-500">{label}</dt>
      <dd className="font-semibold text-mist-200">{value}</dd>
    </div>
  )
}
