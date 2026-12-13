import type { Page, Route } from '@playwright/test'

type Reply = { status?: number; body?: unknown } | ((route: Route) => { status?: number; body?: unknown })

/** Atrapa API: trasy ``"METODA /ścieżka"`` (``*`` zastępuje segment). Nieznane żądanie dostaje 501. */
export async function mockApi(page: Page, routes: Record<string, Reply>) {
  const table = Object.entries(routes).map(([key, reply]) => {
    const [method, pattern] = key.split(' ')
    const regex = new RegExp(`^${pattern.replace(/[.?+]/g, '\\$&').replace(/\*/g, '[^/]+')}$`)
    return { method, regex, reply }
  })
  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    const hit = table.find((r) => r.method === request.method() && r.regex.test(path))
    if (!hit) {
      await route.fulfill({ status: 501, json: { detail: `Brak atrapy: ${request.method()} ${path}` } })
      return
    }
    const { status = 200, body } = typeof hit.reply === 'function' ? hit.reply(route) : hit.reply
    if (status === 204 || body === undefined) await route.fulfill({ status })
    else await route.fulfill({ status, json: body })
  })
}
