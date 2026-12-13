import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Me } from '../../api/types'
import { UNAUTHORIZED_EVENT } from '../../api/client'
import { expectNoAxeViolations } from '../../test/axe'
import { mockApi } from '../../test/mockApi'
import { renderApp } from '../../test/renderApp'

vi.mock('qrcode', () => ({ default: { toDataURL: vi.fn(async () => 'data:image/png;base64,AAAA') } }))

afterEach(() => {
  vi.unstubAllGlobals()
})

const REDAKTOR: Me = { id: 2, login: 'jan.k', role: 'redaktor' }

/** Sesja po stronie atrapy: ``/me`` zwraca użytkownika dopiero po udanym logowaniu. */
function session(user: Me, firstStep: 'totp' | 'change_password' = 'totp') {
  let logged = false
  const api = mockApi({
    'GET /api/auth/me': () => (logged ? { body: user } : { status: 401, body: { detail: 'Wymagane zalogowanie' } }),
    'POST /api/auth/login': ({ body }) =>
      (body as { password: string }).password === 'dobre-haslo'
        ? { body: { next: firstStep } }
        : { status: 401, body: { detail: 'Nieprawidłowy login lub hasło' } },
    'POST /api/auth/totp': ({ body }) => {
      if ((body as { code: string }).code !== '123456') return { status: 401, body: { detail: 'Nieprawidłowy kod' } }
      logged = true
      return { body: { login: user.login, role: user.role } }
    },
    'POST /api/auth/password': { body: { next: 'setup_totp' } },
    'POST /api/auth/totp/setup': { body: { secret: 'JBSWY3DPEHPK3PXP', otpauth_uri: 'otpauth://totp/Velum:jan.k?secret=JBSWY3DPEHPK3PXP' } },
    'POST /api/auth/totp/confirm': () => {
      logged = true
      return { body: { login: user.login, role: user.role } }
    },
    'POST /api/auth/logout': () => {
      logged = false
      return { status: 204 }
    },
    'GET /api/jobs': { body: { items: [], total: 0 } },
  })
  return { api, setLogged: (value: boolean) => (logged = value) }
}

async function signIn(password = 'dobre-haslo') {
  const user = userEvent.setup()
  await user.type(await screen.findByLabelText('Login'), 'jan.k')
  await user.type(screen.getByLabelText('Hasło'), password)
  await user.click(screen.getByRole('button', { name: 'Dalej' }))
  return user
}

