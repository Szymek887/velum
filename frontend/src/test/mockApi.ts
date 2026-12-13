import { vi } from 'vitest'

export interface MockCall {
  method: string
  path: string
  body: unknown
  headers: Headers
}

type Reply = { status?: number; body?: unknown } | ((call: MockCall) => { status?: number; body?: unknown })

/**
 * Atrapa ``fetch`` z trasami ``"METODA /ścieżka"``; ścieżka może mieć ``*`` w miejscu segmentu,
 * a zapytanie (``?…``) jest dopasowywane tylko, gdy trasa je zawiera.
 * Nieznane żądanie kończy test błędem 501, żeby nie przeszło niezauważone.
 */
export function mockApi(routes: Record<string, Reply>) {
  const calls: MockCall[] = []
  const table = { ...routes }

  const match = (method: string, url: string): Reply | undefined => {
    const [path] = url.split('?')
    for (const [key, reply] of Object.entries(table)) {
      const [m, pattern] = key.split(' ')
      if (m !== method) continue
      const target = pattern.includes('?') ? url : path
      const regex = new RegExp(`^${pattern.replace(/[.?+]/g, '\\$&').replace(/\*/g, '[^/]+')}$`)
      if (regex.test(target)) return reply
    }
    return undefined
  }

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = String(input)
    const method = init.method ?? 'GET'
    let body: unknown = init.body
    if (typeof body === 'string') {
      try {
        body = JSON.parse(body)
      } catch {
        // treść binarna lub tekst
      }
    }
    const call: MockCall = { method, path: url, body, headers: new Headers(init.headers) }
    calls.push(call)
    const reply = match(method, url)
    if (!reply) {
      return new Response(JSON.stringify({ detail: `Brak atrapy: ${method} ${url}` }), { status: 501 })
    }
    const { status = 200, body: payload } = typeof reply === 'function' ? reply(call) : reply
    if (status === 204 || payload === undefined) return new Response(null, { status: status === 200 ? 204 : status })
    return new Response(JSON.stringify(payload), { status, headers: { 'content-type': 'application/json' } })
  })

  vi.stubGlobal('fetch', fetchMock)
  return {
    calls,
    /** Podmienia lub dodaje trasę w trakcie testu. */
    set(key: string, reply: Reply) {
      table[key] = reply
    },
    callsTo(method: string, path: string) {
      return calls.filter((c) => c.method === method && c.path.split('?')[0] === path)
    },
  }
}
