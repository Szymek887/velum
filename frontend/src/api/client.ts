/** Klient API: jedno miejsce na ciasteczko sesji, komunikaty błędów i wygaśnięcie sesji. */

export const UNAUTHORIZED_EVENT = 'velum:unauthorized'

let lastActivity = Date.now()

/** Czas ostatniej odpowiedzi serwera: każde żądanie przedłuża sesję (NF-11). */
export function lastApiActivity(): number {
  return lastActivity
}

export class ApiError extends Error {
  readonly status: number
  /** Cała odpowiedź serwera, np. ``locked_until`` przy blokadzie konta (423). */
  readonly payload: unknown

  constructor(status: number, message: string, payload: unknown = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.payload = payload
  }
}

export interface ApiOptions {
  method?: string
  /** Treść JSON; ustawia też nagłówek ``Content-Type``. */
  json?: unknown
  /** Surowa treść (np. porcja pliku); wyklucza się z ``json``. */
  body?: BodyInit
  headers?: Record<string, string>
  signal?: AbortSignal
  /** 401 jest zwykłą odpowiedzią (kroki logowania), a nie wygaśnięciem sesji. */
  expectUnauthorized?: boolean
}

interface ValidationItem {
  loc?: (string | number)[]
  msg?: string
}

function validationMessage(item: ValidationItem): string {
  const msg = item.msg ?? ''
  if (msg.startsWith('Value error, ')) return msg.slice('Value error, '.length)
  const field = item.loc?.[item.loc.length - 1]
  return field === undefined ? 'Nieprawidłowe dane' : `Nieprawidłowe dane w polu „${field}”`
}

function messageFrom(status: number, payload: unknown): string {
  const detail = (payload as { detail?: unknown } | null)?.detail
  if (typeof detail === 'string' && detail) return detail
  if (Array.isArray(detail) && detail.length) {
    return detail
      .map((item) => validationMessage(item as ValidationItem))
      .map((text) => (text.endsWith('.') ? text : `${text}.`))
      .join(' ')
  }
  if (status >= 500) return `Błąd serwera (${status}). Spróbuj ponownie za chwilę.`
  if (status === 403) return 'Brak uprawnień'
  if (status === 404) return 'Nie znaleziono'
  return `Nieoczekiwana odpowiedź serwera (${status})`
}

async function readJson(response: Response): Promise<unknown> {
  const text = await response.text()
  if (!text) return null
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

export async function apiFetch<T = unknown>(path: string, options: ApiOptions = {}): Promise<T> {
  const headers = new Headers(options.headers)
  let body = options.body
  if (options.json !== undefined) {
    headers.set('content-type', 'application/json')
    body = JSON.stringify(options.json)
  }
  let response: Response
  try {
    response = await fetch(path, {
      method: options.method ?? 'GET',
      headers,
      body,
      credentials: 'same-origin',
      signal: options.signal,
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError(0, 'Brak połączenia z serwerem')
  }
  if (response.status !== 401) lastActivity = Date.now()
  if (response.status === 204) return undefined as T
  const payload = await readJson(response)
  if (!response.ok) {
    if (response.status === 401 && !options.expectUnauthorized) {
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
    }
    throw new ApiError(response.status, messageFrom(response.status, payload), payload)
  }
  return payload as T
}
