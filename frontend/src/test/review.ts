import { http, HttpResponse } from 'msw'
import type { Boxes, Review } from '../api/types'
import { makeJob } from './jobs'
import { server } from './server'

export const JOB_ID = 'j1'

/** Materiał 10 s, 25 kl./s: twarz, reporter, tablica do sprawdzenia, ręczna maska w śledzeniu. */
export function makeReview(patch: Partial<Review> = {}): Review {
  return {
    job: makeJob({ id: JOB_ID }),
    media: {
      container: 'mp4',
      video_codec: 'h264',
      fps: [25, 1],
      frame_count: 250,
      width: 1920,
      height: 1080,
      rotation: 0,
      duration_ms: 10000,
    },
    tracks: [
      { id: 1, category: 'twarz', label: 1, source: 'auto', enabled: true, is_reporter: false, needs_review: false, confidence: 0.92, first_frame: 0, last_frame: 99, tracking: null },
      { id: 2, category: 'twarz', label: 2, source: 'auto', enabled: false, is_reporter: true, needs_review: false, confidence: 0.88, first_frame: 50, last_frame: 249, tracking: null },
      { id: 3, category: 'tablica', label: 1, source: 'auto', enabled: true, is_reporter: false, needs_review: true, confidence: 0.41, first_frame: 100, last_frame: 150, tracking: null },
      { id: 4, category: 'recznie', label: 1, source: 'redaktor', enabled: true, is_reporter: false, needs_review: false, confidence: 1, first_frame: 120, last_frame: 120, tracking: 'w_toku' },
    ],
    segments: [
      {
        id: 10,
        speaker: 'S1',
        is_reporter: true,
        start_ms: 0,
        end_ms: 4000,
        language: 'pl',
        words: [
          { index: 0, text: 'Dzień', start_ms: 100, end_ms: 400, is_pii: false, pii_type: null, redacted: false, edited: false },
          { index: 1, text: 'dobry', start_ms: 400, end_ms: 700, is_pii: false, pii_type: null, redacted: false, edited: false },
        ],
      },
      {
        id: 11,
        speaker: 'S2',
        is_reporter: false,
        start_ms: 4000,
        end_ms: 9000,
        language: 'en',
        words: [
          { index: 0, text: 'nazywam', start_ms: 4100, end_ms: 4500, is_pii: false, pii_type: null, redacted: false, edited: false },
          { index: 1, text: 'się', start_ms: 4500, end_ms: 4700, is_pii: false, pii_type: null, redacted: false, edited: false },
          { index: 2, text: 'Kowalski', start_ms: 4700, end_ms: 5200, is_pii: true, pii_type: 'nazwisko', redacted: true, edited: false },
          { index: 3, text: 'Marek', start_ms: 5200, end_ms: 5600, is_pii: false, pii_type: null, redacted: true, edited: true },
        ],
      },
    ],
    preview: { original: true, result_version: 0, version: 0, audio_processed: true, error: null },
    can_edit: true,
    corrections: 0,
    ...patch,
  }
}

export const FRAME_TIMES = Array.from({ length: 250 }, (_, i) => i * 40)

/** API przeglądu z ramkami: w klatce 0 twarz 1 i reporter. */
export function reviewApi(review: Review = makeReview()) {
  const state = { review, boxRequests: [] as string[] }
  server.use(
    http.get(`/api/jobs/${JOB_ID}/review`, () => HttpResponse.json(state.review)),
    http.get(`/api/jobs/${JOB_ID}/frames`, () => HttpResponse.json(FRAME_TIMES)),
    http.get(`/api/jobs/${JOB_ID}/boxes`, ({ request }) => {
      const url = new URL(request.url)
      state.boxRequests.push(`${url.searchParams.get('from_frame')}-${url.searchParams.get('to_frame')}`)
      const body: Boxes = {
        tracks: {
          '1': [
            [0, 400, 200, 200, 200],
            [1, 404, 200, 200, 200],
          ],
          '2': [[0, 1200, 300, 180, 220]],
        },
      }
      return HttpResponse.json(body)
    }),
  )
  return state
}
