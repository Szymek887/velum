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

/**
 * Początek dnia `rrrr-mm-dd` w strefie Europe/Warsaw jako ISO z przesunięciem, przesunięty
 * o `days` dni (np. `1` – koniec dnia jako początek następnego, dla filtrów „do” wyłącznie).
 */
export function warsawDayStart(day: string, days = 0): string {
  const [y, m, d] = day.split('-').map(Number)
  const date = new Date(Date.UTC(y, m - 1, d + days))
  const iso = date.toISOString().slice(0, 10)
  // O północy UTC w Polsce jest 1:00 albo 2:00, a czas zmienia się później w nocy:
  // przesunięcie z tej chwili jest przesunięciem lokalnej północy.
  const offset =
    new Intl.DateTimeFormat('en-US', { timeZone: 'Europe/Warsaw', timeZoneName: 'longOffset' })
      .formatToParts(date)
      .find((part) => part.type === 'timeZoneName')
      ?.value.replace('GMT', '') || '+00:00'
  return `${iso}T00:00:00${offset}`
}

/** Odwrotność `formatTimecode`: `gg:mm:ss:kk` (klatki tylko przy znanym fps) → ms; `null`, gdy zapis jest błędny. */
export function parseTimecode(text: string, fps?: readonly [number, number] | null): number | null {
  const match = /^(\d{1,2}):(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(text.trim())
  if (!match) return null
  const [, h, m, s, f] = match
  if (Number(m) > 59 || Number(s) > 59) return null
  const seconds = Number(h) * 3600 + Number(m) * 60 + Number(s)
  if (f === undefined) return seconds * 1000
  if (!fps) return null
  const rate = fps[0] / fps[1]
  if (Number(f) >= Math.ceil(rate)) return null
  return seconds * 1000 + (Number(f) * 1000) / rate
}

const pluralRules = new Intl.PluralRules('pl-PL')

/** Polska odmiana liczebnika: formy `[1, 2–4, 5+]`, np. `['dzień', 'dni', 'dni']`. */
export function plural(count: number, forms: readonly [string, string, string]): string {
  const category = pluralRules.select(count)
  const form = category === 'one' ? forms[0] : category === 'few' ? forms[1] : forms[2]
  return `${count} ${form}`
}

const SPANS: ReadonlyArray<[number, readonly [string, string, string]]> = [
  [86400, ['dzień', 'dni', 'dni']],
  [3600, ['godzina', 'godziny', 'godzin']],
  [60, ['minuta', 'minuty', 'minut']],
  [1, ['sekunda', 'sekundy', 'sekund']],
]

/** Okres w największej jednostce, która dzieli go bez reszty: `3 dni`, `36 godzin`, `5 sekund`. */
export function formatRetention(seconds: number): string {
  const [unit, forms] = SPANS.find(([size]) => seconds % size === 0) ?? SPANS[3]
  return plural(seconds / unit, forms)
}

/** Przewidywany czas do końca: `zostało ok. 3 min`. */
export function formatEta(seconds: number): string {
  if (seconds < 60) return 'zostało mniej niż minuta'
  const minutes = Math.ceil(seconds / 60)
  if (minutes < 90) return `zostało ok. ${minutes} min`
  return `zostało ok. ${formatDuration(Math.round(seconds / 60) * 60).replace(/:00$/, '')} h`
}
