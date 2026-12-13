import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it } from 'vitest'
import type { AuditEntry, UserOut } from '../../api/types'
import { expectNoAxeViolations } from '../../test/axe'
import { type MockCall, mockApi } from '../../test/mockApi'
import { renderApp } from '../../test/renderApp'
import { describeDetails, describeObject } from './auditText'

const ME = (role: 'admin' | 'iod' = 'admin') => ({
  'GET /api/auth/me': { body: { id: 1, login: 'szef', role } },
})

const USERS: UserOut[] = [
  { id: 1, login: 'szef', role: 'admin', active: true, totp_confirmed: true, locked_until: null },
  { id: 2, login: 'jan.k', role: 'redaktor', active: true, totp_confirmed: true, locked_until: null },
  { id: 3, login: 'ola', role: 'operator', active: false, totp_confirmed: false, locked_until: null },
]

afterEach(() => {
  localStorage.clear()
  sessionStorage.clear()
})

describe('użytkownicy', () => {
  const setup = (extra: Parameters<typeof mockApi>[0] = {}) => {
    const api = mockApi({ ...ME(), 'GET /api/users': { body: USERS }, ...extra })
    return { api, ...renderApp('/admin/uzytkownicy') }
  }
  const row = async (login: string) => {
    await screen.findByRole('table', { name: 'Użytkownicy' })
    const rows = screen.getAllByRole('row') as HTMLTableRowElement[]
    return within(rows.find((r) => r.cells[0]?.textContent?.replace(' (Ty)', '') === login) as HTMLElement)
  }

  it('lists accounts; the admin cannot change or block their own account', async () => {
    setup()
    const self = await row('szef')
    expect(self.getByRole('combobox', { name: 'Rola użytkownika szef' })).toBeDisabled()
    expect(self.queryByRole('button')).toBeNull()
    const ola = await row('ola')
    expect(ola.getByText('Zablokowane przez administratora')).toBeInTheDocument()
    expect(ola.getByText('Nieskonfigurowana')).toBeInTheDocument()
    expect(ola.getByRole('button', { name: 'Odblokuj ola' })).toBeInTheDocument()
  })

  it('creates an account and shows the temporary password once', async () => {
    const user = userEvent.setup()
    const { api } = setup({
      'POST /api/users': ({ body }: MockCall) => ({
        status: 201,
        body: { id: 9, ...(body as object), temporary_password: 'Tymczasowe-Haslo-123' },
      }),
    })
    await user.click(await screen.findByRole('button', { name: 'Dodaj użytkownika' }))
    const form = within(screen.getByRole('dialog', { name: 'Nowy użytkownik' }))
    await user.type(form.getByLabelText('Login'), 'ab')
    await user.click(form.getByRole('button', { name: 'Utwórz konto' }))
    expect(form.getByText(/Login: 3–64 znaki/)).toBeInTheDocument()
    expect(api.callsTo('POST', '/api/users')).toHaveLength(0)

    await user.clear(form.getByLabelText('Login'))
    await user.type(form.getByLabelText('Login'), 'Nowa.Osoba')
    await user.selectOptions(form.getByLabelText('Rola'), 'redaktor')
    expect(form.getByText('Uprawnienia: przegląda wyniki analizy, poprawia i zatwierdza.')).toBeInTheDocument()
    await user.click(form.getByRole('button', { name: 'Utwórz konto' }))

    const secret = within(await screen.findByRole('dialog', { name: 'Hasło tymczasowe' }))
    expect(api.callsTo('POST', '/api/users')[0].body).toEqual({ login: 'nowa.osoba', role: 'redaktor' })
    expect(secret.getByText('Tymczasowe-Haslo-123')).toBeInTheDocument()
    expect(secret.getByText(/ustawić własne hasło i weryfikację dwuetapową/)).toBeInTheDocument()
    await user.click(secret.getByRole('button', { name: 'Gotowe' }))
    expect(screen.queryByText('Tymczasowe-Haslo-123')).toBeNull()
    expect(localStorage.length + sessionStorage.length).toBe(0)
  })

  it('changes a role and reports a refused change', async () => {
    const user = userEvent.setup()
    let refuse = false
    const { api } = setup({
      'PATCH /api/users/2': ({ body }: MockCall) =>
        refuse
          ? { status: 409, body: { detail: 'Odmowa' } }
          : { body: { ...USERS[1], ...(body as object) } },
    })
    const jan = await row('jan.k')
    await user.selectOptions(jan.getByRole('combobox', { name: 'Rola użytkownika jan.k' }), 'operator')
    expect(await screen.findByText('Zmieniono rolę jan.k: operator.')).toBeInTheDocument()
    expect(api.callsTo('PATCH', '/api/users/2')[0].body).toEqual({ role: 'operator' })

    refuse = true
    await user.selectOptions(jan.getByRole('combobox', { name: 'Rola użytkownika jan.k' }), 'admin')
    expect(await screen.findByText('Odmowa')).toBeInTheDocument()
    expect(jan.getByRole('combobox', { name: 'Rola użytkownika jan.k' })).toHaveValue('operator')
  })

  it('blocks an account and resets a password only after confirmation', async () => {
    const user = userEvent.setup()
    const { api } = setup({
      'PATCH /api/users/2': { body: { ...USERS[1], active: false } },
      'POST /api/users/2/reset-password': { body: { temporary_password: 'Nowe-Haslo-456' } },
    })
    const jan = await row('jan.k')
    await user.click(jan.getByRole('button', { name: 'Zablokuj jan.k' }))
    await user.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Anuluj' }))
    expect(api.callsTo('PATCH', '/api/users/2')).toHaveLength(0)

    await user.click(jan.getByRole('button', { name: 'Zablokuj jan.k' }))
    await user.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Zablokuj' }))
    expect(await jan.findByText('Zablokowane przez administratora')).toBeInTheDocument()
    expect(api.callsTo('PATCH', '/api/users/2')[0].body).toEqual({ active: false })

    await user.click(jan.getByRole('button', { name: 'Resetuj hasło jan.k' }))
    await user.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Resetuj hasło' }))
    const secret = within(await screen.findByRole('dialog', { name: 'Hasło tymczasowe' }))
    expect(secret.getByText('Nowe-Haslo-456')).toBeInTheDocument()
    expect(secret.getByText(/Sesje tego konta zostały zakończone/)).toBeInTheDocument()
  })

  it('has no accessibility violations', async () => {
    const { container } = setup()
    await screen.findByRole('table')
    await expectNoAxeViolations(container)
  })
})

