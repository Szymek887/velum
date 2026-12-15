import { formatDuration, plural } from '../../format'
import type { MediaSummary, UploadState } from '../../upload/uploader'

export const MAX_FILES = 10

export function filesLabel(count: number) {
  return plural(count, ['plik', 'pliki', 'plików'])
}

/** `MP4, 1920×1080, 4:12` */
export function mediaSummary(media: MediaSummary): string {
  const parts = [media.container.toUpperCase()]
  if (media.width && media.height) parts.push(`${media.width}×${media.height}`)
  if (media.duration_s != null) parts.push(formatDuration(media.duration_s))
  return parts.join(', ')
}

export const STATE_LABEL: Record<UploadState, string> = {
  waiting: 'Czeka na wysłanie',
  uploading: 'Wysyłanie',
  paused: 'Wstrzymano',
  verifying: 'Sprawdzanie pliku',
  ready: 'Sprawdzony',
  failed: 'Przerwano',
  rejected: 'Odrzucony',
  removed: 'Usunięty',
}
