import { useEffect, useMemo, useRef, useState } from 'react'
import { api, formatDuration, startTranscribe } from '../api'
import type { SttTask, SystemInfo } from '../types'
import { Button, Field, Icon, ProgressBar, Spinner } from './ui'

const LANGUAGES = [
  ['auto', 'Detect automatically'],
  ['en', 'English'],
  ['hi', 'Hindi'],
  ['es', 'Spanish'],
  ['pt', 'Portuguese'],
  ['fr', 'French'],
  ['de', 'German'],
  ['ar', 'Arabic'],
  ['id', 'Indonesian'],
  ['ja', 'Japanese'],
  ['ko', 'Korean'],
  ['zh', 'Chinese'],
]

export function TranscribeView({ system }: { system: SystemInfo | null }) {
  const [file, setFile] = useState<File | null>(null)
  const [language, setLanguage] = useState('auto')
  const [dragging, setDragging] = useState(false)
  const [task, setTask] = useState<SttTask | null>(null)
  const [uploadPct, setUploadPct] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [showOriginal, setShowOriginal] = useState(false)
  const [copied, setCopied] = useState(false)
  const fileInput = useRef<HTMLInputElement>(null)

  // Poll the running task until it finishes.
  useEffect(() => {
    if (!task || task.status === 'done' || task.status === 'error') return
    const timer = setInterval(() => {
      api
        .stt(task.id)
        .then((next) => {
          setTask(next)
          if (next.status === 'error') setError(next.error || 'Transcription failed.')
        })
        .catch((err) => {
          setError(err instanceof Error ? err.message : 'Lost track of the transcription.')
          setBusy(false)
        })
    }, 1500)
    return () => clearInterval(timer)
  }, [task])

  const running = task !== null && (task.status === 'queued' || task.status === 'processing')
  const done = task !== null && task.status === 'done'
  const activeText = useMemo(() => {
    if (!task) return ''
    return showOriginal ? task.original : task.text
  }, [task, showOriginal])

  function pickFile(selected: File | null | undefined) {
    if (!selected) return
    setFile(selected)
    setTask(null)
    setError('')
    setShowOriginal(false)
  }

  async function start() {
    if (!file || busy) return
    setBusy(true)
    setError('')
    setTask(null)
    setUploadPct(0)
    const form = new FormData()
    form.append('language', language)
    form.append('file', file)
    try {
      const created = await startTranscribe(form, setUploadPct)
      setTask(created)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Something went wrong.')
    } finally {
      setBusy(false)
    }
  }

  async function copy() {
    if (!activeText) return
    try {
      await navigator.clipboard.writeText(activeText)
      setCopied(true)
      setTimeout(() => setCopied(false), 1600)
    } catch {
      setError('Could not copy to the clipboard.')
    }
  }

  async function reset() {
    if (task) {
      api.cancelStt(task.id).catch(() => undefined)
    }
    setTask(null)
    setFile(null)
    setError('')
    setUploadPct(0)
    setShowOriginal(false)
  }

  return (
    <div className="animate-rise space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white sm:text-[28px]">Speech to text</h1>
          <p className="mt-1.5 text-sm text-mist-400">
            Drop an audio or video file and get the full transcript with timestamps, plus an SRT you can reuse.
          </p>
        </div>
        <span className="chip">
          <Icon name="mic" className="size-3.5 text-brand-400" />
          Whisper {system?.settings.whisper_model ?? 'small'} · on-device
        </span>
      </header>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="card p-5 sm:p-6">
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
            onClick={() => !running && fileInput.current?.click()}
            className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed px-6 py-10 text-center transition ${
              dragging
                ? 'border-brand-500 bg-brand-500/[0.06]'
                : file
                  ? 'border-ink-600 bg-ink-900/60'
                  : 'border-ink-600 bg-ink-900/40 hover:border-ink-600 hover:bg-ink-900'
            } ${running ? 'pointer-events-none opacity-70' : ''}`}
          >
            <input
              ref={fileInput}
              type="file"
              accept="audio/*,video/*,.mp3,.m4a,.wav,.ogg,.flac,.aac,.mp4,.mkv,.mov,.webm"
              className="hidden"
              onChange={(event) => pickFile(event.target.files?.[0])}
            />
            {file ? (
              <>
                <span className="grid size-11 place-items-center rounded-xl bg-ink-800 text-brand-400">
                  <Icon name={file.type.startsWith('audio') ? 'mic' : 'film'} className="size-5" />
                </span>
                <p className="mt-3 max-w-full truncate text-sm font-semibold text-white">{file.name}</p>
                <p className="mt-1 text-xs text-mist-500">
                  {(file.size / (1024 * 1024)).toFixed(1)} MB · click to choose another
                </p>
              </>
            ) : (
              <>
                <span className="grid size-11 place-items-center rounded-xl bg-ink-800 text-mist-300">
                  <Icon name="mic" className="size-5" />
                </span>
                <p className="mt-3 text-sm font-semibold text-mist-200">Drop audio or video here</p>
                <p className="mt-1 text-xs text-mist-500">MP3, M4A, WAV, OGG, FLAC or any video — or click to browse</p>
              </>
            )}
          </div>

          <div className="divider my-5" />

          <Field label="Spoken language" hint="Hinglish works best on auto or Hindi">
            <select
              value={language}
              onChange={(event) => setLanguage(event.target.value)}
              className="input w-full py-2.5"
              disabled={running}
            >
              {LANGUAGES.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </Field>

          {busy && uploadPct > 0 && uploadPct < 100 && (
            <div className="mt-5 space-y-1.5">
              <div className="flex justify-between text-xs text-mist-400">
                <span>Uploading file…</span>
                <span>{uploadPct}%</span>
              </div>
              <ProgressBar value={uploadPct} />
            </div>
          )}

          {running && (
            <div className="mt-5 space-y-2 rounded-xl border border-ink-700 bg-ink-900/60 p-4">
              <div className="flex items-center gap-2 text-sm font-semibold text-mist-200">
                <Spinner className="size-4 text-brand-400" />
                {task?.stage || 'Starting…'}
              </div>
              <ProgressBar value={task?.progress ?? 0} />
              <p className="text-[11px] text-mist-500">
                Long files take a while on {system?.settings.whisper_device === 'cpu' ? 'CPU' : 'this machine'}. You can
                leave this page open — the tab will show progress as it goes.
              </p>
            </div>
          )}

          {error && (
            <div className="mt-5 flex items-start gap-2.5 rounded-xl border border-red-500/25 bg-red-500/[0.07] px-3.5 py-3 text-sm text-red-200">
              <Icon name="alert" className="mt-0.5 size-4 shrink-0 text-red-400" />
              <span className="min-w-0 break-words">{error}</span>
            </div>
          )}

          {!done && (
            <Button
              variant="primary"
              onClick={start}
              disabled={!file || busy || running}
              className="mt-6 w-full py-3.5"
            >
              {busy || running ? <Spinner /> : <Icon name="mic" className="size-4" />}
              {busy ? 'Uploading…' : running ? 'Transcribing…' : 'Transcribe'}
            </Button>
          )}

          {done && task && (
            <div className="mt-6 space-y-4">
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <Stat label="Language" value={task.language.toUpperCase() || '—'} />
                <Stat label="Length" value={formatDuration(task.duration)} />
                <Stat label="Words" value={String(task.words)} />
                <Stat label="Device" value={task.device ? task.device.toUpperCase() : '—'} />
              </div>

              <div className="rounded-xl border border-ink-700 bg-ink-900/60">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-ink-800 px-4 py-2.5">
                  <div className="flex items-center gap-2 text-xs font-semibold text-mist-300">
                    <Icon name="film" className="size-3.5 text-brand-400" />
                    Transcript
                  </div>
                  <div className="flex items-center gap-1.5">
                    {task.hinglish && (
                      <button
                        onClick={() => setShowOriginal((value) => !value)}
                        className="cursor-pointer rounded-lg px-2 py-1 text-[11px] font-semibold text-mist-400 hover:text-mist-200"
                      >
                        {showOriginal ? 'Show Hinglish' : 'Show original script'}
                      </button>
                    )}
                    <button
                      onClick={copy}
                      className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-ink-700 px-2 py-1 text-[11px] font-semibold text-mist-300 hover:border-ink-600 hover:text-white"
                    >
                      <Icon name={copied ? 'check' : 'copy'} className="size-3" />
                      {copied ? 'Copied' : 'Copy'}
                    </button>
                  </div>
                </div>
                <div className="max-h-[440px] overflow-y-auto px-4 py-3">
                  {task.segments.length ? (
                    <ol className="space-y-1.5">
                      {task.segments.map((segment, index) => (
                        <li key={index} className="flex gap-3 text-[13px] leading-relaxed">
                          <span className="shrink-0 pt-0.5 font-mono text-[10px] text-mist-500">
                            {formatDuration(segment.start)}
                          </span>
                          <span className="text-mist-200">{showOriginal ? segment.original : segment.text}</span>
                        </li>
                      ))}
                    </ol>
                  ) : (
                    <p className="text-sm text-mist-400">No speech was detected in this file.</p>
                  )}
                </div>
              </div>

              <div className="flex flex-wrap gap-2">
                <a
                  href={`/api/stt/${task.id}/srt`}
                  className="btn btn-secondary flex-1"
                  download
                >
                  <Icon name="download" className="size-4" />
                  Download SRT
                </a>
                <a
                  href={`/api/stt/${task.id}/txt`}
                  className="btn btn-secondary flex-1"
                  download
                >
                  <Icon name="download" className="size-4" />
                  Download text
                </a>
              </div>

              <Button variant="ghost" onClick={reset} className="w-full">
                Transcribe another file
              </Button>
            </div>
          )}
        </div>

        <aside className="space-y-4">
          <div className="card p-5">
            <h2 className="text-sm font-semibold text-white">How it works</h2>
            <ol className="mt-4 space-y-4">
              {[
                ['Upload', 'Audio or video — it is converted to 16 kHz mono locally.'],
                ['Listen', 'Whisper transcribes with word-level timestamps.'],
                ['Read', 'Hindi script is shown as Hinglish; English is left as is.'],
                ['Export', 'Copy the text or download an SRT with matching timings.'],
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
              <Icon name="cpu" className="size-3.5 text-brand-400" />
              Model
            </div>
            <p className="mt-2 text-xs leading-relaxed text-mist-500">
              Whisper: <b className="text-mist-300">{system?.settings.whisper_model ?? 'small'}</b>
              <br />
              Device: <b className="text-mist-300">{system?.settings.whisper_device === 'cpu' ? 'CPU' : 'GPU when available'}</b>
              <br />
              Change this in Settings — bigger models are slower but more accurate.
            </p>
          </div>
        </aside>
      </div>
    </div>
  )
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border border-ink-700 bg-ink-900/60 px-3 py-2">
      <div className="text-[10px] font-semibold tracking-wide text-mist-500 uppercase">{label}</div>
      <div className="mt-0.5 truncate text-sm font-semibold text-white">{value}</div>
    </div>
  )
}
