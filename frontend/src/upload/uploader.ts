/**
 * Wysyłanie pliku porcjami ze wznawianiem (WF-05, WF-06).
 *
 * Porcje mają rozmiar podany przez serwer (wielokrotność 1 MiB); krótsza może być tylko
 * ostatnia. Po błędzie sieci albo serwera (5xx) porcja jest ponawiana trzy razy z narastającym
 * odstępem, potem wysyłka czeka na „Wznów”. Konflikt przesunięcia (409) rozstrzyga stan z
 * serwera. W `sessionStorage` zostają tylko identyfikator wysyłki i metadane pliku, nigdy jego
 * treść: po odświeżeniu strony wysyłkę wznawia ponowne wskazanie tego samego pliku.
 */
import { ApiError, apiFetch } from '../api/client'

export const MIB = 1024 * 1024
const STORE_KEY = 'velum:uploads'
const RETRIES = 3
const FIRST_DELAY_MS = 1000
const MAX_CONFLICTS = 3

export type UploadState = 'waiting' | 'uploading' | 'paused' | 'verifying' | 'ready' | 'failed' | 'rejected' | 'removed'

export interface MediaSummary {
  container: string
  video_codec?: string | null
  duration_s?: number | null
  width?: number | null
  height?: number | null
}

export interface UploadSnapshot {
  key: string
  name: string
  size: number
  sent: number
  state: UploadState
  error: string | null
  uploadId: string | null
  media: MediaSummary | null
}

export interface StoredUpload {
  id: string
  name: string
  size: number
  lastModified: number
  chunkBytes: number
}

interface Created {
  id: string
  chunk_bytes: number
  received: number
}

interface Status {
  id: string
  size: number
  received: number
  complete: boolean
  media: MediaSummary | null
}

export interface UploadOptions {
  /** Oczekiwanie przed ponowieniem (w testach bez opóźnienia). */
  sleep?: (ms: number) => Promise<void>
}

const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

export function storedUploads(): StoredUpload[] {
  try {
    const parsed: unknown = JSON.parse(sessionStorage.getItem(STORE_KEY) ?? '[]')
    return Array.isArray(parsed) ? (parsed as StoredUpload[]) : []
  } catch {
    return []
  }
}

function saveStored(entries: StoredUpload[]) {
  if (entries.length) sessionStorage.setItem(STORE_KEY, JSON.stringify(entries))
  else sessionStorage.removeItem(STORE_KEY)
}

function remember(entry: StoredUpload) {
  saveStored([...storedUploads().filter((e) => e.id !== entry.id), entry])
}

/** Usuwa wpisy wysyłek (np. po utworzeniu z nich zadań albo porzuceniu). */
export function forgetStored(ids: readonly string[]) {
  saveStored(storedUploads().filter((entry) => !ids.includes(entry.id)))
}

function sameFile(entry: StoredUpload, file: File) {
  return entry.name === file.name && entry.size === file.size && entry.lastModified === file.lastModified
}

/** Błąd przejściowy: brak połączenia albo chwilowa niedostępność serwera. */
function transient(error: unknown) {
  return error instanceof ApiError && (error.status === 0 || error.status >= 500)
}

function aborted(error: unknown) {
  return error instanceof DOMException && error.name === 'AbortError'
}

let counter = 0

export class FileUpload {
  readonly file: File
  snapshot: UploadSnapshot
  private readonly sleep: (ms: number) => Promise<void>
  private readonly listeners = new Set<(snapshot: UploadSnapshot) => void>()
  private chunkBytes = 8 * MIB
  private controller: AbortController | null = null
  private running: Promise<void> | null = null
  private pauseRequested = false

  constructor(file: File, options: UploadOptions = {}) {
    counter += 1
    this.file = file
    this.sleep = options.sleep ?? wait
    this.snapshot = {
      key: `${file.name}:${file.size}:${file.lastModified}:${counter}`,
      name: file.name,
      size: file.size,
      sent: 0,
      state: 'waiting',
      error: null,
      uploadId: null,
      media: null,
    }
  }

  subscribe(listener: (snapshot: UploadSnapshot) => void) {
    this.listeners.add(listener)
    return () => {
      this.listeners.delete(listener)
    }
  }

  private set(patch: Partial<UploadSnapshot>) {
    this.snapshot = { ...this.snapshot, ...patch }
    for (const listener of this.listeners) listener(this.snapshot)
  }

  /** Wysyła plik do końca, do wstrzymania albo do błędu; nie rzuca wyjątków. */
  start(): Promise<void> {
    if (this.snapshot.state === 'removed' || this.snapshot.state === 'ready') return Promise.resolve()
    this.running ??= this.run().finally(() => {
      this.running = null
    })
    return this.running
  }

