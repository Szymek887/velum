/** Typy odpowiedzi backendu (``backend/app/api``); nazwy pól jak w JSON. */

export type Role = 'operator' | 'redaktor' | 'admin' | 'iod'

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
export type TrackCategory = 'twarz' | 'tablica' | 'tekst' | 'recznie'
export type TrackSource = 'auto' | 'redaktor'
export type NextStep = 'change_password' | 'setup_totp' | 'totp'

export interface Me {
  id: number
  login: string
  role: Role
}

export interface ResultInfo {
  filename: string
  size_bytes: number
  /** Napisy SRT i transkrypcja TXT (gdy wynik ma odczytaną mowę). */
  has_subtitles?: boolean
}

export interface Job {
  id: string
  batch_id: string | null
  type: string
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
  result: ResultInfo | null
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

export interface BatchOut {
  batch_id: string | null
  results: { upload_id: string; job_id: string | null; error: string | null }[]
}

export interface MediaInfo {
  container: 'mp4' | 'mov' | 'mp3'
  video_codec: 'h264' | 'h265' | 'brak'
  audio_codec: 'aac' | 'mp3' | null
  width: number | null
  height: number | null
  rotation: number
  fps: [number, number] | null
  frame_count: number | null
  duration_s: number
  bit_depth: number | null
}

export interface UploadCreated {
  id: string
  chunk_bytes: number
  received: number
}

export interface UploadStatus {
  id: string
  filename: string
  size: number
  received: number
  complete: boolean
  media: MediaInfo | null
}

export interface Reporter {
  id: number
  name: string
  has_voice: boolean
}

export interface UserOut {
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

export interface Retention {
  default_retention_s: number
  max_retention_s: number
  min_retention_s: number
  limit_retention_s: number
}

export interface AuditEntry {
  id: number
  user_id: number | null
  action: string
  object_type: string | null
  object_id: string | null
  details: Record<string, unknown>
  ip: string | null
  created_at: string
}

/** Ramka: ``[klatka, x, y, szerokość, wysokość]`` w pikselach zdekodowanej klatki. */
export type FrameBox = [number, number, number, number, number]

export interface TrackOut {
  id: number
  category: TrackCategory
  confidence: number
  is_reporter: boolean
  needs_review: boolean
  enabled: boolean
  source: TrackSource
  frames: FrameBox[]
}

export interface Word {
  text: string
  start_ms: number
  end_ms: number
  is_pii: boolean
  pii_type: string | null
  redacted: boolean
}

export interface SegmentOut {
  id: number
  speaker: string
  is_reporter: boolean
  start_ms: number
  end_ms: number
  words: Word[]
}

export interface Analysis {
  media: MediaInfo
  tracks: TrackOut[]
  segments: SegmentOut[]
}

export interface Rect {
  x: number
  y: number
  w: number
  h: number
}

export interface ManualTrackCreate {
  start_frame: number
  end_frame: number
  box: Rect
  /** Druga klatka kluczowa: maska przesuwa się liniowo od ``box`` do ``end_box``. */
  end_box: Rect | null
}
