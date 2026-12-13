/** Przykładowa analiza do testów widoku przeglądu (10 s, 25 kl./s, 1280×720). */

import type { Analysis, FrameBox, Job } from '../../api/types'

function frames(from: number, to: number, box: [number, number, number, number], step = 1): FrameBox[] {
  const out: FrameBox[] = []
  for (let f = from; f <= to; f += step) out.push([f, ...box])
  return out
}

const word = (text: string, start_ms: number, end_ms: number, is_pii = false, redacted = false) => ({
  text,
  start_ms,
  end_ms,
  is_pii,
  pii_type: is_pii ? 'nazwisko' : null,
  redacted,
})

export const ANALYSIS: Analysis = {
  media: {
    container: 'mp4',
    video_codec: 'h264',
    audio_codec: 'aac',
    width: 1280,
    height: 720,
    rotation: 0,
    fps: [25, 1],
    frame_count: 250,
    duration_s: 10,
    bit_depth: 8,
  },
  tracks: [
    {
      id: 11,
      category: 'twarz',
      confidence: 0.94,
      is_reporter: false,
      needs_review: false,
      enabled: true,
      source: 'auto',
      frames: frames(1, 100, [300, 160, 120, 140]),
    },
    {
      id: 12,
      category: 'twarz',
      confidence: 0.41,
      is_reporter: false,
      needs_review: true,
      enabled: true,
      source: 'auto',
      frames: frames(120, 200, [800, 200, 100, 120]),
    },
    {
      id: 13,
      category: 'tekst',
      confidence: 0.88,
      is_reporter: false,
      needs_review: false,
      enabled: false,
      source: 'auto',
      frames: frames(0, 50, [100, 600, 300, 40]),
    },
    {
      id: 14,
      category: 'tablica',
      confidence: 0.9,
      is_reporter: false,
      needs_review: false,
      enabled: true,
      source: 'auto',
      frames: frames(150, 249, [500, 500, 160, 40]),
    },
  ],
  segments: [
    {
      id: 21,
      speaker: 'S0',
      is_reporter: true,
      start_ms: 0,
      end_ms: 2000,
      words: [word('Dzień', 0, 400), word('dobry', 400, 900)],
    },
    {
      id: 22,
      speaker: 'S1',
      is_reporter: false,
      start_ms: 2000,
      end_ms: 5000,
      words: [word('Nazywam', 2000, 2500), word('się', 2500, 2800), word('Kowalski', 2800, 3400, true, true)],
    },
    {
      id: 23,
      speaker: 'S0',
      is_reporter: true,
      start_ms: 5000,
      end_ms: 6000,
      words: [word('Dziękuję', 5000, 5800)],
    },
    {
      id: 24,
      speaker: 'S1',
      is_reporter: false,
      start_ms: 6500,
      end_ms: 8000,
      words: [],
    },
  ],
}

export function reviewJob(overrides: Partial<Job> = {}): Job {
  return {
    id: 'j1',
    batch_id: null,
    type: 'plik',
    source: 'wywiad_rynek.mp4',
    status: 'do_przegladu',
    container: 'mp4',
    video_codec: 'h264',
    audio_codec: 'aac',
    width: 1280,
    height: 720,
    duration_s: 10,
    categories: ['twarze', 'tekst', 'glos'],
    text_strict_mode: false,
    language: 'pl',
    reporter_ids: [1],
    mask_style: 'wypelnienie',
    audio_redaction: 'bip',
    retention_s: 604800,
    progress: 1,
    eta_s: null,
    error: null,
    created_at: '2026-12-13T10:00:00Z',
    analyzed_at: '2026-12-13T10:05:00Z',
    approved_at: null,
    expires_at: null,
    result: null,
    ...overrides,
  }
}
