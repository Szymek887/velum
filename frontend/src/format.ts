/** Formatowanie liczb, dat i czasów po polsku (NF-17). */

/** Strefa redakcji; czasy z serwera są w UTC. */
const ZONE = 'Europe/Warsaw'

const dateFormat = new Intl.DateTimeFormat('pl-PL', {
  day: 'numeric',
  month: 'long',
  year: 'numeric',
  timeZone: ZONE,
})
const timeFormat = new Intl.DateTimeFormat('pl-PL', {
  hour: '2-digit',
  minute: '2-digit',
  timeZone: ZONE,
})
const oneDecimal = new Intl.NumberFormat('pl-PL', { maximumFractionDigits: 1 })

const pad = (value: number) => String(value).padStart(2, '0')

/** `3725` → `1:02:05`, `65` → `1:05`. */
export function formatDuration(totalSeconds: number): string {
  const seconds = Math.max(0, Math.round(totalSeconds))
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = seconds % 60
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`
}

/** Jednostki dziesiętne jak w specyfikacji (limit 10 GB): `1,5 GB`. */
export function formatSize(bytes: number): string {
  const units = ['B', 'kB', 'MB', 'GB', 'TB']
  let value = bytes
  let unit = 0
  while (value >= 1000 && unit < units.length - 1) {
    value /= 1000
    unit += 1
  }
  const shown = unit === 0 || value >= 100 ? Math.round(value) : value
  return `${oneDecimal.format(shown)} ${units[unit]}`
}

/** `14:05` w czasie warszawskim. */
export function formatTime(iso: string | Date): string {
  return timeFormat.format(typeof iso === 'string' ? new Date(iso) : iso)
}

/** `9 grudnia 2026, 14:05` w czasie warszawskim. */
export function formatDateTime(iso: string | Date): string {
  const date = typeof iso === 'string' ? new Date(iso) : iso
  return `${dateFormat.format(date)}, ${timeFormat.format(date)}`
}

/**
 * Kod czasowy `GG:MM:SS:KK`; numer klatki w sekundzie z `fps` (licznik i mianownik).
 * Bez `fps` (nagranie audio) – `GG:MM:SS`.
 */
export function formatTimecode(ms: number, fps?: readonly [number, number] | null): string {
  const safe = Math.max(0, ms)
  const whole = Math.floor(safe / 1000)
  const base = `${pad(Math.floor(whole / 3600))}:${pad(Math.floor((whole % 3600) / 60))}:${pad(whole % 60)}`
  if (!fps) return base
  const rate = fps[0] / fps[1]
  // Zaokrąglenie do mikrosekund chroni przed błędem dzielenia (np. 1001 ms przy 29,97 kl./s).
  const frame = Math.floor(Math.round(((safe % 1000) / 1000) * rate * 1000) / 1000)
  return `${base}:${pad(Math.min(frame, Math.ceil(rate) - 1))}`
}

/** Polska odmiana liczebnika: `[1, 2–4, 5+]`, np. `['dzień', 'dni', 'dni']`. */
export function plural(count: number, forms: readonly [string, string, string]): string {
  const ones = count % 10
  const tens = count % 100
  let form = forms[2]
  if (count === 1) form = forms[0]
  else if (ones >= 2 && ones <= 4 && (tens < 12 || tens > 14)) form = forms[1]
  return `${count} ${form}`
}

/** Retencja w dniach, gdy dzieli się bez reszty, w przeciwnym razie w godzinach. */
export function formatRetention(seconds: number): string {
  if (seconds % 86400 === 0) return plural(seconds / 86400, ['dzień', 'dni', 'dni'])
  return plural(Math.round(seconds / 3600), ['godzina', 'godziny', 'godzin'])
}
