import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from '../../../api/client'
import type { MediaInfo } from '../../../api/types'
import { uploadFile } from './uploader'

export const MAX_FILES = 10
const PARALLEL = 2
const ALLOWED = ['.mp4', '.mov', '.mp3']

export type EntryStatus = 'queued' | 'uploading' | 'ready' | 'rejected' | 'cancelled'

export interface UploadEntry {
  key: number
  file: File
  status: EntryStatus
  progress: number
  uploadId: string | null
  media: MediaInfo | null
  error: string | null
}

export function extensionOf(name: string): string {
  const dot = name.lastIndexOf('.')
  return dot >= 0 ? name.slice(dot).toLowerCase() : ''
}

/** Plik audio: po walidacji według ``probe``, wcześniej według rozszerzenia. */
export function isAudio(entry: UploadEntry): boolean {
  return entry.media ? entry.media.container === 'mp3' : extensionOf(entry.file.name) === '.mp3'
}

/** Kolejka wysyłek: najwyżej dwie naraz, każda z własnym anulowaniem i postępem. */
export function useUploadQueue() {
  const [entries, setEntries] = useState<UploadEntry[]>([])
  const nextKey = useRef(1)
  const controllers = useRef(new Map<number, AbortController>())

  const update = useCallback((key: number, changes: Partial<UploadEntry>) => {
    setEntries((current) => current.map((e) => (e.key === key ? { ...e, ...changes } : e)))
  }, [])

  const entriesRef = useRef(entries)
  entriesRef.current = entries

  /** Dodaje pliki; zwraca komunikat, gdy część odrzucono przed wysyłką. */
  const add = useCallback((files: File[]): string | null => {
    const notes: string[] = []
    const accepted: UploadEntry[] = []
    const active = entriesRef.current.filter((e) => e.status !== 'cancelled' && e.status !== 'rejected')
    let free = MAX_FILES - active.length
    for (const file of files) {
      if (!ALLOWED.includes(extensionOf(file.name))) {
        notes.push(`${file.name}: nieobsługiwany format. Dozwolone: MP4, MOV, MP3.`)
        continue
      }
      if (free <= 0) {
        notes.push(`W jednej partii może być najwyżej ${MAX_FILES} plików.`)
        continue
      }
      free -= 1
      accepted.push({
        key: nextKey.current++,
        file,
        status: 'queued',
        progress: 0,
        uploadId: null,
        media: null,
        error: null,
      })
    }
    if (accepted.length) setEntries((current) => [...current, ...accepted])
    return notes.length ? [...new Set(notes)].join(' ') : null
  }, [])

  const cancel = useCallback(
    (key: number) => {
      const controller = controllers.current.get(key)
      if (controller) controller.abort()
      else update(key, { status: 'cancelled' })
    },
    [update],
  )

  const remove = useCallback((key: number) => {
    controllers.current.get(key)?.abort()
    setEntries((current) => current.filter((e) => e.key !== key))
  }, [])

  useEffect(() => {
    const running = entries.filter((e) => e.status === 'uploading').length
    const waiting = entries.filter((e) => e.status === 'queued').slice(0, Math.max(0, PARALLEL - running))
    for (const entry of waiting) {
      const controller = new AbortController()
      controllers.current.set(entry.key, controller)
      update(entry.key, { status: 'uploading' })
      uploadFile(entry.file, {
        signal: controller.signal,
        onProgress: (progress) => update(entry.key, { progress }),
      })
        .then(({ uploadId, media }) => update(entry.key, { status: 'ready', uploadId, media, progress: 1 }))
        .catch((error: unknown) => {
          if (error instanceof DOMException && error.name === 'AbortError') {
            update(entry.key, { status: 'cancelled', error: null })
          } else {
            update(entry.key, {
              status: 'rejected',
              error: error instanceof ApiError ? error.message : 'Nie udało się wysłać pliku',
            })
          }
        })
        .finally(() => controllers.current.delete(entry.key))
    }
  }, [entries, update])

  useEffect(() => {
    const map = controllers.current
    return () => map.forEach((controller) => controller.abort())
  }, [])

  return { entries, add, cancel, remove }
}
