import { http, HttpResponse } from 'msw'
import { describe, expect, it, vi } from 'vitest'
import { server } from '../test/server'
import { ApiError, apiFetch, UNAUTHORIZED_EVENT } from './client'

describe('apiFetch', () => {
  it('returns JSON and sends JSON bodies', async () => {
    let received: unknown
    server.use(
      http.post('/api/echo', async ({ request }) => {
        received = await request.json()
        return HttpResponse.json({ ok: true })
      }),
    )

    await expect(apiFetch('/api/echo', { method: 'POST', json: { a: 1 } })).resolves.toEqual({ ok: true })
    expect(received).toEqual({ a: 1 })
  })

  it('returns undefined for 204', async () => {
    server.use(http.delete('/api/thing', () => new HttpResponse(null, { status: 204 })))

    await expect(apiFetch('/api/thing', { method: 'DELETE' })).resolves.toBeUndefined()
  })

  it('uses the backend detail as the error message', async () => {
    server.use(http.get('/api/x', () => HttpResponse.json({ detail: 'Nie znaleziono zadania' }, { status: 404 })))

    const error = await apiFetch('/api/x').catch((e: unknown) => e)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 404, detail: 'Nie znaleziono zadania' })
  })

  it('joins validation messages from 422', async () => {
    server.use(
      http.post('/api/users', () =>
        HttpResponse.json(
          {
            detail: [
              { loc: ['body', 'login'], msg: 'Value error, Login: 3–64 znaki', type: 'value_error' },
              { loc: ['body', 'role'], msg: 'Input should be operator', type: 'enum' },
            ],
          },
          { status: 422 },
        ),
      ),
    )

    const error = (await apiFetch('/api/users', { method: 'POST', json: {} }).catch((e: unknown) => e)) as ApiError

    expect(error.detail).toBe('Login: 3–64 znaki. Input should be operator')
  })

  it('falls back to a generic message without JSON', async () => {
    server.use(http.get('/api/x', () => new HttpResponse('Bad gateway', { status: 502 })))

    const error = (await apiFetch('/api/x').catch((e: unknown) => e)) as ApiError

    expect(error.detail).toBe('Serwer nie odpowiada. Spróbuj ponownie za chwilę.')
  })

  it('announces 401 so the app can return to login', async () => {
    server.use(http.get('/api/jobs', () => HttpResponse.json({ detail: 'Wymagane zalogowanie' }, { status: 401 })))
    const listener = vi.fn()
    window.addEventListener(UNAUTHORIZED_EVENT, listener)

    await apiFetch('/api/jobs').catch(() => undefined)

    window.removeEventListener(UNAUTHORIZED_EVENT, listener)
    expect(listener).toHaveBeenCalledOnce()
  })

  it('does not announce 401 from login steps', async () => {
    server.use(http.post('/api/auth/login', () => HttpResponse.json({ detail: 'Zły login' }, { status: 401 })))
    const listener = vi.fn()
    window.addEventListener(UNAUTHORIZED_EVENT, listener)

    await apiFetch('/api/auth/login', { method: 'POST', json: {} }).catch(() => undefined)

    window.removeEventListener(UNAUTHORIZED_EVENT, listener)
    expect(listener).not.toHaveBeenCalled()
  })
})
