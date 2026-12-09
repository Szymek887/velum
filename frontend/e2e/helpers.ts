import { expect, type Locator, type Page } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'
import { totpCode, type Account } from './accounts.ts'

/** Przechodzi tabulatorem (do przodu) do elementu; bez myszy (T-20). */
export async function tabTo(page: Page, target: Locator, limit = 80) {
  await expect(target).toBeVisible().catch(() => undefined)
  for (let i = 0; i < limit; i += 1) {
    if (await target.evaluate((el) => el === document.activeElement).catch(() => false)) return
    await page.keyboard.press('Tab')
  }
  throw new Error(`Nie dotarto tabulatorem do ${target}`)
}

/** Logowanie hasłem i kodem TOTP, wyłącznie klawiaturą. */
export async function logInWithKeyboard(page: Page, account: Account) {
  await page.goto('/logowanie')
  await tabTo(page, page.getByRole('textbox', { name: 'Login' }))
  await page.keyboard.type(account.login)
  await page.keyboard.press('Tab')
  await page.keyboard.type(account.password)
  await page.keyboard.press('Enter')
  const code = page.getByRole('textbox', { name: 'Kod jednorazowy' })
  await expect(code).toBeVisible()
  await tabTo(page, code)
  await page.keyboard.type(await totpCode(account.login, account.secret))
  await page.keyboard.press('Enter')
  await expect(page.getByRole('button', { name: 'Wyloguj' })).toBeVisible()
}

const WCAG_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']

/** Audyt axe bieżącego widoku: bez naruszeń „critical” i „serious” (NF-16). */
export async function expectAccessible(page: Page, screen: string) {
  // Kontrast mierzony po zakończeniu animacji (okna dialogowe pojawiają się z przenikaniem).
  await page.evaluate(() => Promise.all(document.getAnimations().map((a) => a.finished.catch(() => undefined))))
  const result = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze()
  const serious = result.violations
    .filter((v) => v.impact === 'critical' || v.impact === 'serious')
    .map((v) => `${v.id} (${v.impact}): ${v.help} — ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)
  expect(serious, `axe: ${screen}`).toEqual([])
}

/** Typowe angielskie słowa i ślady błędów renderowania, których nie powinno być w interfejsie. */
const ENGLISH = new Set([
  'the', 'and', 'of', 'is', 'are', 'with', 'from', 'your', 'you', 'please', 'error', 'loading', 'submit',
  'cancel', 'save', 'delete', 'remove', 'upload', 'download', 'settings', 'sign', 'logout', 'previous',
  'search', 'close', 'edit', 'choose', 'browse', 'select', 'undefined', 'null', 'nan', 'true', 'false',
])

/** Interfejs jest po polsku: w tekście strony nie ma angielskich słów (poza danymi z dziennika). */
export async function expectPolish(page: Page, screen: string) {
  const text = await page.evaluate(() => {
    const clone = document.body.cloneNode(true) as HTMLElement
    // Szczegóły dziennika audytu to dane (klucze techniczne), nie tekst interfejsu.
    clone.querySelectorAll('.details').forEach((el) => el.remove())
    return clone.innerText
  })
  const words = text.toLowerCase().split(/[^\p{L}]+/u).filter(Boolean)
  const found = [...new Set(words.filter((w) => ENGLISH.has(w)))]
  expect(found, `angielskie słowa: ${screen}`).toEqual([])
}
