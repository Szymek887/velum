import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { expectNoAxeViolations } from './test/axe'
import { mockApi } from './test/mockApi'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('App', () => {
  it('starts on the login page when there is no session', async () => {
    mockApi({ 'GET /api/auth/me': { status: 401, body: { detail: 'Wymagane zalogowanie' } } })
    const { container } = render(<App />)

    expect(await screen.findByRole('heading', { level: 1, name: 'Velum' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Logowanie' })).toBeInTheDocument()
    await expectNoAxeViolations(container)
  })
})
