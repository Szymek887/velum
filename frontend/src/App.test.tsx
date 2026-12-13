import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import App from './App'
import { expectNoAxeViolations } from './test/axe'

describe('App', () => {
  it('renders the start page without accessibility violations', async () => {
    const { container } = render(<App />)

    expect(screen.getByRole('heading', { level: 1, name: 'Velum' })).toBeInTheDocument()
    await expectNoAxeViolations(container)
  })
})
