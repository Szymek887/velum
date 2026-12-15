import type { Track, TrackCategory } from '../../api/types'

export const CATEGORY_NAME: Record<TrackCategory, string> = {
  twarz: 'Twarz',
  tablica: 'Tablica',
  tekst: 'Tekst',
  recznie: 'Ręczna maska',
}

export function trackName(track: Pick<Track, 'category' | 'label'>): string {
  return `${CATEGORY_NAME[track.category]} ${track.label}`
}

/** Mówca: reporter albo kolejny rozmówca w kolejności pojawienia się. */
export function speakerNames(segments: { speaker: string; is_reporter: boolean }[]): Map<string, string> {
  const names = new Map<string, string>()
  let next = 1
  for (const segment of segments) {
    if (names.has(segment.speaker)) continue
    names.set(segment.speaker, segment.is_reporter ? 'Reporter' : `Rozmówca ${next++}`)
  }
  return names
}

/** Oznaczenia obiektu podawane tekstem, nie tylko kolorem (WCAG 1.4.1). */
export function trackFlags(track: Track): string[] {
  const flags: string[] = []
  if (track.is_reporter) flags.push('reporter')
  if (track.needs_review) flags.push('do sprawdzenia')
  if (track.tracking === 'w_toku') flags.push('śledzenie w toku')
  if (track.tracking === 'blad') flags.push('błąd śledzenia')
  return flags
}

/** Język segmentu mowy (WF-18) przy nazwie mówcy. */
export const LANGUAGE_LABEL: Record<'pl' | 'en', string> = { pl: 'polski', en: 'angielski' }
