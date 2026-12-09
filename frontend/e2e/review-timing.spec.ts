import { expect, test } from '@playwright/test'
import { accounts, setup } from './accounts.ts'

// Sesja z przygotowania (global-setup) – odczyt dopiero w czasie testu.
  test.use({ storageState: async ({}, use) => use(accounts().redaktor.storageState) })

const OPERATIONS = 50
const P95_LIMIT_MS = 1000

/** Czas od akcji do zmiany widoku, mierzony w klatkach animacji przeglądarki. */
async function timed(act: () => Promise<void>, done: () => Promise<unknown>): Promise<number> {
  const start = performance.now()
  await act()
  await done()
  return performance.now() - start
}

function percentile(values: number[], p: number) {
  const sorted = [...values].sort((a, b) => a - b)
  return sorted[Math.min(sorted.length - 1, Math.ceil((p / 100) * sorted.length) - 1)]
}

/**
 * NF-09: 50 operacji w widoku przeglądu (przełączenie widoku, przewinięcie, korekta maski),
 * 95. percentyl czasu do aktualizacji widoku ≤ 1 s. Korekta liczy się do odpowiedzi serwera.
 */
test('review view reacts within 1 s (NF-09)', async ({ page }) => {
  await page.goto(`/zadania/${setup().reviewJob}/przeglad`)
  const objects = page.getByRole('region', { name: /Wykryte obiekty/ })
  const switches = objects.getByRole('switch')
  await expect(switches.first()).toBeVisible()
  const count = await switches.count()
  const player = page.getByRole('group', { name: 'Odtwarzacz' })
  const slider = page.getByRole('slider', { name: 'Pozycja odtwarzania' })
  const times: { kind: string; ms: number }[] = []

  for (let i = 0; i < OPERATIONS; i += 1) {
    const kind = ['widok', 'przewinięcie', 'korekta'][i % 3]
    if (kind === 'widok') {
      const target = i % 2 ? 'Oryginał' : 'Wynik'
      await player.focus()
      times.push({
        kind,
        ms: await timed(
          () => page.keyboard.press(target === 'Oryginał' ? 'o' : 'w'),
          () => page.waitForFunction((name) => document.querySelector(`[role="radio"][aria-checked="true"]`)?.textContent === name, target, { polling: 'raf' }),
        ),
      })
    } else if (kind === 'przewinięcie') {
      await slider.focus()
      const before = await slider.getAttribute('aria-valuenow')
      times.push({
        kind,
        ms: await timed(
          () => page.keyboard.press(Number(before) > 2000 ? 'Home' : 'ArrowRight'),
          () => page.waitForFunction((value) => document.querySelector('[role="slider"]')?.getAttribute('aria-valuenow') !== value, before, { polling: 'raf' }),
        ),
      })
    } else {
      const target = switches.nth(i % count)
      const checked = (await target.getAttribute('aria-checked')) === 'true'
      const response = page.waitForResponse((r) => r.request().method() === 'PATCH' && r.url().includes('/tracks/'))
      times.push({
        kind,
        ms: await timed(
          () => target.press('Space'),
          async () => {
            await expect(target).toHaveAttribute('aria-checked', String(!checked))
            expect((await response).ok()).toBe(true)
          },
        ),
      })
    }
  }

  const p95 = percentile(times.map((t) => t.ms), 95)
  const byKind = Object.groupBy(times, (t) => t.kind)
  const summary = Object.entries(byKind).map(([kind, list]) => `${kind}: p95 ${Math.round(percentile(list!.map((t) => t.ms), 95))} ms`)
  console.log(`NF-09: p95 ${Math.round(p95)} ms (${summary.join(', ')})`)
  expect(p95).toBeLessThanOrEqual(P95_LIMIT_MS)
})
