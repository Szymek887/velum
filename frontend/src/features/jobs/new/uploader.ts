/**
 * Wysyłanie pliku porcjami z wznawianiem (WF-07): po błędzie sieci, po 409 (serwer ma inny
 * stan) i po odświeżeniu strony, jeśli użytkownik wskaże ten sam plik ponownie.
 */

import { ApiError } from '../../../api/client'
import { uploads } from '../../../api/endpoints'
import type { MediaInfo } from '../../../api/types'

export const STORAGE_PREFIX = 'velum.upload.'
const MAX_RETRIES = 5
const BASE_DELAY_MS = 1000

export interface UploadOptions {
  /** Postęp od 0 do 1 (bajty przyjęte przez serwer). */
  onProgress?: (fraction: number) => void
  signal?: AbortSignal
  sleep?: (ms: number) => Promise<void>
}

export interface UploadResult {
  uploadId: string
  media: MediaInfo
}

/**
 * Klucz wznowienia: rozmiar, data modyfikacji i skrót SHA-256 nazwy. Sama nazwa nie trafia do
 * pamięci przeglądarki (może zawierać nazwisko), a skrót odróżnia kopie o tym samym rozmiarze.
 * Wartość to identyfikator wysyłki i rozmiar porcji z serwera.
 */
export async function storageKey(file: File): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(file.name))
  const hash = Array.from(new Uint8Array(digest).slice(0, 8), (b) => b.toString(16).padStart(2, '0')).join('')
  return `${STORAGE_PREFIX}${file.size}-${file.lastModified}-${hash}`
}

const defaultSleep = (ms: number) => new Promise<void>((resolve) => window.setTimeout(resolve, ms))

function isTransient(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 0 || error.status >= 500)
}

function throwIfAborted(signal?: AbortSignal) {
  if (signal?.aborted) throw new DOMException('Anulowano wysyłkę', 'AbortError')
}

async function withRetry<T>(action: () => Promise<T>, sleep: (ms: number) => Promise<void>, signal?: AbortSignal): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    try {
      return await action()
    } catch (error) {
      if (!isTransient(error) || attempt >= MAX_RETRIES) throw error
      await sleep(BASE_DELAY_MS * 2 ** attempt)
      throwIfAborted(signal)
    }
  }
}

async function resumeOrCreate(file: File, key: string): Promise<{ id: string; received: number; chunk: number | null }> {
  const saved = window.sessionStorage.getItem(key)
  if (saved) {
    try {
      const { id, chunk } = JSON.parse(saved) as { id: string; chunk?: number }
      const status = await uploads.get(id)
      if (status.size === file.size && !status.complete) return { id, received: status.received, chunk: chunk ?? null }
    } catch {
      // Wysyłka wygasła albo należy do innej sesji: zaczynamy od nowa.
    }
    window.sessionStorage.removeItem(key)
  }
  const created = await uploads.create(file.name, file.size)
  window.sessionStorage.setItem(key, JSON.stringify({ id: created.id, chunk: created.chunk_bytes }))
  return { id: created.id, received: created.received, chunk: created.chunk_bytes }
}

const DEFAULT_CHUNK = 8 * 1024 * 1024

export async function uploadFile(file: File, options: UploadOptions = {}): Promise<UploadResult> {
  const { onProgress, signal } = options
  const sleep = options.sleep ?? defaultSleep
  throwIfAborted(signal)
  const key = await storageKey(file)
  const start = await resumeOrCreate(file, key)
  const chunkBytes = start.chunk ?? DEFAULT_CHUNK
  let offset = start.received
  onProgress?.(file.size ? offset / file.size : 0)

  try {
    while (offset < file.size) {
      throwIfAborted(signal)
      const end = Math.min(file.size, offset + chunkBytes)
      const from = offset
      try {
        const { received } = await withRetry(() => uploads.put(start.id, from, file.slice(from, end), signal), sleep, signal)
        offset = received
      } catch (error) {
        if (!(error instanceof ApiError) || error.status !== 409) throw error
        // Inny stan po stronie serwera (np. porcja doszła, a odpowiedź nie): wznów od jego przesunięcia.
        offset = (await uploads.get(start.id)).received
      }
      onProgress?.(offset / file.size)
    }
    throwIfAborted(signal)
    const { media } = await withRetry(() => uploads.complete(start.id), sleep, signal)
    window.sessionStorage.removeItem(key)
    return { uploadId: start.id, media }
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      window.sessionStorage.removeItem(key)
      await uploads.remove(start.id).catch(() => undefined)
      throw error
    }
    if (!isTransient(error)) window.sessionStorage.removeItem(key)
    throw error
  }
}