  resume(): Promise<void> {
    return this.start()
  }

  pause() {
    if (this.snapshot.state !== 'uploading' && this.snapshot.state !== 'waiting') return
    this.pauseRequested = true
    this.controller?.abort()
    if (!this.running) this.set({ state: 'paused' })
  }

  /** Przerywa wysyłanie i usuwa częściowy plik z serwera. */
  async remove() {
    this.pauseRequested = true
    this.controller?.abort()
    await this.running
    const id = this.snapshot.uploadId
    if (id) {
      try {
        await apiFetch(`/api/uploads/${id}`, { method: 'DELETE' })
      } catch {
        // Niedokończone wysyłki serwer i tak usuwa po czasie.
      }
      forgetStored([id])
    }
    this.set({ state: 'removed' })
  }

  private async run() {
    this.pauseRequested = false
    this.set({ state: 'uploading', error: null })
    try {
      if (!this.snapshot.uploadId) {
        if (await this.open()) return
      } else {
        await this.sync()
      }
      let conflicts = 0
      while (this.snapshot.sent < this.file.size) {
        if (this.pauseRequested) {
          this.set({ state: 'paused' })
          return
        }
        try {
          await this.retrying(() => this.putChunk())
        } catch (error) {
          if (error instanceof ApiError && error.status === 409 && conflicts < MAX_CONFLICTS) {
            conflicts += 1
            await this.sync()
            continue
          }
          throw error
        }
      }
      this.set({ state: 'verifying' })
      const done = await this.retrying(() =>
        apiFetch<{ media: MediaSummary }>(`/api/uploads/${this.snapshot.uploadId}/complete`, { method: 'POST' }),
      )
      this.set({ state: 'ready', media: done.media })
    } catch (error) {
      if (this.pauseRequested && (aborted(error) || transient(error))) {
        this.set({ state: 'paused' })
      } else if (transient(error)) {
        this.set({ state: 'failed', error: (error as ApiError).detail })
      } else {
        this.set({ state: 'rejected', error: error instanceof ApiError ? error.detail : 'Nie udało się wysłać pliku' })
      }
    } finally {
      this.controller = null
    }
  }

  /** Wznowienie zapamiętanej wysyłki albo nowa; `true`, gdy plik jest już sprawdzony. */
  private async open(): Promise<boolean> {
    const stored = storedUploads().find((entry) => sameFile(entry, this.file))
    if (stored) {
      try {
        const status = await this.retrying(() => apiFetch<Status>(`/api/uploads/${stored.id}`))
        this.chunkBytes = stored.chunkBytes
        this.set({ uploadId: stored.id, sent: status.received })
        if (status.complete && status.media) {
          this.set({ state: 'ready', media: status.media })
          return true
        }
        return false
      } catch (error) {
        if (!(error instanceof ApiError) || error.status !== 404) throw error
        forgetStored([stored.id])
      }
    }
    const created = await this.retrying(() =>
      apiFetch<Created>('/api/uploads', { method: 'POST', json: { filename: this.file.name, size: this.file.size } }),
    )
    this.chunkBytes = created.chunk_bytes
    remember({
      id: created.id,
      name: this.file.name,
      size: this.file.size,
      lastModified: this.file.lastModified,
      chunkBytes: created.chunk_bytes,
    })
    this.set({ uploadId: created.id, sent: created.received })
    return false
  }

  /** Stan z serwera jest rozstrzygający (np. po wstrzymaniu albo konflikcie). */
  private async sync() {
    const status = await this.retrying(() => apiFetch<Status>(`/api/uploads/${this.snapshot.uploadId}`))
    this.set({ sent: status.received })
  }

  private async putChunk() {
    const start = this.snapshot.sent
    const end = Math.min(start + this.chunkBytes, this.file.size)
    this.controller = new AbortController()
    const result = await apiFetch<{ received: number }>(`/api/uploads/${this.snapshot.uploadId}`, {
      method: 'PUT',
      body: this.file.slice(start, end),
      headers: { 'Upload-Offset': String(start), 'Content-Type': 'application/octet-stream' },
      signal: this.controller.signal,
    })
    this.set({ sent: result.received })
  }

  private async retrying<T>(action: () => Promise<T>): Promise<T> {
    for (let retry = 0; ; retry += 1) {
      try {
        return await action()
      } catch (error) {
        if (!transient(error) || retry >= RETRIES || this.pauseRequested) throw error
        await this.sleep(FIRST_DELAY_MS * 2 ** retry)
        if (this.pauseRequested) throw error
      }
    }
  }
}
