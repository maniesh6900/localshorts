import { useCallback, useEffect, useState } from 'react'
import { api } from './api'
import type { SystemInfo } from './types'
import { Icon } from './components/ui'
import { CreateView } from './components/CreateView'
import { LibraryView } from './components/LibraryView'
import { JobView } from './components/JobView'
import { SettingsView } from './components/SettingsView'
import { TranscribeView } from './components/TranscribeView'

type Route =
  | { view: 'create' }
  | { view: 'transcribe' }
  | { view: 'library' }
  | { view: 'settings' }
  | { view: 'job'; id: string }

function parseHash(): Route {
  const hash = window.location.hash.replace(/^#\/?/, '')
  if (hash.startsWith('jobs/')) return { view: 'job', id: hash.slice(5) }
  if (hash === 'transcribe') return { view: 'transcribe' }
  if (hash === 'library') return { view: 'library' }
  if (hash === 'settings') return { view: 'settings' }
  return { view: 'create' }
}

export function navigate(path: string) {
  window.location.hash = `/${path}`
}

export default function App() {
  const [route, setRoute] = useState<Route>(parseHash)
  const [system, setSystem] = useState<SystemInfo | null>(null)

  const refreshSystem = useCallback(() => {
    api.system().then(setSystem).catch(() => setSystem(null))
  }, [])

  useEffect(() => {
    const onHashChange = () => setRoute(parseHash())
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [])

  useEffect(() => {
    refreshSystem()
    const timer = setInterval(refreshSystem, 20000)
    return () => clearInterval(timer)
  }, [refreshSystem])

  const active = route.view === 'job' ? 'library' : route.view
  const ollamaOk = system?.ollama.ok ?? false

  const nav = [
    { key: 'create', label: 'New clips', icon: 'sparkles' as const, path: '' },
    { key: 'transcribe', label: 'Transcribe', icon: 'mic' as const, path: 'transcribe' },
    { key: 'library', label: 'Library', icon: 'library' as const, path: 'library' },
    { key: 'settings', label: 'Settings', icon: 'settings' as const, path: 'settings' },
  ]

  return (
    <div className="min-h-screen lg:flex">
      <aside className="sticky top-0 z-20 hidden h-screen w-[248px] shrink-0 flex-col border-r border-ink-800/80 bg-ink-900/60 px-4 py-6 backdrop-blur lg:flex">
        <button onClick={() => navigate('')} className="mb-8 flex cursor-pointer items-center gap-3 px-2 text-left">
          <span className="grid size-9 place-items-center rounded-xl bg-gradient-to-br from-brand-400 via-brand-500 to-pink-500 text-ink-950 shadow-[0_8px_24px_-8px_rgba(255,107,61,0.8)]">
            <Icon name="scissors" className="size-[18px]" />
          </span>
          <span>
            <span className="block text-[15px] font-bold tracking-tight text-white">LocalShorts</span>
            <span className="block text-[11px] font-medium text-mist-500">local clip studio</span>
          </span>
        </button>

        <nav className="space-y-1">
          {nav.map((item) => (
            <button
              key={item.key}
              onClick={() => navigate(item.path)}
              className={`nav-item w-full ${active === item.key ? 'nav-item-active' : ''}`}
            >
              <Icon name={item.icon} className="size-[18px]" />
              {item.label}
            </button>
          ))}
        </nav>

        <div className="mt-auto space-y-3">
          <button
            onClick={() => navigate('settings')}
            className="w-full cursor-pointer rounded-xl border border-ink-700 bg-ink-850 p-3 text-left transition hover:border-ink-600"
          >
            <div className="flex items-center gap-2 text-xs font-semibold text-mist-200">
              <span className={`size-1.5 rounded-full ${ollamaOk ? 'bg-acid-400' : 'bg-red-400'}`} />
              Ollama {ollamaOk ? 'connected' : 'offline'}
            </div>
            <div className="mt-2 flex items-center gap-1.5 text-[11px] text-mist-500">
              <Icon name="cpu" className="size-3" />
              {system?.encoder === 'nvenc' ? 'NVENC GPU encoding' : 'CPU encoding'}
            </div>
          </button>
          <p className="px-1 text-[11px] leading-relaxed text-mist-500">
            Everything runs on this machine. No uploads, no accounts.
          </p>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex items-center justify-between gap-4 border-b border-ink-800/80 bg-ink-950/80 px-4 py-3 backdrop-blur lg:hidden">
          <button onClick={() => navigate('')} className="flex cursor-pointer items-center gap-2">
            <span className="grid size-7 place-items-center rounded-lg bg-gradient-to-br from-brand-400 to-pink-500 text-ink-950">
              <Icon name="scissors" className="size-4" />
            </span>
            <span className="text-sm font-bold text-white">LocalShorts</span>
          </button>
          <nav className="flex items-center gap-1">
            {nav.map((item) => (
              <button
                key={item.key}
                onClick={() => navigate(item.path)}
                className={`cursor-pointer rounded-lg px-2.5 py-1.5 text-xs font-semibold ${
                  active === item.key ? 'bg-ink-700 text-white' : 'text-mist-400'
                }`}
              >
                {item.label}
              </button>
            ))}
          </nav>
        </header>

        <main className="mx-auto w-full max-w-[1180px] flex-1 px-4 py-6 sm:px-6 lg:px-10 lg:py-10">
          {route.view === 'create' && <CreateView system={system} />}
          {route.view === 'transcribe' && <TranscribeView system={system} />}
          {route.view === 'library' && <LibraryView system={system} />}
          {route.view === 'settings' && <SettingsView system={system} refreshSystem={refreshSystem} />}
          {route.view === 'job' && <JobView jobId={route.id} system={system} />}
        </main>
      </div>
    </div>
  )
}
