import type { Clip, Job, Settings, SttTask, SystemInfo } from './types'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init)
  if (!response.ok) {
    let message = `Request failed (${response.status})`
    try {
      const body = await response.json()
      if (body?.detail) message = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch {
      /* keep default message */
    }
    throw new Error(message)
  }
  return response.json() as Promise<T>
}

export const api = {
  system: () => request<SystemInfo>('/api/system'),
  jobs: () => request<Job[]>('/api/jobs'),
  job: (id: string) => request<Job>(`/api/jobs/${id}`),
  deleteJob: (id: string) => request<{ deleted: boolean }>(`/api/jobs/${id}`, { method: 'DELETE' }),
  retryJob: (id: string) => request<Job>(`/api/jobs/${id}/retry`, { method: 'POST' }),
  editClip: (jobId: string, index: number, edits: Record<string, unknown>) =>
    request<Clip>(`/api/jobs/${jobId}/clips/${index}/render`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(edits),
    }),
  rateClip: (jobId: string, index: number, rating: number) =>
    request<{ clip_index: number; rating: number; category: string }>(
      `/api/jobs/${jobId}/clips/${index}/rating`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ rating }),
      },
    ),
  stt: (id: string) => request<SttTask>(`/api/stt/${id}`),
  cancelStt: (id: string) => request<{ deleted: boolean }>(`/api/stt/${id}`, { method: 'DELETE' }),
  settings: () => request<Settings>('/api/settings'),
  saveSettings: (patch: Partial<Settings>) =>
    request<Settings>('/api/settings', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    }),
}

export function createJob(form: FormData, onUploadProgress?: (pct: number) => void): Promise<Job> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', '/api/jobs')
    xhr.responseType = 'json'
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onUploadProgress) {
        onUploadProgress(Math.round((event.loaded / event.total) * 100))
      }
    }
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(xhr.response as Job)
      } else {
        const detail = xhr.response?.detail
        reject(new Error(typeof detail === 'string' ? detail : 'Upload failed. Is the server running?'))
      }
    }
    xhr.onerror = () => reject(new Error('Could not reach the LocalShorts server.'))
    xhr.send(form)
  })
}

export function startTranscribe(
  form: FormData,
  onUploadProgress?: (pct: number) => void,
): Promise<SttTask> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', '/api/stt')
    xhr.responseType = 'json'
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onUploadProgress) {
        onUploadProgress(Math.round((event.loaded / event.total) * 100))
      }
    }
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(xhr.response as SttTask)
      } else {
        const detail = xhr.response?.detail
        reject(new Error(typeof detail === 'string' ? detail : 'Transcription failed. Is the server running?'))
      }
    }
    xhr.onerror = () => reject(new Error('Could not reach the LocalShorts server.'))
    xhr.send(form)
  })
}

export function formatDuration(seconds: number): string {
  if (!seconds || seconds < 0) return '0:00'
  const total = Math.round(seconds)
  const mins = Math.floor(total / 60)
  const secs = total % 60
  return `${mins}:${secs.toString().padStart(2, '0')}`
}

export function timeAgo(timestamp: number): string {
  const diff = Date.now() / 1000 - timestamp
  if (diff < 60) return 'just now'
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`
  return `${Math.floor(diff / 86400)}d ago`
}
