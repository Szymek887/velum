import { expect, test, type Page } from '@playwright/test'
import { accounts, setup } from './accounts.ts'
import { expectAccessible, expectPolish } from './helpers.ts'

/** Każdy ekran i okno dialogowe: WCAG 2.1 AA (axe) i tekst wyłącznie po polsku. */
async function check(page: Page, screen: string) {
  await expectAccessible(page, screen)
  await expectPolish(page, screen)
}

test('login screens', async ({ page }) => {
  const { operator } = accounts()
  await page.goto('/logowanie')
  await expect(page.getByRole('textbox', { name: 'Login' })).toBeVisible()
  await check(page, 'logowanie')

  await page.getByRole('textbox', { name: 'Login' }).fill(operator.login)
  await page.getByLabel('Hasło').fill('niepoprawne-haslo')
  await page.getByRole('button', { name: 'Zaloguj' }).click()
  await expect(page.getByRole('alert')).toBeVisible()
  await check(page, 'logowanie: błąd')

  await page.getByLabel('Hasło').fill(operator.password)
  await page.getByRole('button', { name: 'Zaloguj' }).click()
  await expect(page.getByRole('textbox', { name: 'Kod jednorazowy' })).toBeVisible()
  await check(page, 'logowanie: kod 2FA')
})

test.describe('operator', () => {
  // Sesja z przygotowania (global-setup) – odczyt dopiero w czasie testu.
  test.use({ storageState: async ({}, use) => use(accounts().operator.storageState) })

  test('job screens', async ({ page }) => {
    await page.goto('/zadania')
    await expect(page.getByRole('heading', { name: 'Zadania' })).toBeVisible()
    await check(page, 'lista zadań')
    await page.goto('/zadania/nowe')
    await expect(page.getByRole('heading', { name: 'Nowe zadanie' })).toBeVisible()
    await check(page, 'nowe zadanie')
    await page.goto(`/zadania/${setup().reviewJob}/przeglad`)
    await expect(page.getByText('Tylko redaktor może poprawiać i zatwierdzać przegląd.')).toBeVisible()
    await check(page, 'przegląd tylko do odczytu')
  })
})

test.describe('redaktor', () => {
  // Sesja z przygotowania (global-setup) – odczyt dopiero w czasie testu.
  test.use({ storageState: async ({}, use) => use(accounts().redaktor.storageState) })

  test('review screen and dialogs', async ({ page }) => {
    await page.goto(`/zadania/${setup().reviewJob}/przeglad`)
    const objects = page.getByRole('region', { name: /Wykryte obiekty/ })
    await expect(objects.getByRole('switch').first()).toBeVisible()
    await check(page, 'przegląd')

    await page.getByRole('radio', { name: 'Oryginał' }).click()
    await check(page, 'przegląd: oryginał')

    await objects.getByRole('button', { name: /^Zmień zakres/ }).first().click()
    await expect(page.getByRole('dialog', { name: /^Zakres maski/ })).toBeVisible()
    await check(page, 'okno: zakres maski')
    await page.keyboard.press('Escape')

    await page.getByRole('button', { name: 'Dodaj maskę ręcznie' }).click()
    await expect(page.getByRole('application', { name: 'Rysowanie ręcznej maski' })).toBeVisible()
    await check(page, 'ręczna maska')
    await page.keyboard.press('Escape')

    await page.getByRole('button', { name: 'Odrzuć' }).click()
    await expect(page.getByRole('alertdialog', { name: 'Odrzucić zadanie?' })).toBeVisible()
    await check(page, 'okno: odrzucenie')
    await page.keyboard.press('Escape')

    await page.getByRole('button', { name: 'Zatwierdź i eksportuj' }).click()
    await expect(page.getByRole('dialog', { name: 'Zatwierdzić i wyeksportować?' })).toBeVisible()
    await check(page, 'okno: zatwierdzenie')
    await page.keyboard.press('Escape')
  })
})

test.describe('administrator', () => {
  // Sesja z przygotowania (global-setup) – odczyt dopiero w czasie testu.
  test.use({ storageState: async ({}, use) => use(accounts().admin.storageState) })

  test('admin screens and dialogs', async ({ page }) => {
    for (const [path, heading] of [
      ['/admin/konta', 'Konta'],
      ['/admin/retencja', 'Retencja'],
      ['/admin/reporterzy', 'Reporterzy'],
      ['/audyt', 'Dziennik audytu'],
    ] as const) {
      await page.goto(path)
      await expect(page.getByRole('heading', { name: heading, level: 1 })).toBeVisible()
      await expect(page.getByRole('status')).toHaveCount(0)
      await check(page, heading)
    }

    await page.goto('/admin/konta')
    const row = page.getByRole('row').filter({ hasText: accounts().iod.login })
    await row.getByRole('button', { name: 'Zmień rolę' }).click()
    await expect(page.getByRole('dialog', { name: /^Zmienić rolę konta/ })).toBeVisible()
    await check(page, 'okno: zmiana roli')
    await page.keyboard.press('Escape')
    await row.getByRole('button', { name: 'Wyłącz' }).click()
    await expect(page.getByRole('alertdialog', { name: /^Wyłączyć konto/ })).toBeVisible()
    await check(page, 'okno: wyłączenie konta')
    await page.keyboard.press('Escape')
  })
})

test.describe('inspektor ochrony danych', () => {
  // Sesja z przygotowania (global-setup) – odczyt dopiero w czasie testu.
  test.use({ storageState: async ({}, use) => use(accounts().iod.storageState) })

  test('audit log only', async ({ page }) => {
    await page.goto('/audyt')
    await expect(page.getByRole('table', { name: 'Dziennik audytu' })).toBeVisible()
    await check(page, 'dziennik audytu (IOD)')
    await page.goto('/admin/konta')
    await expect(page.getByRole('heading', { name: 'Brak dostępu' })).toBeVisible()
    await check(page, 'brak dostępu')
  })
})
