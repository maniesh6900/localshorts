import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'
import { api, formatDuration, timeAgo } from '../api'
import {
  CATEGORY_LABELS,
  type Clip,
  type Job,
  type SystemInfo,
  type WebcamOverride,
} from '../types'
import { Button, Icon, ProgressBar, Spinner } from './ui'
import { navigate } from '../App'

// Manual webcam framing: nudge the panel in steps, zoom within the render
// limits the backend clamps to anyway.
const WEBCAM_MOVE_STEP = 0.05
const WEBCAM_ZOOM_STEP = 0.02
const WEBCAM_SIZE_MIN = 0.15
const WEBCAM_SIZE_MAX = 0.45
const WEBCAM_SIZE_DEFAULT = 0.3
// The preview assumes a 16:9 source frame, the shape of most stream footage.
const WEBCAM_PREVIEW_ASPECT = 16 / 9
const WEBCAM_PANEL_ASPECT = 1080 / 768

function clamp(value: number, low: number, high: number): number {
  return Math.min(high, Math.max(low, value))
}

const STEPS = [
  { label: 'Prepare', from: 0, to: 22 },
  { label: 'Transcribe', from: 22, to: 55 },
  { label: 'Find moments', from: 55, to: 65 },
  { label: 'Render', from: 65, to: 100 },
]

