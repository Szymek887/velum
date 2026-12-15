import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { accounts, MEDIA } from './accounts.ts'
import { logInWithKeyboard, tabTo } from './helpers.ts'

/**
 * T-20 i T-12: cały proces wyłącznie klawiaturą – logowanie z 2FA, nowe zadanie, wysłanie
 * pliku, przegląd z wyłączeniem maski i ręczną maską, zatwierdzenie i pobranie wyniku.
 */
test('the whole process works with the keyboard only (T-20, T-12)', async ({ browser, baseURL }, info) => {
  const name = `klawiatura-${info.project.name}-${Date.now().toString(36)}.mp4`
  const { operator, redaktor } = accounts()

  // --- Operator: nowe zadanie --------------------------------------------------------
  const operatorContext = await browser.newContext({ baseURL })
  const op = await operatorContext.newPage()
  await logInWithKeyboard(op, operator)
  await tabTo(op, op.getByRole('link', { name: 'Nowe zadanie' }).first())
  await op.keyboard.press('Enter')
  await expect(op.getByRole('heading', { name: 'Nowe zadanie' })).toBeVisible()

  await tabTo(op, op.locator('input[type="file"]'))
  const chooser = op.waitForEvent('filechooser')
  await op.keyboard.press('Space')
  await (await chooser).setFiles({ name, mimeType: 'video/mp4', buffer: readFileSync(MEDIA) })
  const start = op.getByRole('button', { name: /^Uruchom anonimizację/ })
  await expect(start).toBeEnabled({ timeout: 60_000 })
  await tabTo(op, start)
  await op.keyboard.press('Enter')
  await expect(op.getByText(/Uruchomiono anonimizację/).first()).toBeVisible()

  // Identyfikator zadania z API w sesji operatora (czekanie na analizę, nie interakcja).
  const api = operatorContext.request
  const list = (await (await api.get('/api/jobs?limit=50')).json()) as { items: { id: string; source: string }[] }
  const jobId = list.items.find((j) => j.source === name)!.id
  await expect
    .poll(async () => ((await (await api.get(`/api/jobs/${jobId}`)).json()) as { status: string }).status, { timeout: 10 * 60_000, intervals: [3000] })
    .toBe('do_przegladu')
  await operatorContext.close()

  // --- Redaktor: przegląd i korekty ----------------------------------------------------
  const editorContext = await browser.newContext({ baseURL, acceptDownloads: true })
  const page = await editorContext.newPage()
  await logInWithKeyboard(page, redaktor)
  const row = page.getByRole('row').filter({ hasText: name })
  await expect(row).toBeVisible()
  // T-12: przed zatwierdzeniem nie ma czego pobrać.
  await expect(row.getByRole('link', { name: /Pobierz wynik/ })).toHaveCount(0)
  await tabTo(page, page.getByRole('link', { name: `Przejrzyj ${name}` }))
  await page.keyboard.press('Enter')

  const objects = page.getByRole('region', { name: /Wykryte obiekty/ })
  const mask = objects.getByRole('switch', { name: 'Maska: Twarz 1', exact: true })
  await expect(mask).toBeChecked()
  await tabTo(page, mask)
  await page.keyboard.press('Space')
  await expect(mask).not.toBeChecked()

  await tabTo(page, page.getByRole('button', { name: 'Dodaj maskę ręcznie' }))
  await page.keyboard.press('Enter')
  await expect(page.getByRole('application', { name: 'Rysowanie ręcznej maski' })).toBeFocused()
  await page.keyboard.press('ArrowRight')
  await page.keyboard.press('ArrowRight')
  await page.keyboard.press('Shift+ArrowDown')
  await page.keyboard.press('Enter')
  await expect(objects.getByRole('button', { name: 'Ręczna maska 1', exact: true })).toBeVisible()

  // Słowa wycinamy tylko, gdy nagranie ma transkrypcję (materiał testowy ma sam ton).
  const words = page.getByRole('region', { name: 'Transkrypcja' }).getByRole('button', { name: /^Wytnij słowo/ })
  if ((await words.count()) > 0) {
    await tabTo(page, words.first())
    await page.keyboard.press('Enter')
    await expect(page.getByRole('region', { name: 'Transkrypcja' }).getByRole('button', { name: /^Przywróć słowo/ }).first()).toBeVisible()
  }

  const approve = page.getByRole('button', { name: 'Zatwierdź i eksportuj' })
  await expect(approve).toBeEnabled({ timeout: 5 * 60_000 })
  await tabTo(page, approve)
  await page.keyboard.press('Enter')
  const dialog = page.getByRole('dialog', { name: 'Zatwierdzić i wyeksportować?' })
  await expect(dialog).toContainText('Wprowadzone korekty: 2.')
  await tabTo(page, dialog.getByRole('button', { name: 'Zatwierdź i eksportuj' }))
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/\/zadania$/)

  // --- Wynik ---------------------------------------------------------------------------
  const download = page.getByRole('link', { name: `Pobierz wynik ${name}` })
  await expect(download).toBeVisible({ timeout: 10 * 60_000 })
  await tabTo(page, download)
  const file = page.waitForEvent('download')
  await page.keyboard.press('Enter')
  expect((await file).suggestedFilename()).toMatch(/\.mp4$/)
  await editorContext.close()
})
