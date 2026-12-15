import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { expectNoAxeViolations } from '../test/axe'
import { renderWithProviders } from '../test/render'
import { admin, iod, operator, redaktor, server } from '../test/server'
import type { Me } from '../api/types'
import { AppShell } from './AppShell'

function shell(me: Me) {
  return renderWithProviders(
    <AppShell>
      <h1>Treść</h1>
    </AppShell>,
    { me },
  )
}

async function navLinks() {
  const nav = await screen.findByRole('navigation', { name: 'Główna' })
  return within(nav)
    .getAllByRole('link')
    .map((link) => link.textContent)
}

describe('AppShell', () => {
  it.each([
    [operator, ['Zadania', 'Nowe zadanie']],
    [redaktor, ['Zadania', 'Nowe zadanie']],
    [admin, ['Konta', 'Retencja', 'Reporterzy', 'Dziennik audytu']],
    [iod, ['Dziennik audytu']],
  ])('shows navigation for %s', async (me, expected) => {
    shell(me)

    expect(await navLinks()).toEqual(expected)
  })

  it('starts with a skip link to the main content', async () => {
    const { user } = shell(operator)
    await screen.findByText('operator')

    await user.tab()

    const skip = screen.getByRole('link', { name: 'Przejdź do treści' })
    expect(skip).toHaveFocus()
    expect(skip).toHaveAttribute('href', '#tresc')
    expect(screen.getByRole('main')).toHaveAttribute('id', 'tresc')
  })

  it('logs out', async () => {
    let loggedOut = false
    server.use(
      http.post('/api/auth/logout', () => {
        loggedOut = true
        return new HttpResponse(null, { status: 204 })
      }),
    )
    const { user } = shell(redaktor)

    await user.click(await screen.findByRole('button', { name: 'Wyloguj' }))

    expect(loggedOut).toBe(true)
  })

  it('has no axe violations', async () => {
    const { container } = shell(admin)
    await screen.findByText('admin')

    await expectNoAxeViolations(container)
  })
})
