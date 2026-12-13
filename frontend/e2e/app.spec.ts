import AxeBuilder from '@axe-core/playwright'
import { type Page, expect, test } from '@playwright/test'
import { ANALYSIS, reviewJob } from '../src/features/review/fixtures'
import { mockApi } from './api'

const REDAKTOR = { id: 2, login: 'jan.k', role: 'redaktor' }

async function expectAccessible(page: Page) {
  // W przeglądarce axe liczy też kontrast, czego nie potrafi w jsdom.
  const result = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze()
  expect(result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)).toEqual([])
}

async function reviewSetup(page: Page) {
  await mockApi(page, {
    'GET /api/auth/me': { body: REDAKTOR },
    'GET /api/jobs/j1': { body: reviewJob() },
    'GET /api/jobs/j1/analysis': { body: ANALYSIS },
    'GET /api/jobs/j1/original': { status: 404, body: { detail: 'Nie znaleziono zadania' } },
  })
  await page.goto('/zadania/j1/przeglad')
  await expect(page.getByRole('region', { name: 'Oś czasu' })).toBeVisible()
}

test('logs in with a one-time code and lands on the job list', async ({ page }) => {
  let loggedIn = false
  await mockApi(page, {
    'GET /api/auth/me': () => (loggedIn ? { body: REDAKTOR } : { status: 401, body: { detail: 'Brak sesji' } }),
    'POST /api/auth/login': { body: { next: 'totp' } },
    'POST /api/auth/totp': () => {
      loggedIn = true
      return { body: { login: 'jan.k', role: 'redaktor' } }
    },
    'GET /api/jobs': { body: { items: [], total: 0 } },
  })
  await page.goto('/zadania')
  await expect(page).toHaveURL(/\/logowanie$/)
  await expectAccessible(page)

  await page.getByLabel('Login').fill('jan.k')
  await page.getByLabel('Hasło', { exact: true }).fill('bardzo-dlugie-haslo')
  await page.getByRole('button', { name: 'Dalej' }).click()
  await page.getByLabel('Kod z aplikacji uwierzytelniającej').fill('123456')
  await page.getByRole('button', { name: 'Zaloguj' }).click()

  await expect(page).toHaveURL(/\/zadania$/)
  await expect(page.getByRole('heading', { level: 1, name: 'Zadania' })).toBeVisible()
})

for (const theme of ['jasny', 'ciemny'] as const) {
  test(`review view meets WCAG AA, including contrast, in the ${theme} theme`, async ({ page }) => {
    await reviewSetup(page)
    if (theme === 'ciemny') await page.getByRole('button', { name: 'Ciemny motyw' }).click()
    await expectAccessible(page)
    await page.getByRole('tab', { name: 'Transkrypcja' }).click()
    await expectAccessible(page)
  })

  test(`job list meets WCAG AA in the ${theme} theme`, async ({ page }) => {
    await mockApi(page, {
      'GET /api/auth/me': { body: REDAKTOR },
      'GET /api/jobs': {
        body: {
          total: 3,
          items: [
            reviewJob({ id: 'a', status: 'analiza', progress: 0.4, eta_s: 200 }),
            reviewJob({ id: 'b', source: 'konferencja.mov' }),
            reviewJob({ id: 'c', source: 'sonda.mp3', status: 'blad', error: 'Nie udało się odczytać pliku' }),
          ],
        },
      },
    })
    await page.goto('/zadania')
    await expect(page.getByRole('table')).toBeVisible()
    if (theme === 'ciemny') await page.getByRole('button', { name: 'Ciemny motyw' }).click()
    await expectAccessible(page)
  })
}

test('keyboard: skip link, player shortcuts and tabs do not interfere', async ({ page }) => {
  await reviewSetup(page)
  const clock = page.getByTestId('czas')

  await page.keyboard.press('Tab')
  const skip = page.getByRole('link', { name: 'Przejdź do treści' })
  await expect(skip).toBeFocused()
  await expect(skip).toBeVisible()

  await page.locator('h1').click()
  await page.keyboard.press('Shift+ArrowRight')
  await expect(clock).toContainText('0:01,0 /')

  // Strzałki na liście kart przełączają karty, a nie przewijają materiału.
  await page.getByRole('tab', { name: /Obiekty/ }).focus()
  await page.keyboard.press('ArrowRight')
  await expect(page.getByRole('tab', { name: 'Transkrypcja' })).toBeFocused()
  await expect(page.getByRole('tab', { name: 'Transkrypcja' })).toHaveAttribute('aria-selected', 'true')
  await expect(clock).toContainText('0:01,0 /')

  await page.locator('h1').click()
  await page.keyboard.press('m')
  await expect(page.getByRole('button', { name: 'Podgląd wyniku' })).toHaveAttribute('aria-pressed', 'true')
})

test('review explains a missing original and keeps the timeline usable', async ({ page }) => {
  await reviewSetup(page)
  await expect(page.getByText('Nie udało się wczytać materiału')).toBeVisible()
  await page.getByRole('region', { name: 'Oś czasu' }).getByRole('button', { name: /^Twarz #2/ }).click()
  await expect(page.getByTestId('czas')).toContainText('0:04,8')
})
