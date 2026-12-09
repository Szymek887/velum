import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import type { UserAccount } from '../../api/types'
import { expectNoAxeViolations } from '../../test/axe'
import { renderWithProviders } from '../../test/render'
import { admin, server } from '../../test/server'
import { UsersPage } from './UsersPage'

const ACCOUNTS: UserAccount[] = [
  { id: 3, login: 'admin', role: 'admin', active: true, totp_confirmed: true, locked_until: null },
  { id: 5, login: 'jan', role: 'operator', active: true, totp_confirmed: false, locked_until: '2099-01-01T10:00:00Z' },
  { id: 6, login: 'ewa', role: 'redaktor', active: false, totp_confirmed: true, locked_until: null },
]

function usersApi() {
  const calls: { method: string; path: string; body: unknown }[] = []
  const record = async (request: Request) => {
    const text = await request.text()
    calls.push({ method: request.method, path: new URL(request.url).pathname, body: text ? JSON.parse(text) : null })
  }
  server.use(
    http.get('/api/users', () => HttpResponse.json(ACCOUNTS)),
    http.post('/api/users', async ({ request }) => {
      await record(request)
      return HttpResponse.json({ id: 7, login: 'nowy', role: 'redaktor', temporary_password: 'Kx7-pQ2m-Rt9w-Lz4a' }, { status: 201 })
    }),
    http.patch('/api/users/:id', async ({ request, params }) => {
      await record(request)
      return HttpResponse.json(ACCOUNTS.find((a) => a.id === Number(params.id)))
    }),
    http.post('/api/users/:id/reset-password', async ({ request }) => {
      await record(request)
      return HttpResponse.json({ temporary_password: 'Nowe-Haslo-Tymczasowe' })
    }),
    http.post('/api/users/:id/reset-2fa', async ({ request, params }) => {
      await record(request)
      return HttpResponse.json(ACCOUNTS.find((a) => a.id === Number(params.id)))
    }),
  )
  return calls
}

function row(login: string) {
  return screen.getByRole('row', { name: new RegExp(`^${login}\\b`) })
}

