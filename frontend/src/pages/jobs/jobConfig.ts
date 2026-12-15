import type { AudioRedaction, Category, JobCreate, Language, MaskStyle, Retention } from '../../api/types'
import { formatRetention } from '../../format'

export type RetentionUnit = 's' | 'min' | 'h' | 'd'

export const UNIT_SECONDS: Record<RetentionUnit, number> = { s: 1, min: 60, h: 3600, d: 86400 }

export interface JobConfig {
  categories: Category[]
  language: Language
  textStrict: boolean
  maskStyle: MaskStyle
  audioRedaction: AudioRedaction
  reporterIds: number[]
  retentionValue: string
  retentionUnit: RetentionUnit
}

export const CATEGORY_ORDER: Category[] = ['twarze', 'tekst', 'glos']

/** Okres w największej jednostce, która go dzieli (do pól „wartość” i „jednostka”). */
export function retentionParts(seconds: number): { value: string; unit: RetentionUnit } {
  const unit = (['d', 'h', 'min', 's'] as const).find((u) => seconds % UNIT_SECONDS[u] === 0) ?? 's'
  return { value: String(seconds / UNIT_SECONDS[unit]), unit }
}

export function defaultConfig(retention?: Retention): JobConfig {
  const parts = retentionParts(retention?.default_retention_s ?? 3 * 86400)
  return {
    categories: [...CATEGORY_ORDER],
    language: 'auto',
    textStrict: false,
    maskStyle: 'wypelnienie',
    audioRedaction: 'bip',
    reporterIds: [],
    retentionValue: parts.value,
    retentionUnit: parts.unit,
  }
}

export function retentionSeconds(config: JobConfig): number | null {
  const value = Number(config.retentionValue)
  return Number.isInteger(value) && value > 0 ? value * UNIT_SECONDS[config.retentionUnit] : null
}

export function retentionRange(retention: Retention) {
  return `od ${formatRetention(retention.min_retention_s)} do ${formatRetention(retention.max_retention_s)}`
}

export function retentionError(config: JobConfig, retention: Retention | undefined): string | null {
  const seconds = retentionSeconds(config)
  if (seconds === null) return 'Wpisz liczbę całkowitą większą od zera'
  if (retention && (seconds < retention.min_retention_s || seconds > retention.max_retention_s)) {
    return `Retencja może wynosić ${retentionRange(retention)}`
  }
  return null
}

/** Treść `POST /api/jobs`; przy MP3 w partii Głos jest zawsze włączony (WF-08). */
export function jobRequest(config: JobConfig, uploadIds: string[], hasMp3: boolean, voiceless: Set<number>): JobCreate {
  const categories = new Set(config.categories)
  if (hasMp3) categories.add('glos')
  return {
    upload_ids: uploadIds,
    categories: CATEGORY_ORDER.filter((c) => categories.has(c)),
    text_strict_mode: categories.has('tekst') && config.textStrict,
    language: config.language,
    reporter_ids: hasMp3 ? config.reporterIds.filter((id) => !voiceless.has(id)) : config.reporterIds,
    retention_s: retentionSeconds(config),
    mask_style: config.maskStyle,
    audio_redaction: config.audioRedaction,
  }
}