describe('retencja', () => {
  const RETENTION = { default_retention_s: 86400, max_retention_s: 604800, min_retention_s: 5, limit_retention_s: 604800 }

  it('shows periods in the largest whole unit and saves them in seconds', async () => {
    const user = userEvent.setup()
    const api = mockApi({
      ...ME(),
      'GET /api/settings/retention': { body: RETENTION },
      'PUT /api/settings/retention': ({ body }: MockCall) => ({ body: { ...RETENTION, ...(body as object) } }),
    })
    renderApp('/admin/retencja')
    const def = within(await screen.findByRole('group', { name: 'Okres domyślny' }))
    expect(def.getByLabelText('Okres')).toHaveValue(1)
    expect(def.getByLabelText('Jednostka')).toHaveValue('86400')

    const max = within(screen.getByRole('group', { name: 'Okres maksymalny' }))
    await user.type(max.getByLabelText('Okres'), '0')
    await user.click(screen.getByRole('button', { name: 'Zapisz' }))
    expect(max.getByText('Podaj okres od 5 s do 7 d.')).toBeInTheDocument()

    await user.clear(max.getByLabelText('Okres'))
    await user.type(max.getByLabelText('Okres'), '2')
    await user.clear(def.getByLabelText('Okres'))
    await user.type(def.getByLabelText('Okres'), '3')
    await user.click(screen.getByRole('button', { name: 'Zapisz' }))
    expect(def.getByText('Domyślny okres nie może być dłuższy niż maksymalny.')).toBeInTheDocument()
    expect(api.callsTo('PUT', '/api/settings/retention')).toHaveLength(0)

    await user.clear(max.getByLabelText('Okres'))
    await user.type(max.getByLabelText('Okres'), '7')
    await user.clear(def.getByLabelText('Okres'))
    await user.type(def.getByLabelText('Okres'), '36')
    await user.selectOptions(def.getByLabelText('Jednostka'), '3600')
    await user.click(screen.getByRole('button', { name: 'Zapisz' }))
    expect(await screen.findByText('Zapisano ustawienia retencji.')).toBeInTheDocument()
    expect(api.callsTo('PUT', '/api/settings/retention')[0].body).toEqual({
      default_retention_s: 129600,
      max_retention_s: 604800,
    })
  })

  it('has no accessibility violations', async () => {
    mockApi({ ...ME(), 'GET /api/settings/retention': { body: RETENTION } })
    const { container } = renderApp('/admin/retencja')
    await screen.findByRole('group', { name: 'Okres domyślny' })
    await expectNoAxeViolations(container)
  })
})