describe('UsersPage (WF-03)', () => {
  it('lists accounts with role, state and 2FA', async () => {
    usersApi()
    const { container } = renderWithProviders(<UsersPage />, { me: admin })

    expect(await screen.findByRole('heading', { name: 'Konta' })).toBeInTheDocument()
    await screen.findByRole('row', { name: /^jan\b/ })
    expect(row('jan')).toHaveTextContent('Operator')
    expect(row('jan')).toHaveTextContent(/Zablokowane do/)
    expect(row('jan')).toHaveTextContent('Nieskonfigurowane')
    expect(row('ewa')).toHaveTextContent('Wyłączone')
    expect(row('admin')).toHaveTextContent('Aktywne')
    expect(row('admin')).toHaveTextContent('Skonfigurowane')
    await expectNoAxeViolations(container)
  })

  it('shows the temporary password of a new account only once', async () => {
    const calls = usersApi()
    const { user } = renderWithProviders(<UsersPage />, { me: admin })
    await screen.findByRole('row', { name: /^jan\b/ })

    await user.type(screen.getByRole('textbox', { name: 'Login' }), 'nowy')
    await user.selectOptions(screen.getByRole('combobox', { name: 'Rola' }), 'redaktor')
    await user.click(screen.getByRole('button', { name: 'Dodaj konto' }))

    const dialog = await screen.findByRole('dialog', { name: 'Konto nowy jest gotowe' })
    expect(calls[0]).toEqual({ method: 'POST', path: '/api/users', body: { login: 'nowy', role: 'redaktor' } })
    expect(dialog).toHaveTextContent('Kx7-pQ2m-Rt9w-Lz4a')
    expect(dialog).toHaveTextContent('Po zamknięciu tego okna hasła nie da się wyświetlić ponownie.')
    expect(within(dialog).getByRole('button', { name: 'Kopiuj hasło' })).toBeInTheDocument()
    await expectNoAxeViolations(document.body)

    await user.click(within(dialog).getByRole('button', { name: 'Gotowe' }))

    expect(screen.queryByText('Kx7-pQ2m-Rt9w-Lz4a')).not.toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'Login' })).toHaveValue('')
  })

  it('changes a role after confirmation', async () => {
    const calls = usersApi()
    const { user } = renderWithProviders(<UsersPage />, { me: admin })
    await screen.findByRole('row', { name: /^jan\b/ })

    await user.click(within(row('jan')).getByRole('button', { name: 'Zmień rolę' }))
    const dialog = screen.getByRole('dialog', { name: 'Zmienić rolę konta jan?' })
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Nowa rola' }), 'redaktor')
    await user.click(within(dialog).getByRole('button', { name: 'Zmień rolę' }))

    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]).toEqual({ method: 'PATCH', path: '/api/users/5', body: { role: 'redaktor' } })
  })

  it('disables and enables accounts after confirmation', async () => {
    const calls = usersApi()
    const { user } = renderWithProviders(<UsersPage />, { me: admin })
    await screen.findByRole('row', { name: /^jan\b/ })

    await user.click(within(row('ewa')).getByRole('button', { name: 'Włącz' }))
    await user.click(within(screen.getByRole('dialog', { name: 'Włączyć konto ewa?' })).getByRole('button', { name: 'Włącz konto' }))
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]).toEqual({ method: 'PATCH', path: '/api/users/6', body: { active: true } })

    await user.click(within(row('jan')).getByRole('button', { name: 'Wyłącz' }))
    const dialog = screen.getByRole('alertdialog', { name: 'Wyłączyć konto jan?' })
    expect(dialog).toHaveTextContent('Trwające sesje zostaną zakończone')
    await user.click(within(dialog).getByRole('button', { name: 'Wyłącz konto' }))
    await waitFor(() => expect(calls).toHaveLength(2))
    expect(calls[1].body).toEqual({ active: false })
  })

  it('resets the password and shows the new one once', async () => {
    const calls = usersApi()
    const { user } = renderWithProviders(<UsersPage />, { me: admin })
    await screen.findByRole('row', { name: /^jan\b/ })

    await user.click(within(row('jan')).getByRole('button', { name: 'Resetuj hasło' }))
    await user.click(within(screen.getByRole('alertdialog', { name: 'Zresetować hasło konta jan?' })).getByRole('button', { name: 'Resetuj hasło' }))

    expect(await screen.findByRole('dialog', { name: 'Nowe hasło konta jan' })).toHaveTextContent('Nowe-Haslo-Tymczasowe')
    expect(calls[0]).toMatchObject({ method: 'POST', path: '/api/users/5/reset-password' })
  })

  it('resets 2FA after confirmation', async () => {
    const calls = usersApi()
    const { user } = renderWithProviders(<UsersPage />, { me: admin })
    await screen.findByRole('row', { name: /^jan\b/ })

    await user.click(within(row('ewa')).getByRole('button', { name: 'Resetuj 2FA' }))
    await user.click(within(screen.getByRole('alertdialog', { name: 'Zresetować 2FA konta ewa?' })).getByRole('button', { name: 'Resetuj 2FA' }))

    await waitFor(() => expect(calls[0]).toMatchObject({ method: 'POST', path: '/api/users/6/reset-2fa' }))
  })

  it('does not offer to change the own role or disable the own account', async () => {
    usersApi()
    renderWithProviders(<UsersPage />, { me: admin })
    await screen.findByRole('row', { name: /^jan\b/ })

    expect(within(row('admin')).queryByRole('button', { name: 'Zmień rolę' })).not.toBeInTheDocument()
    expect(within(row('admin')).queryByRole('button', { name: 'Wyłącz' })).not.toBeInTheDocument()
    expect(row('admin')).toHaveTextContent('Twoje konto')
  })
})
