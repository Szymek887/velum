/** Czytelny opis wpisu dziennika audytu: obiekt i szczegóły (same identyfikatory i flagi). */

import type { AuditEntry } from '../../api/types'
import { ROLE } from '../../teksty'

const OBJECT: Record<string, string> = {
  job: 'zadanie',
  user: 'konto',
  upload: 'wysyłka',
  reporter: 'profil reportera',
  settings: 'ustawienia',
}

const KEY: Record<string, string> = {
  role: 'rola',
  active: 'aktywne',
  password_reset: 'reset hasła',
  photos: 'zdjęcia',
  default_retention_s: 'retencja domyślna (s)',
  max_retention_s: 'retencja maksymalna (s)',
  reason: 'powód',
  track_id: 'ścieżka',
  segment_id: 'segment',
  word: 'słowo nr',
  enabled: 'maska włączona',
  redacted: 'wycięte',
  is_reporter: 'reporter',
  frames: 'klatki',
  code: 'kod',
  size: 'rozmiar (B)',
  stage: 'etap',
  source: 'źródło',
  status_code: 'kod odpowiedzi',
  format: 'format',
  speech_s: 'mowa (s)',
}

/** Identyfikator UUID skrócony do 8 znaków; pełny jest w atrybucie ``title`` komórki tabeli. */
export function describeObject(e: Pick<AuditEntry, 'object_type' | 'object_id'>): string {
  if (!e.object_type) return '—'
  const name = OBJECT[e.object_type] ?? e.object_type
  if (!e.object_id) return name
  const id = /^[0-9a-f-]{36}$/i.test(e.object_id) ? e.object_id.slice(0, 8) : e.object_id
  return `${name} ${id}`
}

function value(v: unknown): string {
  if (typeof v === 'boolean') return v ? 'tak' : 'nie'
  if (typeof v === 'string' && v in ROLE) return ROLE[v as keyof typeof ROLE]
  if (v && typeof v === 'object' && 'old' in v && 'new' in v) {
    const change = v as { old: unknown; new: unknown }
    return `${value(change.old)} → ${value(change.new)}`
  }
  if (v === null || v === undefined) return '—'
  return typeof v === 'object' ? JSON.stringify(v) : String(v)
}

export function describeDetails(details: Record<string, unknown>): string {
  const entries = Object.entries(details)
  if (entries.length === 0) return '—'
  return entries.map(([k, v]) => `${KEY[k] ?? k}: ${value(v)}`).join('; ')
}