describe('dziennik audytu', () => {
  const entry = (id: number, overrides: Partial<AuditEntry> = {}): AuditEntry => ({
    id,
    user_id: 2,
    action: 'job.approved',
    object_type: 'job',
    object_id: '0b6f3a52-1d1e-4a77-9a55-2bb0e2f5d001',
    details: {},
    ip: '10.0.0.7',
    created_at: '2026-12-13T10:00:00Z',
    ...overrides,
  })
  const page = (n: number, total = 120) => ({
    items: Array.from({ length: n }, (_, i) => entry(1000 - i)),
    total,
  })

  it('describes objects and details without dumping raw JSON', () => {
    expect(describeObject(entry(1))).toBe('zadanie 0b6f3a52')
    expect(describeObject({ object_type: 'user', object_id: '3' })).toBe('konto 3')
    expect(describeDetails({ role: { old: 'operator', new: 'admin' }, active: false })).toBe(
      'rola: operator → administrator; aktywne: nie',
    )
    expect(describeDetails({ track_id: 7, enabled: true })).toBe('ścieżka: 7; maska włączona: tak')
    expect(describeDetails({})).toBe('—')
  })

  it('shows logins to the admin, filters by event and pages through entries', async () => {
    const user = userEvent.setup()
    const api = mockApi({
      ...ME(),
      'GET /api/users': { body: USERS },
      'GET /api/audit': ({ path }: MockCall) => ({ body: path.includes('offset=50') ? page(50) : page(50) }),
    })
    const { router } = renderApp('/admin/audyt')
    const table = await screen.findByRole('table', { name: 'Wpisy dziennika audytu' })
    await waitFor(() => expect(within(table).getAllByText('jan.k').length).toBeGreaterThan(0))
    expect(within(table).getAllByText('Zatwierdzenie')).toHaveLength(50)
    expect(screen.getByText('Wpisów: 120')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Następna' }))
    await waitFor(() => expect(router.state.location.search).toBe('?strona=2'))
    expect(api.calls.some((c) => c.path === '/api/audit?limit=50&offset=50')).toBe(true)

    await user.selectOptions(screen.getByLabelText('Zdarzenie'), 'review.track_updated')
    await user.selectOptions(screen.getByLabelText('Użytkownik'), '2')
    await user.click(screen.getByRole('button', { name: 'Filtruj' }))
    await waitFor(() => expect(router.state.location.search).toBe('?akcja=review.track_updated&uzytkownik=2'))
    expect(api.calls.at(-1)?.path).toBe('/api/audit?action=review.track_updated&user_id=2&limit=50&offset=0')
  })

  it('lets the data protection officer read the log without the account list', async () => {
    const api = mockApi({ ...ME('iod'), 'GET /api/audit': { body: page(3, 3) } })
    renderApp('/admin/audyt')
    const table = await screen.findByRole('table', { name: 'Wpisy dziennika audytu' })
    expect(within(table).getAllByText('użytkownik #2')).toHaveLength(3)
    expect(screen.getByRole('spinbutton', { name: 'Numer użytkownika' })).toBeInTheDocument()
    expect(api.callsTo('GET', '/api/users')).toHaveLength(0)
    expect(screen.queryByRole('navigation', { name: 'Strony dziennika' })).toBeNull()
  })

  it('keeps the data protection officer out of account management', async () => {
    mockApi({ ...ME('iod') })
    renderApp('/admin/uzytkownicy')
    expect(await screen.findByText('Brak dostępu')).toBeInTheDocument()
  })

  it('has no accessibility violations', async () => {
    mockApi({ ...ME(), 'GET /api/users': { body: USERS }, 'GET /api/audit': { body: page(5, 5) } })
    const { container } = renderApp('/admin/audyt')
    await screen.findByRole('table', { name: 'Wpisy dziennika audytu' })
    await expectNoAxeViolations(container)
  })
})
