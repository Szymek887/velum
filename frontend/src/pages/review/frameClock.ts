/**
 * Czas odtwarzacza ↔ numer klatki. Numery klatek to kolejność dekodowania oryginału, a podgląd
 * ma te same klatki; czasy klatek podglądu (`GET /frames`, ms od pierwszej klatki) obsługują
 * zmienną liczbę klatek na sekundę. Bez nich – stała liczba klatek z metadanych.
 */

export interface Clock {
  times?: readonly number[] | null
  fps?: readonly [number, number] | null
}

/** Odtwarzacz zatrzymuje się czasem tuż przed czasem klatki (zaokrąglenia), stąd tolerancja. */
const TOLERANCE_MS = 0.5

export function frameAt(ms: number, clock: Clock): number {
  const { times, fps } = clock
  if (times && times.length) {
    let low = 0
    let high = times.length - 1
    while (low < high) {
      const mid = Math.ceil((low + high) / 2)
      if (times[mid] <= ms + TOLERANCE_MS) low = mid
      else high = mid - 1
    }
    return low
  }
  if (fps) return Math.max(0, Math.floor((ms * fps[0]) / (fps[1] * 1000) + 1e-6))
  return 0
}

export function timeOfFrame(frame: number, clock: Clock): number {
  const { times, fps } = clock
  if (times && times.length) return times[Math.max(0, Math.min(frame, times.length - 1))]
  if (fps) return (frame * fps[1] * 1000) / fps[0]
  return 0
}

/** Ostatnia klatka materiału. */
export function lastFrame(clock: Clock, frameCount: number | null): number {
  if (clock.times && clock.times.length) return clock.times.length - 1
  return Math.max(0, (frameCount ?? 1) - 1)
}