describe('logowanie', () => {
  it('redirects to login, then signs in with TOTP and returns to the requested page', async () => {
    session(REDAKTOR)
    const { container, router } = renderApp('/zadania')

    expect(await screen.findByRole('heading', { name: 'Logowanie' })).toBeInTheDocument()
    await expectNoAxeViolations(container)
    const user = await signIn()
    await user.type(await screen.findByLabelText('Kod z aplikacji uwierzytelniającej'), '123 456')
    await user.click(screen.getByRole('button', { name: 'Zaloguj' }))

    expect(await screen.findByRole('heading', { level: 1, name: 'Zadania' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/zadania')
  })

  it('shows the server message for a wrong password and a wrong code', async () => {
    session(REDAKTOR)
    renderApp('/')

    await signIn('zle')
    expect(await screen.findByText('Nieprawidłowy login lub hasło')).toBeInTheDocument()

    const user = await signIn()
    await user.type(await screen.findByLabelText('Kod z aplikacji uwierzytelniającej'), '000000')
    await user.click(screen.getByRole('button', { name: 'Zaloguj' }))
    expect(await screen.findByText('Nieprawidłowy kod')).toBeInTheDocument()
  })

  it('shows when a locked account can try again', async () => {
    const api = mockApi({
      'GET /api/auth/me': { status: 401, body: { detail: 'Wymagane zalogowanie' } },
      'POST /api/auth/login': { body: { next: 'totp' } },
      'POST /api/auth/totp': {
        status: 423,
        body: { detail: 'Konto zablokowane', locked_until: '2026-12-13T11:20:00Z' },
      },
    })
    renderApp('/')
    const user = await signIn()
    await user.type(await screen.findByLabelText('Kod z aplikacji uwierzytelniającej'), '111111')
    await user.click(screen.getByRole('button', { name: 'Zaloguj' }))

    expect(await screen.findByText(/Spróbuj ponownie po 13\.12\.2026, 12:20/)).toBeInTheDocument()
    expect(api.callsTo('POST', '/api/auth/totp')).toHaveLength(1)
  })

  it('first login: password change, then TOTP setup with a local QR code', async () => {
    const { api } = session(REDAKTOR, 'change_password')
    const { container } = renderApp('/')
    const user = await signIn()

    expect(await screen.findByRole('heading', { name: 'Ustaw własne hasło' })).toBeInTheDocument()
    await user.type(screen.getByLabelText('Hasło tymczasowe'), 'tymczasowe-1')
    await user.type(screen.getByLabelText('Nowe hasło'), 'krotkie')
    expect(screen.getByText('Hasło musi mieć od 12 do 128 znaków')).toBeInTheDocument()
    await user.clear(screen.getByLabelText('Nowe hasło'))
    await user.type(screen.getByLabelText('Nowe hasło'), 'trzy dlugie slowa')
    await user.type(screen.getByLabelText('Powtórz nowe hasło'), 'trzy dlugie slowa')
    await user.click(screen.getByRole('button', { name: 'Zmień hasło' }))

    expect(await screen.findByRole('img', { name: /Kod QR/ })).toBeInTheDocument()
    expect(screen.getByText('JBSW Y3DP EHPK 3PXP')).toBeInTheDocument()
    await expectNoAxeViolations(container)
    await user.type(screen.getByLabelText('Kod z aplikacji uwierzytelniającej'), '654321')
    await user.click(screen.getByRole('button', { name: 'Potwierdź i zaloguj' }))

    expect(await screen.findByRole('heading', { level: 1, name: 'Zadania' })).toBeInTheDocument()
    expect(api.callsTo('POST', '/api/auth/totp/setup')).toHaveLength(1)
    expect(api.callsTo('POST', '/api/auth/password')[0].body).toEqual({
      current_password: 'tymczasowe-1',
      new_password: 'trzy dlugie slowa',
    })
    // Sekret TOTP nie trafia do pamięci przeglądarki.
    expect(JSON.stringify({ ...window.localStorage, ...window.sessionStorage })).not.toContain('JBSWY3DP')
  })
})

describe('sesja i role', () => {
  it('returns to login with a message when the session expires', async () => {
    const { setLogged } = session(REDAKTOR)
    setLogged(true)
    renderApp('/zadania')
    expect(await screen.findByRole('heading', { level: 1, name: 'Zadania' })).toBeInTheDocument()

    setLogged(false)
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))

    expect(await screen.findByText('Sesja wygasła. Zaloguj się ponownie.')).toBeInTheDocument()
  })

  it('logs out', async () => {
    const { api, setLogged } = session(REDAKTOR)
    setLogged(true)
    const { router } = renderApp('/zadania')
    await userEvent.click(await screen.findByRole('button', { name: 'Wyloguj' }))

    await waitFor(() => expect(router.state.location.pathname).toBe('/logowanie'))
    expect(api.callsTo('POST', '/api/auth/logout')).toHaveLength(1)
  })

  it('operator does not see administration and is refused there', async () => {
    const { setLogged } = session({ id: 3, login: 'ola', role: 'operator' })
    setLogged(true)
    renderApp('/admin/uzytkownicy')

    expect(await screen.findByRole('heading', { name: 'Brak dostępu' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Użytkownicy' })).not.toBeInTheDocument()
  })

  it('sends each role to its start page', async () => {
    const { setLogged } = session({ id: 1, login: 'admin', role: 'admin' })
    setLogged(true)
    const { router } = renderApp('/')

    await waitFor(() => expect(router.state.location.pathname).toBe('/admin/uzytkownicy'))
  })
})
