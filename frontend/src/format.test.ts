import { describe, expect, it } from 'vitest'
import {
  formatDateTime,
  formatDuration,
  formatRetention,
  formatSize,
  formatTimecode,
  parseTimecode,
  warsawDayStart,
  plural,
} from './format'

describe('format', () => {
  it('formats durations like a clock', () => {
    expect(formatDuration(3725)).toBe('1:02:05')
    expect(formatDuration(65)).toBe('1:05')
    expect(formatDuration(0)).toBe('0:00')
  })

  it('formats sizes in decimal units with a Polish comma', () => {
    expect(formatSize(1_500_000_000)).toBe('1,5 GB')
    expect(formatSize(820_000)).toBe('820 kB')
    expect(formatSize(999)).toBe('999 B')
    expect(formatSize(12_340_000)).toBe('12,3 MB')
  })

  it('formats dates in Polish, Warsaw time', () => {
    expect(formatDateTime('2026-12-09T13:05:00Z')).toBe('9 grudnia 2026, 14:05')
  })

  it('formats timecodes with frames', () => {
    expect(formatTimecode(252_333, [25, 1])).toBe('00:04:12:08')
    expect(formatTimecode(252_333)).toBe('00:04:12')
    expect(formatTimecode(1_001, [30000, 1001])).toBe('00:00:01:00')
  })

  it('declines Polish plurals', () => {
    const days = ['dzień', 'dni', 'dni'] as const
    expect(plural(1, days)).toBe('1 dzień')
    expect(plural(3, days)).toBe('3 dni')
    expect(plural(12, ['obiekt', 'obiekty', 'obiektów'])).toBe('12 obiektów')
    expect(plural(22, ['obiekt', 'obiekty', 'obiektów'])).toBe('22 obiekty')
  })

  it('formats retention in days or hours', () => {
    expect(formatRetention(3 * 86400)).toBe('3 dni')
    expect(formatRetention(86400)).toBe('1 dzień')
    expect(formatRetention(36 * 3600)).toBe('36 godzin')
    expect(formatRetention(3600)).toBe('1 godzina')
    expect(formatRetention(5)).toBe('5 sekund')
    expect(formatRetention(120)).toBe('2 minuty')
  })
})

describe('parseTimecode', () => {
  it('reads timecodes written by formatTimecode', () => {
    expect(parseTimecode('00:04:12:08', [25, 1])).toBe(252_320)
    expect(parseTimecode(' 0:00:02:00 ', [25, 1])).toBe(2000)
    expect(parseTimecode('00:00:03', [25, 1])).toBe(3000)
  })

  it('rejects malformed input and frames past the second', () => {
    expect(parseTimecode('2 s', [25, 1])).toBeNull()
    expect(parseTimecode('00:00:61:00', [25, 1])).toBeNull()
    expect(parseTimecode('00:00:01:25', [25, 1])).toBeNull()
    expect(parseTimecode('00:00:01:05', null)).toBeNull()
  })
})

describe('warsawDayStart', () => {
  it('gives the local midnight in Warsaw with its offset', () => {
    expect(warsawDayStart('2026-12-01')).toBe('2026-12-01T00:00:00+01:00')
    expect(warsawDayStart('2026-07-15')).toBe('2026-07-15T00:00:00+02:00')
    expect(warsawDayStart('2026-12-31', 1)).toBe('2027-01-01T00:00:00+01:00')
    expect(warsawDayStart('2026-03-28', 1)).toBe('2026-03-29T00:00:00+01:00')
    expect(warsawDayStart('2026-03-29', 1)).toBe('2026-03-30T00:00:00+02:00')
  })
})
