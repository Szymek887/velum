import type { FullConfig } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { apiContext, createJob, E2E_DIR, firstLogin, hasSetup, MEDIA, saveSetup, waitForReview, type Account, type RoleName } from './accounts.ts'

const REPO = join(E2E_DIR, '..', '..')

async function waitReady(baseURL: string) {
  const context = await apiContext(baseURL)
  const end = Date.now() + 120_000
  try {
    while (Date.now() < end) {
      const response = await context.get('/api/health/ready').catch(() => null)
      if (response?.ok()) return
      await new Promise((resolve) => setTimeout(resolve, 2000))
    }
    throw new Error(`Stos pod ${baseURL} nie odpowiada: uruchom go (e2e/README.md)`)
  } finally {
    await context.dispose()
  }
}

/** Konto administratora z wiersza poleceń, jak przy pierwszym uruchomieniu (README). */
function createAdmin(login: string): string {
  // E2E_COMPOSE: dodatkowe argumenty `docker compose`, np. `-p velum-e2e -f docker-compose.yml`.
  const compose = (process.env.E2E_COMPOSE ?? '').split(' ').filter(Boolean)
  const output = execFileSync('docker', ['compose', ...compose, 'exec', '-T', 'backend', 'python', '-m', 'app.cli', 'create-admin', login], {
    cwd: REPO,
    encoding: 'utf8',
  })
  const match = /: (\S+)\s*$/.exec(output.trim())
  if (!match) throw new Error(`Nie odczytano hasła tymczasowego administratora:\n${output}`)
  return match[1]
}

/**
 * Przygotowanie przed testami: stos gotowy, materiał z twarzami, nowe konta wszystkich ról
 * (unikalne loginy w każdym uruchomieniu) z zapisanymi sesjami i jedno zadanie w przeglądzie.
 */
export default async function globalSetup(config: FullConfig) {
  const baseURL = config.projects[0].use.baseURL ?? 'https://localhost'
  await waitReady(baseURL)
  // E2E_REUSE_SETUP=1: konta i zadanie z poprzedniego uruchomienia (sesje wygasają po 30 min bez aktywności).
  if (process.env.E2E_REUSE_SETUP && hasSetup()) return
  if (!existsSync(MEDIA)) {
    execFileSync('uv', ['run', 'python', 'frontend/e2e/make_media.py', MEDIA], { cwd: REPO, stdio: 'inherit' })
  }

  const run = Date.now().toString(36)
  const adminLogin = `e2e-admin-${run}`
  const admin = await firstLogin(baseURL, adminLogin, createAdmin(adminLogin))
  const context = await apiContext(baseURL, admin.storageState)
  const created: Partial<Record<RoleName, Account>> = { admin }
  for (const role of ['operator', 'redaktor', 'iod'] as const) {
    const login = `e2e-${role}-${run}`
    const response = await context.post('/api/users', { data: { login, role } })
    if (!response.ok()) throw new Error(`Konto ${login}: ${response.status()} ${await response.text()}`)
    const { temporary_password } = (await response.json()) as { temporary_password: string }
    created[role] = await firstLogin(baseURL, login, temporary_password)
  }
  await context.dispose()

  const operator = await apiContext(baseURL, created.operator!.storageState)
  const reviewJob = await createJob(operator, MEDIA, `przeglad-${run}.mp4`)
  await waitForReview(operator, reviewJob)
  await operator.dispose()
  saveSetup({ accounts: created as Record<RoleName, Account>, reviewJob })
}
