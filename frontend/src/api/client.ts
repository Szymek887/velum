/** Wywołania API z sesją w ciasteczku (HttpOnly, ścieżka `/api`). */

export const UNAUTHORIZED_EVENT = 'velum:unauthorized'

const NO_RESPONSE = 'Serwer nie odpowiada. Spróbuj ponownie za chwilę.'
const OFFLINE = 'Brak połączenia z serwerem. Sprawdź sieć i spróbuj ponownie.'

export class ApiError extends Error {
  readonly status: number
  readonly detail: string
  /** Cała treść odpowiedzi (np. `locked_until` przy blokadzie konta). */
  readonly data: unknown

  constructor(status: number, detail: string, data?: unknown) {
    super(detail)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
    this.data = data
  }
}

interface ValidationIssue {
  msg?: string
}

/** Komunikat z odpowiedzi błędu; dla 422 połączone komunikaty walidacji Pydantic. */
function detailOf(body: unknown): string | null {
  if (!body || typeof body !== 'object' || !('detail' in body)) return null
  const detail = (body as { detail: unknown }).detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    const messages = (detail as ValidationIssue[])
      .map((issue) => issue.msg?.replace(/^Value error, /, ''))
      .filter((message): message is string => Boolean(message))
    return messages.length ? messages.join('. ') : null
  }
  return null
}

export interface ApiInit extends Omit<RequestInit, 'body'> {
  /** Treść wysyłana jako JSON. */
  json?: unknown
  body?: BodyInit
}

/**
 * Zwraca JSON odpowiedzi (albo `undefined` dla 204). Błąd to `ApiError` z komunikatem
 * do pokazania użytkownikowi. 401 poza krokami logowania ogłasza `velum:unauthorized`.
 */
export async function apiFetch<T>(path: string, init: ApiInit = {}): Promise<T> {
  const { json, headers, ...rest } = init
  const merged = new Headers(headers)
  merged.set('Accept', 'application/json')
  let body = init.body
  if (json !== undefined) {
    merged.set('Content-Type', 'application/json')
    body = JSON.stringify(json)
  }
  let response: Response
  try {
    response = await fetch(new URL(path, window.location.origin), {
      credentials: 'same-origin',
      ...rest,
      headers: merged,
      body,
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError(0, OFFLINE)
  }
  if (response.status === 204) return undefined as T
  const text = await response.text()
  let parsed: unknown = undefined
  try {
    parsed = text ? JSON.parse(text) : undefined
  } catch {
    parsed = undefined
  }
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith('/api/auth/')) {
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
    }
    throw new ApiError(response.status, detailOf(parsed) ?? NO_RESPONSE, parsed)
  }
  return parsed as T
}
