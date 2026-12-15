import { act, screen } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { UNAUTHORIZED_EVENT } from '../../api/client'
import type { Me } from '../../api/types'
import { RequireRole } from '../../auth/RequireRole'
import { expectNoAxeViolations } from '../../test/axe'
import { renderWithProviders } from '../../test/render'
import { operator, server } from '../../test/server'
import { LoginPage } from './LoginPage'

const SECRET = 'JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP'

/** Serwer logowania: sesja zaczyna się po ostatnim kroku (`/api/auth/me` zwraca konto). */
function authServer(options: { first?: Next; codes?: string[]; me?: Me } = {}) {
  const state = { me: null as Me | null, calls: [] as string[] }
  const account = options.me ?? operator
  const codes = options.codes ?? ['123456']
  server.use(
    http.get('/api/auth/me', () =>
      state.me ? HttpResponse.json(state.me) : HttpResponse.json({ detail: 'Wymagane zalogowanie' }, { status: 401 }),
    ),
    http.post('/api/auth/login', async ({ request }) => {
      const body = (await request.json()) as { login: string; password: string }
      state.calls.push('login')
      if (body.password !== 'tymczasowe-haslo') {
        return HttpResponse.json({ detail: 'Nieprawidłowy login lub hasło' }, { status: 401 })
      }
      return HttpResponse.json({ next: options.first ?? 'totp' })
    }),
    http.post('/api/auth/password', async ({ request }) => {
      const body = (await request.json()) as { new_password: string }
      state.calls.push(`password:${body.new_password}`)
      return HttpResponse.json({ next: 'setup_totp' })
    }),
    http.post('/api/auth/totp/setup', () => {
      state.calls.push('setup')
      return HttpResponse.json({ secret: SECRET, otpauth_uri: `otpauth://totp/Velum:operator?secret=${SECRET}&issuer=Velum` })
    }),
    ...['/api/auth/totp', '/api/auth/totp/confirm'].map((path) =>
      http.post(path, async ({ request }) => {
        const { code } = (await request.json()) as { code: string }
        state.calls.push(`${path.endsWith('confirm') ? 'confirm' : 'totp'}:${code}`)
        if (!codes.includes(code)) return HttpResponse.json({ detail: 'Nieprawidłowy kod' }, { status: 401 })
        state.me = account
        return HttpResponse.json({ login: account.login, role: account.role })
      }),
    ),
  )
  return state
}

type Next = 'change_password' | 'setup_totp' | 'totp'

const routes = [
  { path: '/zadania', element: <h1>Lista zadań</h1> },
  {
    path: '/zadania/:id',
    element: (
      <RequireRole roles={['operator']}>
        <h1>Szczegóły zadania</h1>
      </RequireRole>
    ),
  },
]

function renderLogin(route = '/logowanie') {
  return renderWithProviders(<LoginPage />, { path: '/logowanie', route, routes })
}

