import { describe, expect, it } from 'vitest'
import { formatBytes, formatDateTime, formatDuration, formatEta, formatTimecode, plural } from './format'

describe('format', () => {
  it('formats durations as m:ss or h:mm:ss', () => {
    expect(formatDuration(0)).toBe('0:00')
    expect(formatDuration(250)).toBe('4:10')
    expect(formatDuration(3725)).toBe('1:02:05')
  })

  it('formats a timecode with tenths of a second', () => {
    expect(formatTimecode(23.44)).toBe('0:23,4')
    expect(formatTimecode(61.06)).toBe('1:01,0')
  })

  it('gives a rough ETA in Polish', () => {
    expect(formatEta(null)).toBe('')
    expect(formatEta(20)).toBe('mniej niż minuta')
    expect(formatEta(170)).toBe('ok. 3 min')
    expect(formatEta(4000)).toBe('ok. 1 h 7 min')
  })

  it('formats sizes with Polish decimal comma', () => {
    expect(formatBytes(512)).toBe('512 B')
    expect(formatBytes(1536)).toBe('1,5 KB')
    expect(formatBytes(5 * 1024 ** 3)).toBe('5,0 GB')
  })

  it('shows dates in Europe/Warsaw', () => {
    expect(formatDateTime('2026-12-13T11:05:00Z')).toBe('13.12.2026, 12:05')
    expect(formatDateTime('2026-07-01T22:30:00Z')).toBe('2.07.2026, 00:30')
  })

  it('declines Polish numerals', () => {
    const files = (n: number) => `${n} ${plural(n, 'plik', 'pliki', 'plików')}`
    expect([1, 2, 4, 5, 12, 22, 25].map(files)).toEqual([
      '1 plik',
      '2 pliki',
      '4 pliki',
      '5 plików',
      '12 plików',
      '22 pliki',
      '25 plików',
    ])
  })
})