export function JobView({ jobId, system }: { jobId: string; system: SystemInfo | null }) {
  const [job, setJob] = useState<Job | null>(null)
  const [loadError, setLoadError] = useState('')
  // Bumped when a clip starts re-rendering so the poll picks the job back up.
  const [refreshTick, setRefreshTick] = useState(0)

  useEffect(() => {
    let alive = true
    let timer: number | undefined

    const load = async () => {
      try {
        const next = await api.job(jobId)
        if (!alive) return
        setJob(next)
        setLoadError('')
        const rendering = next.clips?.some((clip) => clip.rendering) ?? false
        if (next.status === 'processing' || next.status === 'queued' || rendering) {
          timer = window.setTimeout(load, 1500)
        }
      } catch (err) {
        if (!alive) return
        setLoadError(err instanceof Error ? err.message : 'Could not load this job.')
      }
    }

    load()
    return () => {
      alive = false
      if (timer) window.clearTimeout(timer)
    }
  }, [jobId, refreshTick])

  async function remove() {
    if (!job) return
    if (!window.confirm('Delete this project and its clips from disk?')) return
    await api.deleteJob(job.id).catch(() => undefined)
    navigate('library')
  }

  async function retry() {
    if (!job) return
    const next = await api.retryJob(job.id).catch(() => null)
    if (next) setJob(next)
  }

  if (loadError) {
    return (
      <div className="card p-8 text-center">
        <p className="text-sm text-red-300">{loadError}</p>
        <Button onClick={() => navigate('library')} className="mt-4">
          Back to library
        </Button>
      </div>
    )
  }

  if (!job) {
    return (
      <div className="flex items-center gap-3 text-sm text-mist-400">
        <Spinner /> Loading project…
      </div>
    )
  }

  const working = job.status === 'processing' || job.status === 'queued'
  const clip = job.clips[0]

  return (
    <div className="animate-rise space-y-6">
      <button
        onClick={() => navigate('library')}
        className="inline-flex cursor-pointer items-center gap-1.5 text-xs font-semibold text-mist-400 transition hover:text-mist-200"
      >
        <Icon name="back" className="size-3.5" /> All projects
      </button>

      <div className="card flex flex-wrap items-start justify-between gap-5 p-5 sm:p-6">
        <div className="flex min-w-0 items-start gap-4">
          <div className="relative hidden h-[104px] w-[58px] shrink-0 overflow-hidden rounded-lg border border-ink-700 bg-ink-900 sm:block">
            {clip?.thumbnail ? (
              <img src={clip.thumbnail} alt="" className="size-full object-cover" />
            ) : (
              <span className="grid size-full place-items-center text-mist-500">
                <Icon name="film" className="size-5" />
              </span>
            )}
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge status={job.status} />
              <span className="chip">{timeAgo(job.created_at)}</span>
            </div>
            <h1 className="mt-2 truncate text-xl font-bold tracking-tight text-white sm:text-2xl">{job.title || 'Untitled video'}</h1>
            <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-mist-500">
              {job.duration > 0 && (
                <span className="inline-flex items-center gap-1">
                  <Icon name="clock" className="size-3.5" /> {formatDuration(job.duration)} source
                </span>
              )}
              <span className="inline-flex items-center gap-1">
                <Icon name={job.source_kind === 'url' ? 'link' : 'folder'} className="size-3.5" />
                {job.source_kind === 'url' ? 'YouTube link' : 'Uploaded file'}
              </span>
              <span className="chip">
                {CATEGORY_LABELS[job.options.category ?? 'general']}
              </span>
              <span>{job.clips.length} clip{job.clips.length === 1 ? '' : 's'}</span>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {job.status === 'done' && job.clips.length > 0 && (
            <a
              href={`/api/jobs/${job.id}/download`}
              className="btn btn-primary"
              download={`localshorts-${job.id}.zip`}
            >
              <Icon name="download" className="size-4" /> Download all
            </a>
          )}
          {(job.status === 'error' || job.status === 'done') && (
            <Button onClick={retry} title="Run this project again">
              <Icon name="refresh" className="size-4" /> Re-run
            </Button>
          )}
          <Button variant="ghost" onClick={remove} title="Delete project">
            <Icon name="trash" className="size-4" />
          </Button>
        </div>
      </div>

      {working && (
        <div className="card p-5 sm:p-6">
          <div className="flex items-center justify-between gap-4">
            <div className="flex items-center gap-2.5">
              <Spinner className="size-4 text-brand-400" />
              <span className="text-sm font-semibold text-white">{job.stage}</span>
            </div>
            <span className="text-xs font-semibold tabular-nums text-mist-400">{Math.round(job.progress)}%</span>
          </div>
          <ProgressBar value={job.progress} className="mt-3" />
          <div className="mt-5 grid grid-cols-4 gap-2">
            {STEPS.map((step) => {
              const done = job.progress >= step.to - 0.5
              const active = !done && job.progress >= step.from
              return (
                <div key={step.label} className="space-y-1.5">
                  <div
                    className={`h-1 rounded-full ${
                      done ? 'bg-brand-500' : active ? 'bg-brand-500/50' : 'bg-ink-700'
                    }`}
                  />
                  <span
                    className={`block text-[11px] font-medium ${
                      done ? 'text-mist-300' : active ? 'text-white' : 'text-mist-500'
                    }`}
                  >
                    {step.label}
                  </span>
                </div>
              )
            })}
          </div>
          <p className="mt-4 text-xs leading-relaxed text-mist-500">
            {system?.encoder === 'nvenc'
              ? 'Rendering uses your NVIDIA GPU. Keep this tab open — progress pauses updates when you leave.'
              : 'Rendering runs on CPU, so longer clips take a while. Keep this tab open to follow progress.'}
          </p>
        </div>
      )}

      {job.status === 'error' && (
        <div className="rounded-2xl border border-red-500/25 bg-red-500/[0.06] p-5">
          <div className="flex items-start gap-2.5">
            <Icon name="alert" className="mt-0.5 size-4 shrink-0 text-red-400" />
            <div>
              <p className="text-sm font-semibold text-red-200">This project failed</p>
              <p className="mt-1 text-sm leading-relaxed break-words text-red-200/80">{job.error}</p>
            </div>
          </div>
        </div>
      )}

      {working && job.clips.length === 0 && (
        <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
          {Array.from({ length: Math.min(4, job.options.clip_count) }).map((_, index) => (
            <div key={index} className="space-y-3">
              <div className="shimmer aspect-[9/16] w-full rounded-2xl" />
              <div className="shimmer h-3.5 w-3/4 rounded" />
              <div className="shimmer h-3 w-1/2 rounded" />
            </div>
          ))}
        </div>
      )}

      {job.clips.length > 0 && (
        <div>
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">
              {job.status === 'done' ? 'Your clips' : 'Rendered so far'}
            </h2>
            <span className="text-xs text-mist-500">
              {job.options.framing === 'crop'
                ? 'Fill frame'
                : job.options.framing === 'gaming'
                  ? 'Gaming split'
                  : 'Blurred backdrop'} ·{' '}
              {job.options.captions ? 'Captions on' : 'No captions'}
            </span>
          </div>
          <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
            {job.clips.map((item) => (
              <ClipCard
                key={item.index}
                clip={item}
                jobId={job.id}
                canEdit={job.status === 'done'}
                onRenderStarted={() => setRefreshTick((tick) => tick + 1)}
                handoffUrl={openCutHandoffUrl(item, job)}
              />
            ))}
          </div>
        </div>
      )}

      {job.log.length > 0 && (
        <details className="card p-4">
          <summary className="cursor-pointer text-xs font-semibold text-mist-400">Activity log</summary>
          <ul className="mt-3 space-y-1.5">
            {job.log.map((entry, index) => (
              <li key={index} className="text-[11px] leading-relaxed text-mist-500">
                <span className="text-mist-500">{new Date(entry.at * 1000).toLocaleTimeString()}</span>{' '}
                {entry.message}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}

function StatusBadge({ status }: { status: Job['status'] }) {
  const map = {
    queued: ['Queued', 'border-ink-600 bg-ink-800 text-mist-400'],
    processing: ['Working', 'border-brand-500/30 bg-brand-500/10 text-brand-300'],
    done: ['Ready', 'border-acid-400/30 bg-acid-400/10 text-acid-400'],
    error: ['Failed', 'border-red-500/30 bg-red-500/10 text-red-300'],
  } as const
  const [label, classes] = map[status]
  return <span className={`inline-flex items-center rounded-full border px-2.5 py-1 text-[11px] font-semibold ${classes}`}>{label}</span>
}

function openCutHandoffUrl(clip: Clip, job: Job) {
  // The editor is bundled into this app (frontend/public/editor), so it is
  // served from the same origin — no second dev server or port.
  // Hand over the original source plus in/out points, not the rendered clip:
  // the burnt-in captions and hook would otherwise be baked into the footage
  // and impossible to edit on OpenCut's timeline.
  const src = new URL(job.source_media_url || clip.url, window.location.origin).href
  const name = clip.title || `Clip ${clip.index + 1}`
  // The editor posts exports back to this job instead of downloading them.
  const params = new URLSearchParams({ src, name, job: job.id })
  if (job.source_media_url) {
    params.set('start', clip.start.toFixed(3))
    params.set('end', clip.end.toFixed(3))
  }
  // index.html is explicit: the dev server would otherwise serve the SPA shell.
  return `/editor/index.html?${params.toString()}`
}

function ClipCard({
  clip,
  jobId,
  canEdit,
  onRenderStarted,
  handoffUrl,
}: {
  clip: Clip
  jobId: string
  canEdit: boolean
  onRenderStarted: () => void
  handoffUrl: string
}) {
  const [copied, setCopied] = useState(false)
  const [rating, setRating] = useState(clip.rating ?? 0)
  const [savingRating, setSavingRating] = useState(false)
  const [webcamX, setWebcamX] = useState(clip.webcam_override?.x ?? 0.5)
  const [webcamY, setWebcamY] = useState(clip.webcam_override?.y ?? 0.5)
  const [webcamSize, setWebcamSize] = useState(clip.webcam_override?.size ?? WEBCAM_SIZE_DEFAULT)
  const [savingWebcam, setSavingWebcam] = useState(false)
  const [webcamError, setWebcamError] = useState('')
  const previewRef = useRef<HTMLDivElement>(null)
  const dragRef = useRef<{
    pointerId: number
    mode: 'move' | 'resize'
    frameW: number
    frameH: number
    startX: number
    startY: number
    originX: number
    originY: number
    originSize: number
  } | null>(null)

  async function rate(value: number) {
    if (savingRating) return
    const previous = rating
    const next = rating === value ? 0 : value
    setRating(next)
    setSavingRating(true)
    try {
      await api.rateClip(jobId, clip.index, next)
    } catch {
      setRating(previous)
    } finally {
      setSavingRating(false)
    }
  }
  // Gaming clips built from a stream need a manual corner when the detector
  // framed the wrong part of the gameplay.
  const canFixWebcam = canEdit && clip.framing === 'gaming' && !clip.rendering

  async function applyWebcam(override: WebcamOverride | null) {
    if (savingWebcam) return
    setSavingWebcam(true)
    setWebcamError('')
    try {
      await api.editClip(jobId, clip.index, { framing: 'gaming', webcam_override: override })
      onRenderStarted()
    } catch (err) {
      setWebcamError(err instanceof Error ? err.message : 'Could not re-render this clip.')
    } finally {
      setSavingWebcam(false)
    }
  }

  function moveWebcam(dx: number, dy: number) {
    setWebcamX((value) => clamp(value + dx, 0, 1))
    setWebcamY((value) => clamp(value + dy, 0, 1))
  }

  function zoomWebcam(delta: number) {
    setWebcamSize((value) => clamp(value + delta, WEBCAM_SIZE_MIN, WEBCAM_SIZE_MAX))
  }

  // Same shape and clamping the renderer uses, so the box matches the output.
  const panelWidth = clamp(webcamSize, WEBCAM_SIZE_MIN, WEBCAM_SIZE_MAX)
  const panelHeight = panelWidth * (WEBCAM_PREVIEW_ASPECT / WEBCAM_PANEL_ASPECT)
  const panelLeft = clamp(webcamX - panelWidth / 2, 0, 1 - panelWidth)
  const panelTop = clamp(webcamY - panelHeight / 2, 0, 1 - panelHeight)

  function startPreviewDrag(event: ReactPointerEvent<HTMLElement>, mode: 'move' | 'resize') {
    const frame = previewRef.current
    if (!frame || savingWebcam) return
    event.preventDefault()
    // The resize handle sits inside the draggable box; don't start both.
    event.stopPropagation()
    const rect = frame.getBoundingClientRect()
    dragRef.current = {
      pointerId: event.pointerId,
      mode,
      frameW: rect.width,
      frameH: rect.height,
      startX: event.clientX,
      startY: event.clientY,
      originX: webcamX,
      originY: webcamY,
      originSize: webcamSize,
    }
    event.currentTarget.setPointerCapture(event.pointerId)
  }

  function movePreviewDrag(event: ReactPointerEvent<HTMLElement>) {
    const drag = dragRef.current
    if (!drag || drag.pointerId !== event.pointerId) return
    const dx = (event.clientX - drag.startX) / drag.frameW
    const dy = (event.clientY - drag.startY) / drag.frameH
    if (drag.mode === 'move') {
      setWebcamX(clamp(drag.originX + dx, 0, 1))
      setWebcamY(clamp(drag.originY + dy, 0, 1))
    } else {
      setWebcamSize(clamp(drag.originSize + dx, WEBCAM_SIZE_MIN, WEBCAM_SIZE_MAX))
    }
  }

  function endPreviewDrag(event: ReactPointerEvent<HTMLElement>) {
    if (dragRef.current?.pointerId === event.pointerId) dragRef.current = null
  }

  async function useSelectedWebcam() {
    await applyWebcam({
      x: Number(webcamX.toFixed(3)),
      y: Number(webcamY.toFixed(3)),
      size: Number(webcamSize.toFixed(3)),
    })
  }

  async function resetWebcam() {
    setWebcamX(0.5)
    setWebcamY(0.5)
    setWebcamSize(WEBCAM_SIZE_DEFAULT)
    await applyWebcam(null)
  }

  // Only rendered clips can be handed off — never a clip that is still being made.
  const canHandoff = canEdit && Boolean(clip.url) && !clip.rendering

  async function copyCaption() {
    const text = [clip.title, clip.caption].filter(Boolean).join('\n\n')
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1600)
    } catch {
      /* clipboard may be blocked */
    }
  }

  return (
    <div className="group animate-rise">
      <div className="relative overflow-hidden rounded-2xl border border-ink-700 bg-black">
        <video
          src={clip.url}
          poster={clip.thumbnail || undefined}
          controls
          playsInline
          preload="metadata"
          className="aspect-[9/16] w-full bg-black object-contain"
        />
        <div className="pointer-events-none absolute top-2.5 left-2.5 flex gap-1.5">
          {clip.source === 'ai' && clip.score > 0 && (
            <span className="rounded-full bg-ink-950/80 px-2 py-1 text-[10px] font-bold text-acid-400 backdrop-blur">
              {clip.score} viral score
            </span>
          )}
          <span className="rounded-full bg-ink-950/80 px-2 py-1 text-[10px] font-semibold text-mist-200 backdrop-blur">
            {clip.duration.toFixed(0)}s
          </span>
        </div>
        {clip.rendering && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-ink-950/70 px-6 text-center backdrop-blur-sm">
            <Spinner className="size-5 text-brand-400" />
            <span className="text-[11px] font-semibold text-mist-200">{clip.render_stage || 'Re-rendering…'}</span>
            <span className="w-24">
              <ProgressBar value={clip.render_progress ?? 10} />
            </span>
          </div>
        )}
      </div>

      <div className="mt-3 space-y-2">
        <h3 className="line-clamp-2 text-[13px] font-semibold leading-snug text-mist-200">{clip.title}</h3>
        {clip.hook && <p className="line-clamp-2 text-xs leading-relaxed text-brand-300/90">“{clip.hook}”</p>}
        <div className="flex items-center gap-1.5">
          <span className="text-[10px] font-semibold tracking-wide text-mist-500 uppercase">Rate</span>
          {[1, 2, 3, 4, 5].map((value) => (
            <button
              key={value}
              onClick={() => rate(value)}
              disabled={savingRating}
              title={`${value} star${value === 1 ? '' : 's'} — your ratings teach the AI what clips to make`}
              className={`cursor-pointer text-sm leading-none transition disabled:opacity-60 ${
                value <= rating ? 'text-acid-400' : 'text-mist-600 hover:text-mist-400'
              }`}
            >
              ★
            </button>
          ))}
          {rating > 0 && <span className="ml-1 text-[10px] text-mist-500">{rating}/5 saved</span>}
        </div>
        {clip.framing === 'gaming' && (canEdit || clip.webcam_override) && (
          <div className="space-y-2 rounded-lg border border-ink-700 bg-ink-900/60 p-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[10px] font-semibold tracking-wide text-mist-500 uppercase">
                Webcam panel
              </span>
              <span className="text-[10px] text-mist-500">
                {clip.webcam_override ? 'Manual' : 'Auto-detected'}
              </span>
            </div>
            {canFixWebcam && (
              <>
                <div
                  ref={previewRef}
                  className="relative aspect-video w-full touch-none overflow-hidden rounded-md border border-ink-700 bg-ink-950"
                  style={{
                    backgroundImage:
                      'linear-gradient(to right, rgba(255,255,255,0.05) 1px, transparent 1px), linear-gradient(to bottom, rgba(255,255,255,0.05) 1px, transparent 1px)',
                    backgroundSize: '12.5% 12.5%',
                  }}
                >
                  <div
                    onPointerDown={(event) => startPreviewDrag(event, 'move')}
                    onPointerMove={movePreviewDrag}
                    onPointerUp={endPreviewDrag}
                    onPointerCancel={endPreviewDrag}
                    className="absolute cursor-move rounded-sm border border-acid-400 bg-acid-400/20"
                    style={{
                      left: `${panelLeft * 100}%`,
                      top: `${panelTop * 100}%`,
                      width: `${panelWidth * 100}%`,
                      height: `${panelHeight * 100}%`,
                    }}
                  >
                    <span className="pointer-events-none absolute inset-0 grid place-items-center text-[8px] font-semibold tracking-wide text-acid-400 uppercase">
                      Facecam
                    </span>
                    <span
                      onPointerDown={(event) => startPreviewDrag(event, 'resize')}
                      onPointerMove={movePreviewDrag}
                      onPointerUp={endPreviewDrag}
                      onPointerCancel={endPreviewDrag}
                      title="Drag sideways to zoom"
                      className="absolute right-0 bottom-0 size-2.5 cursor-nwse-resize touch-none rounded-sm border border-acid-400 bg-ink-900"
                    />
                  </div>
                </div>
                <p className="text-[10px] leading-relaxed text-mist-500">
                  Drag the box onto the facecam; drag its corner to zoom.
                </p>
                <div className="flex items-start gap-2">
                  <div className="grid shrink-0 grid-cols-3 gap-1">
                    <span />
                    <button
                      onClick={() => moveWebcam(0, -WEBCAM_MOVE_STEP)}
                      disabled={savingWebcam || webcamY <= 0}
                      title="Move the webcam panel up"
                      className="webcam-control"
                    >
                      ↑
                    </button>
                    <span />
                    <button
                      onClick={() => moveWebcam(-WEBCAM_MOVE_STEP, 0)}
                      disabled={savingWebcam || webcamX <= 0}
                      title="Move the webcam panel left"
                      className="webcam-control"
                    >
                      ←
                    </button>
                    <span className="grid place-items-center text-[9px] font-semibold text-mist-600 uppercase">
                      Move
                    </span>
                    <button
                      onClick={() => moveWebcam(WEBCAM_MOVE_STEP, 0)}
                      disabled={savingWebcam || webcamX >= 1}
                      title="Move the webcam panel right"
                      className="webcam-control"
                    >
                      →
                    </button>
                    <span />
                    <button
                      onClick={() => moveWebcam(0, WEBCAM_MOVE_STEP)}
                      disabled={savingWebcam || webcamY >= 1}
                      title="Move the webcam panel down"
                      className="webcam-control"
                    >
                      ↓
                    </button>
                    <span />
                  </div>
                  <div className="min-w-0 flex-1 space-y-1.5">
                    <div className="flex items-baseline justify-between gap-2">
                      <span className="text-[9px] font-semibold text-mist-600 uppercase">Zoom</span>
                      <span className="text-[10px] tabular-nums text-mist-400">
                        {Math.round(webcamSize * 100)}%
                      </span>
                    </div>
                    <div className="grid grid-cols-2 gap-1">
                      <button
                        onClick={() => zoomWebcam(WEBCAM_ZOOM_STEP)}
                        disabled={savingWebcam || webcamSize >= WEBCAM_SIZE_MAX}
                        title="Zoom the webcam panel out"
                        className="webcam-control text-xs"
                      >
                        −
                      </button>
                      <button
                        onClick={() => zoomWebcam(-WEBCAM_ZOOM_STEP)}
                        disabled={savingWebcam || webcamSize <= WEBCAM_SIZE_MIN}
                        title="Zoom the webcam panel in"
                        className="webcam-control text-xs"
                      >
                        +
                      </button>
                    </div>
                    <p className="text-[10px] tabular-nums text-mist-500">
                      X {Math.round(webcamX * 100)} · Y {Math.round(webcamY * 100)}
                    </p>
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-1.5">
                  <button
                    onClick={useSelectedWebcam}
                    disabled={savingWebcam}
                    className="btn btn-secondary btn-small justify-center disabled:opacity-50"
                  >
                    {savingWebcam ? <Spinner className="size-3.5" /> : <Icon name="check" className="size-3.5" />}
                    Apply
                  </button>
                  <button
                    onClick={resetWebcam}
                    disabled={savingWebcam}
                    className="btn btn-ghost btn-small justify-center disabled:opacity-50"
                  >
                    <Icon name="refresh" className="size-3.5" />
                    Auto
                  </button>
                </div>
                <p className="text-[10px] leading-relaxed text-mist-500">
                  If detection framed the gameplay instead of the facecam, move and zoom the panel onto it, then Apply.
                </p>
              </>
            )}
            {webcamError && <p className="text-[10px] text-red-300">{webcamError}</p>}
          </div>
        )}
        {clip.render_error && (
          <p className="flex items-start gap-1.5 rounded-lg border border-red-500/25 bg-red-500/[0.06] px-2 py-1.5 text-[10px] leading-relaxed text-red-200">
            <Icon name="alert" className="mt-0.5 size-3 shrink-0 text-red-400" />
            {clip.render_error}
          </p>
        )}
        <div className={`grid gap-1.5 ${canHandoff ? 'grid-cols-3' : 'grid-cols-2'}`}>
          <a
            href={clip.url}
            download
            className="btn btn-secondary btn-small min-w-0"
            title="Download this clip"
          >
            <Icon name="download" className="size-3.5 shrink-0" />
            <span className="truncate">Download</span>
          </a>
          {canHandoff && (
            <a
              href={handoffUrl}
              target="_blank"
              rel="noreferrer"
              className="btn btn-secondary btn-small min-w-0"
              title="Open the original source in the editor"
            >
              <Icon name="scissors" className="size-3.5 shrink-0" />
              <span className="truncate">Edit</span>
            </a>
          )}
          <button
            onClick={copyCaption}
            className="btn btn-secondary btn-small min-w-0"
            title="Copy title and caption"
          >
            <Icon name={copied ? 'check' : 'copy'} className={`size-3.5 shrink-0 ${copied ? 'text-acid-400' : ''}`} />
            <span className="truncate">{copied ? 'Copied' : 'Copy'}</span>
          </button>
        </div>
        {(clip.caption || clip.transcript) && (
          <details className="pt-0.5">
            <summary className="cursor-pointer text-[11px] font-medium text-mist-500 hover:text-mist-300">
              Caption & transcript
            </summary>
            <div className="mt-2 space-y-2 rounded-lg border border-ink-700 bg-ink-900/60 p-2.5">
              {clip.caption && <p className="text-[11px] leading-relaxed text-mist-300">{clip.caption}</p>}
              {clip.transcript && (
                <p className="text-[11px] leading-relaxed text-mist-500">{clip.transcript}</p>
              )}
            </div>
          </details>
        )}
      </div>
    </div>
  )
}
