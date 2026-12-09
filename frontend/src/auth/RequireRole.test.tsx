import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { renderWithProviders } from '../test/render'
import { admin, operator } from '../test/server'
import { RequireRole } from './RequireRole'

const routes = [{ path: '/logowanie', element: <h1>Logowanie</h1> }]

describe('RequireRole', () => {
  it('renders the page for an allowed role', async () => {
    renderWithProviders(
      <RequireRole roles={['admin']}>
        <h1>Konta</h1>
      </RequireRole>,
      { me: admin, path: '/admin', route: '/admin', routes },
    )

    expect(await screen.findByRole('heading', { name: 'Konta' })).toBeInTheDocument()
  })

  it('shows no-access page for another role', async () => {
    renderWithProviders(
      <RequireRole roles={['admin']}>
        <h1>Konta</h1>
      </RequireRole>,
      { me: operator, path: '/admin', route: '/admin', routes },
    )

    expect(await screen.findByRole('heading', { name: 'Brak dostępu' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Konta' })).not.toBeInTheDocument()
  })

  it('sends anonymous users to login', async () => {
    renderWithProviders(
      <RequireRole roles={['admin']}>
        <h1>Konta</h1>
      </RequireRole>,
      { me: null, path: '/admin', route: '/admin', routes },
    )

    expect(await screen.findByRole('heading', { name: 'Logowanie' })).toBeInTheDocument()
  })
})
