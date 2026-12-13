import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, UNAUTHORIZED_EVENT, apiFetch } from './client'

function respond(status: number, body?: unknown, headers: Record<string, string> = {}) {
  const init = { status, headers: { 'content-type': 'application/json', ...headers } }
  return new Response(body === undefined ? null : JSON.stringify(body), init)
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('apiFetch', () => {
  it('sends same-origin credentials and JSON body', async () => {
    const fetchMock = vi.fn().mockResolvedValue(respond(200, { ok: true }))
    vi.stubGlobal('fetch', fetchMock)

    const data = await apiFetch<{ ok: boolean }>('/api/x', { method: 'POST', json: { a: 1 } })

    expect(data).toEqual({ ok: true })
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/x')
    expect(init.credentials).toBe('same-origin')
    expect(init.method).toBe('POST')
    expect(init.body).toBe('{"a":1}')
    expect(new Headers(init.headers).get('content-type')).toBe('application/json')
  })

  it('returns undefined for 204', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 204 })))
    await expect(apiFetch('/api/x', { method: 'DELETE' })).resolves.toBeUndefined()
  })

  it('turns a text detail into ApiError', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(respond(409, { detail: 'Najpierw zmień hasło' })))

    const error = await apiFetch('/api/x').catch((e: unknown) => e)

    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).status).toBe(409)
    expect((error as ApiError).message).toBe('Najpierw zmień hasło')
  })

  it('joins Pydantic validation messages without the technical prefix', async () => {
    const detail = [
      { loc: ['body', 'login'], msg: 'Value error, Login: 3–64 znaki', type: 'value_error' },
      { loc: ['body', 'role'], msg: 'Input should be valid', type: 'enum' },
    ]
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(respond(422, { detail })))

    const error = (await apiFetch('/api/x').catch((e: unknown) => e)) as ApiError

    expect(error.message).toBe('Login: 3–64 znaki. Nieprawidłowe dane w polu „role”.')
  })

  it('uses a Polish fallback when the server gives no detail', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('oops', { status: 502 })))
    const error = (await apiFetch('/api/x').catch((e: unknown) => e)) as ApiError
    expect(error.message).toBe('Błąd serwera (502). Spróbuj ponownie za chwilę.')
  })

  it('reports a network failure as ApiError with status 0', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    const error = (await apiFetch('/api/x').catch((e: unknown) => e)) as ApiError
    expect(error.status).toBe(0)
    expect(error.message).toBe('Brak połączenia z serwerem')
  })

  it('emits the unauthorized event on 401', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(respond(401, { detail: 'Wymagane zalogowanie' })))
    const listener = vi.fn()
    window.addEventListener(UNAUTHORIZED_EVENT, listener)

    await apiFetch('/api/jobs').catch(() => undefined)

    window.removeEventListener(UNAUTHORIZED_EVENT, listener)
    expect(listener).toHaveBeenCalledTimes(1)
  })

  it('does not emit the event for calls that expect 401 (login steps)', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(respond(401, { detail: 'Zły kod' })))
    const listener = vi.fn()
    window.addEventListener(UNAUTHORIZED_EVENT, listener)

    await apiFetch('/api/auth/totp', { method: 'POST', expectUnauthorized: true }).catch(() => undefined)

    window.removeEventListener(UNAUTHORIZED_EVENT, listener)
    expect(listener).not.toHaveBeenCalled()
  })
})
