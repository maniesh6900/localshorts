import { useEffect, useMemo, useState } from 'react'
import { api, formatDuration, timeAgo } from '../api'
import type { Job, SystemInfo } from '../types'
import { Button, Icon, Spinner } from './ui'
import { navigate } from '../App'

const FILTERS = [
  { key: 'all', label: 'All' },
  { key: 'done', label: 'Ready' },
  { key: 'processing', label: 'In progress' },
  { key: 'error', label: 'Failed' },
] as const

export function LibraryView({ system }: { system: SystemInfo | null }) {
  const [jobs, setJobs] = useState<Job[] | null>(null)
  const [filter, setFilter] = useState<(typeof FILTERS)[number]['key']>('all')
  const [error, setError] = useState('')

  useEffect(() => {
    let alive = true
    const load = async () => {
      try {
        const next = await api.jobs()
        if (alive) setJobs(next)
      } catch (err) {
        if (alive) setError(err instanceof Error ? err.message : 'Could not load projects.')
      }
    }
    load()
    const timer = window.setInterval(load, 4000)
    return () => {
      alive = false
      window.clearInterval(timer)
    }
  }, [])

  const totalClips = useMemo(() => (jobs ?? []).reduce((sum, job) => sum + job.clips.length, 0), [jobs])
  const minutes = useMemo(
    () => (jobs ?? []).reduce((sum, job) => sum + job.duration, 0) / 60,
    [jobs],
  )

  const visible = (jobs ?? []).filter((job) => {
    if (filter === 'all') return true
    if (filter === 'processing') return job.status === 'processing' || job.status === 'queued'
    return job.status === filter
  })

  async function remove(id: string) {
    if (!window.confirm('Delete this project and its clips from disk?')) return
    await api.deleteJob(id).catch(() => undefined)
    setJobs((current) => current?.filter((job) => job.id !== id) ?? null)
  }

  return (
    <div className="animate-rise space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white">Library</h1>
          <p className="mt-1.5 text-sm text-mist-400">Every video you've processed, stored on this machine.</p>
        </div>
        <Button variant="primary" onClick={() => navigate('')}>
          <Icon name="sparkles" className="size-4" /> New clips
        </Button>
      </header>

      <div className="grid grid-cols-3 gap-3">
        {[
          ['Projects', String(jobs?.length ?? 0)],
          ['Clips made', String(totalClips)],
          ['Source footage', `${minutes.toFixed(0)} min`],
        ].map(([label, value]) => (
          <div key={label} className="card px-4 py-3.5">
            <div className="text-lg font-bold text-white sm:text-xl">{value}</div>
            <div className="mt-0.5 text-[11px] font-medium text-mist-500">{label}</div>
          </div>
        ))}
      </div>

      <div className="flex flex-wrap gap-1.5">
        {FILTERS.map((item) => (
          <button
            key={item.key}
            onClick={() => setFilter(item.key)}
            className={`cursor-pointer rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
              filter === item.key ? 'bg-ink-700 text-white' : 'text-mist-400 hover:bg-ink-800 hover:text-mist-200'
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      {error && <div className="rounded-xl border border-red-500/25 bg-red-500/[0.06] p-4 text-sm text-red-200">{error}</div>}

      {jobs === null ? (
        <div className="flex items-center gap-2 text-sm text-mist-400">
          <Spinner /> Loading projects…
        </div>
      ) : visible.length === 0 ? (
        <div className="card flex flex-col items-center justify-center px-6 py-16 text-center">
          <span className="grid size-12 place-items-center rounded-2xl bg-ink-800 text-mist-400">
            <Icon name="film" className="size-6" />
          </span>
          <h2 className="mt-4 text-sm font-semibold text-white">
            {jobs.length === 0 ? 'No projects yet' : 'Nothing in this filter'}
          </h2>
          <p className="mt-1.5 max-w-sm text-xs leading-relaxed text-mist-500">
            {jobs.length === 0
              ? 'Drop a long video on the New clips page and LocalShorts will cut it into shorts for you.'
              : 'Try a different filter to see your other projects.'}
          </p>
          {jobs.length === 0 && (
            <Button variant="primary" onClick={() => navigate('')} className="mt-5">
              <Icon name="upload" className="size-4" /> Add a video
            </Button>
          )}
        </div>
      ) : (
        <ul className="space-y-2.5">
          {visible.map((job) => (
            <li key={job.id}>
              <div className="card group flex items-center gap-4 p-3 transition hover:border-ink-600">
                <button
                  onClick={() => navigate(`jobs/${job.id}`)}
                  className="flex min-w-0 flex-1 cursor-pointer items-center gap-4 text-left"
                >
                  <span className="relative h-[68px] w-[38px] shrink-0 overflow-hidden rounded-md border border-ink-700 bg-ink-900">
                    {job.clips[0]?.thumbnail ? (
                      <img src={job.clips[0].thumbnail} alt="" className="size-full object-cover" />
                    ) : (
                      <span className="grid size-full place-items-center text-mist-500">
                        <Icon name={job.source_kind === 'url' ? 'link' : 'film'} className="size-4" />
                      </span>
                    )}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="flex items-center gap-2">
                      <span className="truncate text-sm font-semibold text-mist-200 group-hover:text-white">
                        {job.title || 'Untitled video'}
                      </span>
                      <StatusPill status={job.status} />
                    </span>
                    <span className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-mist-500">
                      <span>{timeAgo(job.created_at)}</span>
                      {job.duration > 0 && <span>{formatDuration(job.duration)} source</span>}
                      <span>
                        {job.options.clip_count} clips · {job.options.min_length}–{job.options.max_length}s
                      </span>
                      {job.status === 'processing' && <span className="text-brand-300">{job.stage}</span>}
                    </span>
                    {job.status === 'processing' && (
                      <span className="mt-2 block h-1 w-full max-w-[240px] overflow-hidden rounded-full bg-ink-700">
                        <span
                          className="block h-full rounded-full bg-brand-500 transition-all"
                          style={{ width: `${Math.max(3, job.progress)}%` }}
                        />
                      </span>
                    )}
                  </span>
                </button>
                <div className="flex shrink-0 items-center gap-1.5">
                  <Button size="sm" variant="ghost" onClick={() => remove(job.id)} title="Delete project">
                    <Icon name="trash" className="size-4" />
                  </Button>
                  <Button size="sm" onClick={() => navigate(`jobs/${job.id}`)}>
                    Open <Icon name="arrow" className="size-3.5" />
                  </Button>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}

      {system && !system.ollama.ok && (
        <p className="text-xs text-mist-500">
          Heads up: Ollama is offline, so new projects won't get AI-picked moments until it's running.
        </p>
      )}
    </div>
  )
}

function StatusPill({ status }: { status: Job['status'] }) {
  const map = {
    queued: ['Queued', 'bg-ink-700 text-mist-300'],
    processing: ['Working', 'bg-brand-500/15 text-brand-300'],
    done: ['Ready', 'bg-acid-400/15 text-acid-400'],
    error: ['Failed', 'bg-red-500/15 text-red-300'],
  } as const
  const [label, classes] = map[status]
  return <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold ${classes}`}>{label}</span>
}
