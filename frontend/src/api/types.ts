/** Kształty odpowiedzi API backendu (`backend/app/api`). */

export type Role = 'operator' | 'redaktor' | 'admin' | 'iod'

export interface Me {
  id: number
  login: string
  role: Role
}

export type NextStep = 'change_password' | 'setup_totp' | 'totp'

export type JobStatus =
  | 'w_kolejce'
  | 'analiza'
  | 'do_przegladu'
  | 'zatwierdzone'
  | 'odrzucone'
  | 'eksport'
  | 'gotowe'
  | 'blad'
  | 'wygasle'

export type Category = 'twarze' | 'tekst' | 'glos'
export type Language = 'pl' | 'en' | 'auto'
export type MaskStyle = 'wypelnienie' | 'pikselizacja'
export type AudioRedaction = 'bip' | 'cisza'

export interface ResultFile {
  filename: string
  size_bytes: number
  /** Napisy SRT i transkrypcja TXT wyniku (WF-22, M5); brak, gdy zadanie nie obejmowało mowy. */
  has_subtitles: boolean
}

export interface Job {
  id: string
  batch_id: string | null
  type: 'plik' | 'transmisja'
  source: string
  status: JobStatus
  container: string | null
  video_codec: string | null
  audio_codec: string | null
  width: number | null
  height: number | null
  duration_s: number | null
  categories: Category[]
  text_strict_mode: boolean
  language: Language
  reporter_ids: number[]
  mask_style: MaskStyle
  audio_redaction: AudioRedaction
  retention_s: number
  progress: number
  eta_s: number | null
  error: string | null
  created_at: string
  analyzed_at: string | null
  approved_at: string | null
  expires_at: string | null
  result: ResultFile | null
}

export interface Page<T> {
  items: T[]
  total: number
}

export interface JobCreate {
  upload_ids: string[]
  categories: Category[]
  text_strict_mode: boolean
  language: Language
  reporter_ids: number[]
  retention_s: number | null
  mask_style: MaskStyle
  audio_redaction: AudioRedaction
}

export interface FileResult {
  upload_id: string
  job_id: string | null
  error: string | null
}

export interface BatchOut {
  batch_id: string | null
  results: FileResult[]
}

export interface UploadStatus {
  id: string
  filename: string
  size: number
  received: number
  complete: boolean
  media: Record<string, unknown> | null
}

export interface Reporter {
  id: number
  name: string
  has_voice: boolean
  photo_count: number
  created_at: string
}

export interface AuditPage {
  items: AuditEntry[]
  total: number
}

export interface Retention {
  default_retention_s: number
  max_retention_s: number
  min_retention_s: number
  limit_retention_s: number
}

export interface UserAccount {
  id: number
  login: string
  role: Role
  active: boolean
  totp_confirmed: boolean
  locked_until: string | null
}

export interface CreatedUser {
  id: number
  login: string
  role: Role
  temporary_password: string
}

export interface AuditEntry {
  id: number
  user_id: number | null
  user_login: string | null
  action: string
  object_type: string | null
  object_id: string | null
  details: Record<string, unknown>
  ip: string | null
  created_at: string
}

// --- Przegląd (WF-24, WF-25) ---------------------------------------------------------

export type TrackCategory = 'twarz' | 'tablica' | 'tekst' | 'recznie'
export type TrackSource = 'auto' | 'redaktor'
export type TrackingState = 'w_toku' | 'gotowe' | 'blad'

export interface Track {
  id: number
  category: TrackCategory
  label: number
  source: TrackSource
  enabled: boolean
  is_reporter: boolean
  needs_review: boolean
  confidence: number
  first_frame: number | null
  last_frame: number | null
  tracking: TrackingState | null
}

export interface Word {
  index: number
  text: string
  start_ms: number
  end_ms: number
  is_pii: boolean
  pii_type: string | null
  redacted: boolean
  edited: boolean
}

export interface Segment {
  id: number
  speaker: string
  is_reporter: boolean
  start_ms: number
  end_ms: number
  /** Język segmentu rozpoznany w analizie (WF-18); `null` dla analiz sprzed M5. */
  language: 'pl' | 'en' | null
  words: Word[]
}

export interface Media {
  container: string
  video_codec: string
  fps: [number, number] | null
  frame_count: number | null
  width: number | null
  height: number | null
  rotation: number
  duration_ms: number
}

export interface Preview {
  original: boolean
  result_version: number | null
  version: number
  audio_processed: boolean
  error: string | null
}

export interface Review {
  job: Job
  media: Media
  tracks: Track[]
  segments: Segment[]
  preview: Preview
  can_edit: boolean
  corrections: number
}

/** Ramka: `[klatka, x, y, w, h]` w pikselach oryginału. */
export type BoxRow = [number, number, number, number, number]

export interface Boxes {
  tracks: Record<string, BoxRow[]>
}
