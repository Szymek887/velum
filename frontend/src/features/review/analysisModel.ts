/** Wyniki analizy przygotowane do widoku przeglądu: etykiety, przedziały czasu, wycięcia. */

import type { Analysis, FrameBox, SegmentOut, TrackCategory, TrackOut } from '../../api/types'
import { TRACK_CATEGORY } from '../../teksty'

export interface Span {
  start: number
  end: number
}

export interface TrackView {
  track: TrackOut
  label: string
  byFrame: Map<number, FrameBox>
  /** Przedziały obecności w sekundach; przerwa dłuższa niż 0,5 s dzieli przedział. */
  spans: Span[]
}

export interface SegmentView {
  segment: SegmentOut
  speakerLabel: string
}

export interface ReviewModel {
  fps: number
  /** Liczba klatek; ostatnia ma numer ``frameCount - 1``. */
  frameCount: number
  width: number
  height: number
  rotation: number
  duration: number
  hasVideo: boolean
  tracks: TrackView[]
  segments: SegmentView[]
  /** Wycięte fragmenty dźwięku w sekundach (bip albo cisza). */
  cuts: Span[]
}

export const analysisKey = (jobId: string) => ['analysis', jobId] as const

export const CATEGORY_ORDER: TrackCategory[] = ['twarz', 'tablica', 'tekst', 'recznie']

export function categoryColor(category: TrackCategory): string {
  return `var(--c-cat-${category})`
}

export function trackSpans(frames: FrameBox[], fps: number): Span[] {
  const spans: Span[] = []
  const gap = Math.max(1, Math.round(fps / 2))
  let start: number | null = null
  let last = -Infinity
  for (const [frame] of [...frames].sort((a, b) => a[0] - b[0])) {
    if (start === null) start = frame
    else if (frame - last > gap) {
      spans.push({ start: start / fps, end: (last + 1) / fps })
      start = frame
    }
    last = frame
  }
  if (start !== null) spans.push({ start: start / fps, end: (last + 1) / fps })
  return spans
}

/**
 * Fragmenty dźwięku, które render wytnie (M5, ``redacted_spans``): słowa oznaczone ``redacted``
 * u każdego mówcy, także reportera, oraz całe wypowiedzi osób postronnych bez odczytanych słów.
 * Render poszerza wycięcia o margines; podgląd go pomija.
 */
export function cutSpans(segments: SegmentOut[]): Span[] {
  const spans: Span[] = []
  for (const s of segments) {
    if (s.words.length === 0) {
      if (!s.is_reporter && s.end_ms > s.start_ms) spans.push({ start: s.start_ms / 1000, end: s.end_ms / 1000 })
      continue
    }
    for (const w of s.words) {
      if (w.redacted) spans.push({ start: w.start_ms / 1000, end: w.end_ms / 1000 })
    }
  }
  return spans.sort((a, b) => a.start - b.start)
}

export function trackLabels(tracks: TrackOut[]): string[] {
  const counters = new Map<TrackCategory, number>()
  return tracks.map((t) => {
    const n = (counters.get(t.category) ?? 0) + 1
    counters.set(t.category, n)
    return `${TRACK_CATEGORY[t.category]} #${n}`
  })
}

export function speakerLabels(segments: SegmentOut[]): string[] {
  const guests = new Map<string, number>()
  return segments.map((s) => {
    if (s.is_reporter) return 'Reporter'
    if (!guests.has(s.speaker)) guests.set(s.speaker, guests.size + 1)
    return `Osoba ${guests.get(s.speaker)}`
  })
}

export function buildModel(analysis: Analysis): ReviewModel {
  const m = analysis.media
  const fps = m.fps ? m.fps[0] / m.fps[1] : 25
  const labels = trackLabels(analysis.tracks)
  const speakers = speakerLabels(analysis.segments)
  return {
    fps,
    frameCount: m.frame_count ?? Math.round(m.duration_s * fps),
    width: m.width ?? 0,
    height: m.height ?? 0,
    rotation: m.rotation ?? 0,
    duration: m.duration_s,
    hasVideo: m.video_codec !== 'brak' && Boolean(m.width && m.height),
    tracks: analysis.tracks.map((track, i) => ({
      track,
      label: labels[i],
      byFrame: new Map(track.frames.map((box) => [box[0], box])),
      spans: trackSpans(track.frames, fps),
    })),
    segments: analysis.segments.map((segment, i) => ({ segment, speakerLabel: speakers[i] })),
    cuts: cutSpans(analysis.segments),
  }
}

export function isCut(cuts: Span[], seconds: number): boolean {
  return cuts.some((c) => seconds >= c.start && seconds < c.end)
}
