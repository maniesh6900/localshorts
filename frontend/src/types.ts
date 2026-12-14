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
  /** 1-5 stars the creator gave this clip; 0 or missing means unrated. */
  rating?: number

  /* Editor state, present once the clip has been rendered. */
  orig_start?: number
  orig_end?: number
  framing?: 'blur' | 'crop' | 'gaming'
  captions?: boolean
  webcam_box?: number[]
  /** Manual webcam position/size, for streams where detection got it wrong. */
  webcam_override?: WebcamOverride | null
  offset?: number | null
  volume?: number
  version?: number
  rendering?: boolean
  render_stage?: string
  render_progress?: number
  render_error?: string
  pending_edit?: Record<string, unknown> | null
}

export interface WebcamOverride {
  /** Panel centre as a fraction of the frame, 0–1. */
  x: number
  /** Panel centre as a fraction of the frame, 0–1. */
  y: number
  /** Panel width as a fraction of the frame width, 0.15–0.45. */
  size: number
}

export interface JobOptions {
  clip_count: number
  min_length: number
  max_length: number
  framing: 'blur' | 'crop' | 'gaming'
  captions: boolean
  webcam_box?: number[]
  language: string
  ai_passes: number
  category?: ClipCategory
}

export type ClipCategory =
  | 'general'
  | 'vlog'
  | 'standup'
  | 'podcast'
  | 'interview'
  | 'education'
  | 'gaming'
  | 'fitness'

export const CATEGORY_LABELS: Record<ClipCategory, string> = {
  general: 'General',
  vlog: 'Vlog',
  standup: 'Stand-up comedy',
  podcast: 'Podcast',
  interview: 'Interview',
  education: 'Education',
  gaming: 'Gaming',
  fitness: 'Fitness',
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
  /** Run LFM3-Omni over the video to tag laughter, applause and action. */
  context_tagger: boolean
  context_model: string
  /** 90-second video windows per job; long videos are sampled evenly. */
  context_max_windows: number
}

export interface SystemInfo {
  ollama: { ok: boolean; models: string[]; error: string }
  settings: Settings
  encoder: 'nvenc' | 'x264'
  queue: number
  worker: boolean
}
