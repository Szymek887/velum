import { http, HttpResponse } from 'msw'
import { setupServer } from 'msw/node'
import type { Me } from '../api/types'

/** Serwer MSW wspólny dla testów; każdy test dokłada własne odpowiedzi przez `server.use`. */
export const server = setupServer()

export function meHandler(me: Me | null) {
  return http.get('/api/auth/me', () =>
    me ? HttpResponse.json(me) : HttpResponse.json({ detail: 'Wymagane zalogowanie' }, { status: 401 }),
  )
}

export const operator: Me = { id: 1, login: 'operator', role: 'operator' }
export const redaktor: Me = { id: 2, login: 'redaktor', role: 'redaktor' }
export const admin: Me = { id: 3, login: 'admin', role: 'admin' }
export const iod: Me = { id: 4, login: 'iod', role: 'iod' }
