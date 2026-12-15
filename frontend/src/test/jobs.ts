import type { Job } from '../api/types'

/** Zadanie do testów z rozsądnymi wartościami domyślnymi. */
export function makeJob(patch: Partial<Job> = {}): Job {
  return {
    id: 'job-1',
    batch_id: null,
    type: 'plik',
    source: 'wywiad_rynek_0312.mp4',
    status: 'do_przegladu',
    container: 'mp4',
    video_codec: 'h264',
    audio_codec: 'aac',
    width: 1920,
    height: 1080,
    duration_s: 252,
    categories: ['twarze', 'tekst', 'glos'],
    text_strict_mode: false,
    language: 'auto',
    reporter_ids: [],
    mask_style: 'wypelnienie',
    audio_redaction: 'bip',
    retention_s: 259200,
    progress: 1,
    eta_s: null,
    error: null,
    created_at: '2026-12-09T13:05:00Z',
    analyzed_at: '2026-12-09T13:09:00Z',
    approved_at: null,
    expires_at: null,
    result: null,
    ...patch,
  }
}