describe('LoginPage', () => {
  it('logs in with password and TOTP code', async () => {
    const state = authServer()
    const { user, container } = renderLogin()

    await user.type(await screen.findByLabelText('Login'), 'operator')
    await user.type(screen.getByLabelText('Hasło'), 'tymczasowe-haslo')
    await expectNoAxeViolations(container)
    await user.click(screen.getByRole('button', { name: 'Zaloguj' }))

    const heading = await screen.findByRole('heading', { name: 'Kod z aplikacji' })
    expect(heading).toHaveFocus()
    const code = screen.getByLabelText('Kod jednorazowy')
    expect(code).toHaveAttribute('inputmode', 'numeric')
    expect(code).toHaveAttribute('autocomplete', 'one-time-code')
    await expectNoAxeViolations(container)
    await user.type(code, '123456')
    await user.click(screen.getByRole('button', { name: 'Potwierdź' }))

    expect(await screen.findByRole('heading', { name: 'Lista zadań' })).toBeInTheDocument()
    expect(state.calls).toEqual(['login', 'totp:123456'])
  })

  it('shows the error from the server next to the password', async () => {
    authServer()
    const { user } = renderLogin()

    await user.type(await screen.findByLabelText('Login'), 'operator')
    await user.type(screen.getByLabelText('Hasło'), 'zle-haslo')
    await user.click(screen.getByRole('button', { name: 'Zaloguj' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Nieprawidłowy login lub hasło')
    expect(screen.getByLabelText('Hasło')).toHaveAccessibleDescription('Nieprawidłowy login lub hasło')
  })

  it('rejects a wrong code, then accepts the right one (T-01)', async () => {
    const state = authServer({ codes: ['654321'] })
    const { user } = renderLogin()

    await user.type(await screen.findByLabelText('Login'), 'operator')
    await user.type(screen.getByLabelText('Hasło'), 'tymczasowe-haslo')
    await user.click(screen.getByRole('button', { name: 'Zaloguj' }))
    const code = await screen.findByLabelText('Kod jednorazowy')
    await user.type(code, '111111')
    await user.click(screen.getByRole('button', { name: 'Potwierdź' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Nieprawidłowy kod')
    expect(code).toHaveAttribute('aria-invalid', 'true')
    expect(code).toHaveValue('')
    expect(code).toHaveFocus()

    await user.type(code, '654321')
    await user.click(screen.getByRole('button', { name: 'Potwierdź' }))

    expect(await screen.findByRole('heading', { name: 'Lista zadań' })).toBeInTheDocument()
    expect(state.calls).toEqual(['login', 'totp:111111', 'totp:654321'])
  })

  it('shows when a locked account can try again', async () => {
    authServer()
    server.use(
      http.post('/api/auth/totp', () =>
        HttpResponse.json({ detail: 'Konto zablokowane', locked_until: '2026-12-09T13:20:00Z' }, { status: 423 }),
      ),
    )
    const { user } = renderLogin()

    await user.type(await screen.findByLabelText('Login'), 'operator')
    await user.type(screen.getByLabelText('Hasło'), 'tymczasowe-haslo')
    await user.click(screen.getByRole('button', { name: 'Zaloguj' }))
    await user.type(await screen.findByLabelText('Kod jednorazowy'), '000000')
    await user.click(screen.getByRole('button', { name: 'Potwierdź' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Konto jest zablokowane po zbyt wielu próbach. Spróbuj ponownie po 14:20.',
    )
    expect(await screen.findByRole('heading', { name: 'Logowanie' })).toBeInTheDocument()
  })

  it('completes the first login: new password and 2FA setup (T-21)', async () => {
    const state = authServer({ first: 'change_password' })
    const { user, container } = renderLogin()

    await user.type(await screen.findByLabelText('Login'), 'operator')
    await user.type(screen.getByLabelText('Hasło'), 'tymczasowe-haslo')
    await user.click(screen.getByRole('button', { name: 'Zaloguj' }))

    expect(await screen.findByRole('heading', { name: 'Ustaw własne hasło' })).toHaveFocus()
    expect(screen.getByLabelText('Nowe hasło')).toHaveAccessibleDescription(/Co najmniej 12 znaków/)
    await expectNoAxeViolations(container)
    await user.type(screen.getByLabelText('Obecne hasło (tymczasowe)'), 'tymczasowe-haslo')
    await user.type(screen.getByLabelText('Nowe hasło'), 'krotkie')
    await user.type(screen.getByLabelText('Powtórz nowe hasło'), 'inne')
    await user.click(screen.getByRole('button', { name: 'Zmień hasło' }))

    expect(screen.getByLabelText('Nowe hasło')).toHaveAccessibleDescription(/Hasło jest za krótkie/)
    expect(screen.getByLabelText('Powtórz nowe hasło')).toHaveAccessibleDescription('Hasła się różnią')
    expect(state.calls).toEqual(['login'])

    await user.clear(screen.getByLabelText('Nowe hasło'))
    await user.type(screen.getByLabelText('Nowe hasło'), 'dlugie-haslo-redakcji')
    await user.clear(screen.getByLabelText('Powtórz nowe hasło'))
    await user.type(screen.getByLabelText('Powtórz nowe hasło'), 'dlugie-haslo-redakcji')
    await user.click(screen.getByRole('button', { name: 'Zmień hasło' }))

    expect(await screen.findByRole('heading', { name: 'Włącz logowanie dwuskładnikowe' })).toHaveFocus()
    const qr = await screen.findByRole('img', { name: 'Kod QR do zeskanowania aplikacją uwierzytelniającą' })
    expect(qr.getAttribute('src')).toMatch(/^data:image\/svg\+xml/)
    expect(screen.getByText('JBSW Y3DP EHPK 3PXP JBSW Y3DP EHPK 3PXP')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Kopiuj klucz' })).toBeInTheDocument()
    await expectNoAxeViolations(container)

    await user.type(screen.getByLabelText('Kod jednorazowy'), '123456')
    await user.click(screen.getByRole('button', { name: 'Włącz i zaloguj' }))

    expect(await screen.findByRole('heading', { name: 'Lista zadań' })).toBeInTheDocument()
    expect(state.calls).toEqual(['login', 'password:dlugie-haslo-redakcji', 'setup', 'confirm:123456'])
  })

  it('returns to the page where the session expired', async () => {
    const state = authServer()
    state.me = operator
    const { user } = renderWithProviders(<LoginPage />, { path: '/logowanie', route: '/zadania/abc', routes })
    expect(await screen.findByRole('heading', { name: 'Szczegóły zadania' })).toBeInTheDocument()

    state.me = null
    act(() => {
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
    })

    expect(await screen.findByText('Sesja wygasła. Zaloguj się ponownie, żeby wrócić do pracy.')).toBeInTheDocument()
    await user.type(screen.getByLabelText('Login'), 'operator')
    await user.type(screen.getByLabelText('Hasło'), 'tymczasowe-haslo')
    await user.click(screen.getByRole('button', { name: 'Zaloguj' }))
    await user.type(await screen.findByLabelText('Kod jednorazowy'), '123456')
    await user.click(screen.getByRole('button', { name: 'Potwierdź' }))

    expect(await screen.findByRole('heading', { name: 'Szczegóły zadania' })).toBeInTheDocument()
  })

  it('sends a logged-in user to the start page', async () => {
    const state = authServer()
    state.me = operator
    renderLogin()

    expect(await screen.findByRole('heading', { name: 'Lista zadań' })).toBeInTheDocument()
  })
})
