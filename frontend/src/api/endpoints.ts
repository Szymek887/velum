import { apiFetch } from './client'
import type {
  Analysis,
  AuditEntry,
  BatchOut,
  CreatedUser,
  Job,
  JobCreate,
  JobStatus,
  ManualTrackCreate,
  Me,
  MediaInfo,
  NextStep,
  Page,
  Reporter,
  Retention,
  Role,
  SegmentOut,
  TrackOut,
  UploadCreated,
  UploadStatus,
  UserOut,
} from './types'

const step = { method: 'POST', expectUnauthorized: true } as const

export const auth = {
  me: () => apiFetch<Me>('/api/auth/me', { expectUnauthorized: true }),
  login: (login: string, password: string) =>
    apiFetch<{ next: NextStep }>('/api/auth/login', { ...step, json: { login, password } }),
  totp: (code: string) => apiFetch<{ login: string; role: Role }>('/api/auth/totp', { ...step, json: { code } }),
  changePassword: (current_password: string, new_password: string) =>
    apiFetch<{ next: NextStep }>('/api/auth/password', {
      ...step,
      json: { current_password, new_password },
    }),
  totpSetup: () =>
    apiFetch<{ secret: string; otpauth_uri: string }>('/api/auth/totp/setup', { ...step }),
  totpConfirm: (code: string) =>
    apiFetch<{ login: string; role: Role }>('/api/auth/totp/confirm', { ...step, json: { code } }),
  logout: () => apiFetch<void>('/api/auth/logout', { method: 'POST', expectUnauthorized: true }),
}

export interface JobFilter {
  status?: JobStatus
  batch_id?: string
  limit?: number
  offset?: number
}

function query(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined) search.set(key, String(value))
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}

export const jobs = {
  list: (filter: JobFilter = {}) => apiFetch<Page<Job>>(`/api/jobs${query({ ...filter })}`),
  get: (id: string) => apiFetch<Job>(`/api/jobs/${id}`),
  create: (body: JobCreate) => apiFetch<BatchOut>('/api/jobs', { method: 'POST', json: body }),
  approve: (id: string) => apiFetch<Job>(`/api/jobs/${id}/approve`, { method: 'POST' }),
  reject: (id: string) => apiFetch<Job>(`/api/jobs/${id}/reject`, { method: 'POST' }),
  resultUrl: (id: string) => `/api/jobs/${id}/result`,
  subtitlesUrl: (id: string, format: 'srt' | 'txt') => `/api/jobs/${id}/result/subtitles?format=${format}`,
  deleteResult: (id: string) => apiFetch<void>(`/api/jobs/${id}/result`, { method: 'DELETE' }),
}

export const review = {
  analysis: (id: string) => apiFetch<Analysis>(`/api/jobs/${id}/analysis`),
  originalUrl: (id: string) => `/api/jobs/${id}/original`,
  setTrack: (id: string, trackId: number, enabled: boolean) =>
    apiFetch<TrackOut>(`/api/jobs/${id}/tracks/${trackId}`, { method: 'PATCH', json: { enabled } }),
  addTrack: (id: string, body: ManualTrackCreate) =>
    apiFetch<TrackOut>(`/api/jobs/${id}/tracks`, { method: 'POST', json: body }),
  deleteTrack: (id: string, trackId: number) =>
    apiFetch<void>(`/api/jobs/${id}/tracks/${trackId}`, { method: 'DELETE' }),
  setWord: (id: string, segmentId: number, index: number, redacted: boolean) =>
    apiFetch<SegmentOut>(`/api/jobs/${id}/segments/${segmentId}/words/${index}`, {
      method: 'PATCH',
      json: { redacted },
    }),
  setSpeaker: (id: string, segmentId: number, is_reporter: boolean) =>
    apiFetch<SegmentOut>(`/api/jobs/${id}/segments/${segmentId}`, {
      method: 'PATCH',
      json: { is_reporter },
    }),
}

export const uploads = {
  create: (filename: string, size: number) =>
    apiFetch<UploadCreated>('/api/uploads', { method: 'POST', json: { filename, size } }),
  get: (id: string) => apiFetch<UploadStatus>(`/api/uploads/${id}`),
  put: (id: string, offset: number, chunk: Blob, signal?: AbortSignal) =>
    apiFetch<{ received: number }>(`/api/uploads/${id}`, {
      method: 'PUT',
      body: chunk,
      headers: { 'upload-offset': String(offset), 'content-type': 'application/octet-stream' },
      signal,
    }),
  complete: (id: string) =>
    apiFetch<{ media: MediaInfo }>(`/api/uploads/${id}/complete`, { method: 'POST' }),
  remove: (id: string) => apiFetch<void>(`/api/uploads/${id}`, { method: 'DELETE' }),
}

export const reporters = {
  list: () => apiFetch<Reporter[]>('/api/reporters'),
  create: (name: string, photos: string[], voice?: string) =>
    apiFetch<Reporter>('/api/reporters', { method: 'POST', json: { name, photos, ...(voice ? { voice } : {}) } }),
  setVoice: (id: number, voice: string) =>
    apiFetch<Reporter>(`/api/reporters/${id}/voice`, { method: 'PUT', json: { voice } }),
  remove: (id: number) => apiFetch<void>(`/api/reporters/${id}`, { method: 'DELETE' }),
}

export const users = {
  list: () => apiFetch<UserOut[]>('/api/users'),
  create: (login: string, role: Role) =>
    apiFetch<CreatedUser>('/api/users', { method: 'POST', json: { login, role } }),
  update: (id: number, changes: { role?: Role; active?: boolean }) =>
    apiFetch<UserOut>(`/api/users/${id}`, { method: 'PATCH', json: changes }),
  resetTotp: (id: number) => apiFetch<UserOut>(`/api/users/${id}/reset-2fa`, { method: 'POST' }),
  resetPassword: (id: number) =>
    apiFetch<{ temporary_password: string }>(`/api/users/${id}/reset-password`, { method: 'POST' }),
}

export const settings = {
  retention: () => apiFetch<Retention>('/api/settings/retention'),
  setRetention: (default_retention_s: number, max_retention_s: number) =>
    apiFetch<Retention>('/api/settings/retention', {
      method: 'PUT',
      json: { default_retention_s, max_retention_s },
    }),
}

export interface AuditFilter {
  action?: string
  user_id?: number
  limit?: number
  offset?: number
}

export const audit = {
  list: (filter: AuditFilter = {}) => apiFetch<Page<AuditEntry>>(`/api/audit${query({ ...filter })}`),
}
