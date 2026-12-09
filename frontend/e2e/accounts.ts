import { request, type APIRequestContext } from '@playwright/test'
import { readFileSync, writeFileSync, mkdirSync, existsSync } from 'node:fs'
import { basename, dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { generateSync } from 'otplib'

export const E2E_DIR = dirname(fileURLToPath(import.meta.url))
export const AUTH_DIR = join(E2E_DIR, '.auth')
export const MEDIA = join(E2E_DIR, '.media', 'wywiad.mp4')
const ACCOUNTS = join(AUTH_DIR, 'accounts.json')
const STEPS = join(AUTH_DIR, 'steps.json')
const PERIOD_S = 30

export type RoleName = 'admin' | 'operator' | 'redaktor' | 'iod'

export interface Account {
  login: string
  password: string
  secret: string
  /** Zapisana sesja (ciasteczko) do wczytania w kontekście przeglądarki. */
  storageState: string
}

export interface Setup {
  accounts: Record<RoleName, Account>
  /** Zadanie w przeglądzie wspólne dla testów axe i czasu reakcji (bez decyzji). */
  reviewJob: string
}

export function hasSetup(): boolean {
  return existsSync(ACCOUNTS)
}

export function saveSetup(setup: Setup) {
  mkdirSync(AUTH_DIR, { recursive: true })
  writeFileSync(ACCOUNTS, JSON.stringify(setup, null, 2))
}

export function setup(): Setup {
  const saved = JSON.parse(readFileSync(ACCOUNTS, 'utf8')) as Setup
  // Pliki sesji względem `.auth/`, żeby ten sam zapis działał też w kontenerze z Firefoksem.
  for (const account of Object.values(saved.accounts)) account.storageState = join(AUTH_DIR, basename(account.storageState))
  return saved
}

export function accounts(): Record<RoleName, Account> {
  return setup().accounts
}

function usedSteps(): Record<string, number> {
  return existsSync(STEPS) ? (JSON.parse(readFileSync(STEPS, 'utf8')) as Record<string, number>) : {}
}

/**
 * Kod TOTP z kroku czasu, którego konto jeszcze nie użyło: serwer odrzuca ponowne użycie
 * kroku (ochrona przed powtórzeniem), więc przy kolejnym logowaniu czekamy na następny.
 */
export async function totpCode(login: string, secret: string): Promise<string> {
  const steps = usedSteps()
  let step = Math.floor(Date.now() / 1000 / PERIOD_S)
  while (step <= (steps[login] ?? -1)) {
    await new Promise((resolve) => setTimeout(resolve, 1000))
    step = Math.floor(Date.now() / 1000 / PERIOD_S)
  }
  // Zapas na przejście kroku w trakcie wysyłania: kod z końcówki kroku poczeka na następny.
  if (Date.now() / 1000 - step * PERIOD_S > PERIOD_S - 3) {
    await new Promise((resolve) => setTimeout(resolve, 3500))
    step = Math.floor(Date.now() / 1000 / PERIOD_S)
  }
  mkdirSync(AUTH_DIR, { recursive: true })
  writeFileSync(STEPS, JSON.stringify({ ...usedSteps(), [login]: step }))
  return generateSync({ secret, epoch: step * PERIOD_S })
}

export async function apiContext(baseURL: string, storageState?: string): Promise<APIRequestContext> {
  return request.newContext({ baseURL, ignoreHTTPSErrors: true, storageState })
}

async function expectOk(response: Awaited<ReturnType<APIRequestContext['post']>>, what: string) {
  if (!response.ok()) throw new Error(`${what}: ${response.status()} ${await response.text()}`)
  return response
}

/** Pierwsze logowanie przez API: zmiana hasła tymczasowego i konfiguracja 2FA. */
export async function firstLogin(baseURL: string, login: string, temporary: string): Promise<Account> {
  const context = await apiContext(baseURL)
  const password = `E2e-${login}-${Math.random().toString(36).slice(2, 10)}-haslo`
  await expectOk(await context.post('/api/auth/login', { data: { login, password: temporary } }), `logowanie ${login}`)
  await expectOk(
    await context.post('/api/auth/password', { data: { current_password: temporary, new_password: password } }),
    `zmiana hasła ${login}`,
  )
  const setup = await expectOk(await context.post('/api/auth/totp/setup'), `konfiguracja 2FA ${login}`)
  const { secret } = (await setup.json()) as { secret: string }
  await expectOk(
    await context.post('/api/auth/totp/confirm', { data: { code: await totpCode(login, secret) } }),
    `potwierdzenie 2FA ${login}`,
  )
  const storageState = join(AUTH_DIR, `${login}.json`)
  await context.storageState({ path: storageState })
  await context.dispose()
  return { login, password, secret, storageState }
}

/** Zadanie z pliku wysłane przez API (porcjami, jak w przeglądarce). Zwraca identyfikator. */
export async function createJob(context: APIRequestContext, path: string, name = 'wywiad.mp4'): Promise<string> {
  const data = readFileSync(path)
  const created = await expectOk(await context.post('/api/uploads', { data: { filename: name, size: data.length } }), 'wysyłanie')
  const { id, chunk_bytes } = (await created.json()) as { id: string; chunk_bytes: number }
  for (let offset = 0; offset < data.length; offset += chunk_bytes) {
    await expectOk(
      await context.put(`/api/uploads/${id}`, {
        headers: { 'Upload-Offset': String(offset), 'Content-Type': 'application/octet-stream' },
        data: data.subarray(offset, offset + chunk_bytes),
      }),
      'porcja',
    )
  }
  await expectOk(await context.post(`/api/uploads/${id}/complete`), 'zakończenie wysyłania')
  const batch = await expectOk(
    await context.post('/api/jobs', {
      data: {
        upload_ids: [id],
        categories: ['twarze', 'tekst', 'glos'],
        text_strict_mode: false,
        language: 'auto',
        reporter_ids: [],
        retention_s: 3600,
        mask_style: 'wypelnienie',
        audio_redaction: 'bip',
      },
    }),
    'tworzenie zadania',
  )
  const { results } = (await batch.json()) as { results: { job_id: string | null; error: string | null }[] }
  if (!results[0].job_id) throw new Error(`Zadanie nie powstało: ${results[0].error}`)
  return results[0].job_id
}

interface JobState {
  status: string
  error: string | null
}

/** Czeka, aż zadanie trafi do przeglądu i podgląd będzie gotowy. */
export async function waitForReview(context: APIRequestContext, jobId: string, timeoutMs = 10 * 60_000) {
  const end = Date.now() + timeoutMs
  while (Date.now() < end) {
    const job = (await (await context.get(`/api/jobs/${jobId}`)).json()) as JobState
    if (job.status === 'blad') throw new Error(`Przetwarzanie nie powiodło się: ${job.error}`)
    if (job.status === 'do_przegladu') {
      const review = (await (await context.get(`/api/jobs/${jobId}/review`)).json()) as {
        preview: { original: boolean; result_version: number | null; version: number }
      }
      if (review.preview.original && review.preview.result_version === review.preview.version) return
    }
    await new Promise((resolve) => setTimeout(resolve, 2000))
  }
  throw new Error(`Zadanie ${jobId} nie trafiło do przeglądu w ${timeoutMs / 1000} s`)
}
