import { defineConfig, devices } from '@playwright/test'

/**
 * Testy całego procesu na działającym stosie (`docker compose`), opis w `e2e/README.md`.
 * Podgląd przeglądu to H.264: Chromium z Playwright nie ma tego kodeka, więc projekt
 * „chromium” używa zainstalowanego Google Chrome (zmiana: `E2E_CHROME_CHANNEL`).
 */
const viewport = { width: 1366, height: 768 }

export default defineConfig({
  testDir: 'e2e',
  timeout: 15 * 60_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [['list']],
  globalSetup: './e2e/global-setup.ts',
  use: {
    baseURL: process.env.E2E_BASE_URL ?? 'https://localhost',
    ignoreHTTPSErrors: true,
    locale: 'pl-PL',
    timezoneId: 'Europe/Warsaw',
    viewport,
    trace: 'retain-on-failure',
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'], channel: process.env.E2E_CHROME_CHANNEL ?? 'chrome', viewport },
    },
    {
      name: 'firefox',
      use: { ...devices['Desktop Firefox'], viewport },
      // Firefox z Playwright (Nightly 159) zamyka proces strony w trakcie audytu axe (także samego
      // `axe.run`), zależnie od treści strony. Reguły axe nie zależą od silnika: ten sam DOM sprawdza Chrome.
      testIgnore: /axe\.spec\.ts/,
    },
  ],
})
