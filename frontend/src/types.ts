export type JobStatus = 'queued' | 'processing' | 'done' | 'error'

export interface Clip {
  index: number
  start: number
  end: number
  duration: number
  score: number
  title: string
  hook: string
  reason: string
  caption: string
  transcript: string
  url: string
  thumbnail: string
  source: 'ai' | 'heuristic' | 'edited'

  /* Editor state, present once the clip has been rendered. */
  orig_start?: number
  orig_end?: number
  framing?: 'blur' | 'crop'
  captions?: boolean
  offset?: number | null
  volume?: number
  version?: number
  rendering?: boolean
  render_stage?: string
  render_progress?: number
  render_error?: string
  pending_edit?: Record<string, unknown> | null
}

export interface JobOptions {
  clip_count: number
  min_length: number
  max_length: number
  framing: 'blur' | 'crop'
  captions: boolean
  language: string
  ai_passes: number
}

export interface Job {
  id: string
  created_at: number
  status: JobStatus
  stage: string
  progress: number
  source_kind: 'url' | 'upload'
  source_url: string
  /** Browser URL of the original upload, used by the OpenCut handoff. */
  source_media_url?: string
  title: string
  duration: number
  options: JobOptions
  clips: Clip[]
  error: string
  log: { at: number; message: string }[]
}

export interface SttSegment {
  start: number
  end: number
  text: string
  original: string
}

export interface SttTask {
  id: string
  name: string
  status: 'queued' | 'processing' | 'done' | 'error'
  stage: string
  progress: number
  error: string
  created_at: number
  language: string
  duration: number
  device: string
  hinglish: boolean
  text: string
  original: string
  words: number
  segments: SttSegment[]
}

export interface Settings {
  ollama_url: string
  ollama_model: string
  whisper_model: string
  whisper_device: string
  language: string
  cookies_from_browser: string
  cookies_file: string
}

export interface SystemInfo {
  ollama: { ok: boolean; models: string[]; error: string }
  settings: Settings
  encoder: 'nvenc' | 'x264'
  queue: number
  worker: boolean
}
