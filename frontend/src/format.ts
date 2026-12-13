/** Formatowanie liczb, czasów i dat po polsku, w strefie Europe/Warsaw (NF-17). */

const pad = (n: number) => String(n).padStart(2, '0')

export function formatDuration(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = s % 60
  return h > 0 ? `${h}:${pad(m)}:${pad(sec)}` : `${m}:${pad(sec)}`
}

export function formatTimecode(seconds: number): string {
  const tenths = Math.floor(Math.max(0, seconds) * 10 + 1e-6)
  return `${formatDuration(Math.floor(tenths / 10))},${tenths % 10}`
}

export function formatEta(seconds: number | null): string {
  if (seconds === null) return ''
  if (seconds < 60) return 'mniej niż minuta'
  const minutes = Math.round(seconds / 60)
  if (minutes < 60) return `ok. ${minutes} min`
  return `ok. ${Math.floor(minutes / 60)} h ${minutes % 60} min`
}

const number1 = new Intl.NumberFormat('pl-PL', { minimumFractionDigits: 1, maximumFractionDigits: 1 })

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  const units = ['KB', 'MB', 'GB', 'TB']
  let value = bytes / 1024
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit += 1
  }
  return `${number1.format(value)} ${units[unit]}`
}

const dateTime = new Intl.DateTimeFormat('pl-PL', {
  timeZone: 'Europe/Warsaw',
  day: 'numeric',
  month: '2-digit',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
})

export function formatDateTime(iso: string): string {
  return dateTime.format(new Date(iso))
}

/** Okres retencji w czytelnej postaci, np. „7 d”, „12 h”, „30 s”. */
export function formatPeriod(seconds: number): string {
  if (seconds % 86400 === 0) return `${seconds / 86400} d`
  if (seconds % 3600 === 0) return `${seconds / 3600} h`
  if (seconds % 60 === 0) return `${seconds / 60} min`
  return `${seconds} s`
}

/** Odmiana liczebnika: 1 plik, 2–4 pliki (poza 12–14), 5 plików. */
export function plural(n: number, one: string, few: string, many: string): string {
  if (n === 1) return one
  const last = n % 10
  const lastTwo = n % 100
  return last >= 2 && last <= 4 && (lastTwo < 12 || lastTwo > 14) ? few : many
}

export const PERIOD_UNITS = [
  { value: 86400, label: 'dni' },
  { value: 3600, label: 'godziny' },
  { value: 60, label: 'minuty' },
  { value: 1, label: 'sekundy' },
] as const

/** Największa jednostka, która dzieli okres bez reszty: 7 dni zamiast 604800 s. */
export function splitPeriod(seconds: number): { amount: number; unit: number } {
  const unit = PERIOD_UNITS.find((u) => seconds % u.value === 0)?.value ?? 1
  return { amount: seconds / unit, unit }
}
