import { describe, expect, it } from 'vitest'
import type { SegmentOut } from '../../api/types'
import { buildModel, cutSpans, isCut, speakerLabels, trackLabels, trackSpans } from './analysisModel'
import { ANALYSIS } from './fixtures'

const seg = (overrides: Partial<SegmentOut>): SegmentOut => ({
  id: 1,
  speaker: 'S1',
  is_reporter: false,
  start_ms: 0,
  end_ms: 1000,
  words: [],
  ...overrides,
})

describe('analysisModel', () => {
  it('splits presence into spans on gaps longer than half a second', () => {
    const frames = [0, 1, 2, 10, 11, 30].map((f) => [f, 0, 0, 10, 10] as [number, number, number, number, number])
    expect(trackSpans(frames, 10)).toEqual([
      { start: 0, end: 0.3 },
      { start: 1, end: 1.2 },
      { start: 3, end: 3.1 },
    ])
  })

  it('numbers objects per category', () => {
    expect(trackLabels(ANALYSIS.tracks)).toEqual(['Twarz #1', 'Twarz #2', 'Tekst #1', 'Tablica #1'])
  })

  it('labels the reporter and numbers other speakers', () => {
    const labels = speakerLabels([
      seg({ speaker: 'S0', is_reporter: true }),
      seg({ speaker: 'S1' }),
      seg({ speaker: 'S2' }),
      seg({ speaker: 'S1' }),
    ])
    expect(labels).toEqual(['Reporter', 'Osoba 1', 'Osoba 2', 'Osoba 1'])
  })

  it('cuts redacted words of any speaker and wordless guest segments, not a wordless reporter', () => {
    const word = { text: 'x', is_pii: true, pii_type: null }
    const cuts = cutSpans([
      seg({ is_reporter: true, start_ms: 0, end_ms: 800, words: [{ ...word, start_ms: 100, end_ms: 500, redacted: true }] }),
      seg({ is_reporter: true, start_ms: 900, end_ms: 1000, words: [] }),
      seg({ start_ms: 1000, end_ms: 3000, words: [{ ...word, start_ms: 1200, end_ms: 1500, redacted: true }, { ...word, start_ms: 1500, end_ms: 1800, redacted: false }] }),
      seg({ start_ms: 4000, end_ms: 4500, words: [] }),
    ])
    expect(cuts).toEqual([
      { start: 0.1, end: 0.5 },
      { start: 1.2, end: 1.5 },
      { start: 4, end: 4.5 },
    ])
    expect(isCut(cuts, 1.3)).toBe(true)
    expect(isCut(cuts, 1.5)).toBe(false)
  })

  it('builds the review model from the API response', () => {
    const model = buildModel(ANALYSIS)
    expect(model.fps).toBe(25)
    expect(model.hasVideo).toBe(true)
    expect(model.tracks[0].byFrame.get(1)).toEqual([1, 300, 160, 120, 140])
    expect(model.segments.map((s) => s.speakerLabel)).toEqual(['Reporter', 'Osoba 1', 'Reporter', 'Osoba 1'])
  })
})
