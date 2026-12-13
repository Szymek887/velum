import { defineConfig, devices } from '@playwright/test'

/**
 * Testy w prawdziwej przeglądarce na zbudowanej aplikacji (`vite preview`). API jest
 * zastąpione w testach (`page.route`), więc backend nie jest potrzebny. Sprawdzają to, czego
 * jsdom nie umie: kontrast kolorów (axe), układ, fokus i działanie skrótów w Chromium.
 */
export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: 'http://localhost:4173',
    locale: 'pl-PL',
    timezoneId: 'Europe/Warsaw',
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: {
    command: 'npm run build && npx vite preview --port 4173 --strictPort',
    url: 'http://localhost:4173',
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
})
