import { screen, waitFor } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { expectNoAxeViolations } from '../../test/axe'
import { renderWithProviders } from '../../test/render'
import { admin, server } from '../../test/server'
import { RetentionPage } from './RetentionPage'

const SETTINGS = { default_retention_s: 259200, max_retention_s: 604800, min_retention_s: 5, limit_retention_s: 604800 }

function retentionApi(status = 200) {
  const sent: unknown[] = []
  server.use(
    http.get('/api/settings/retention', () => HttpResponse.json(SETTINGS)),
    http.put('/api/settings/retention', async ({ request }) => {
      const body = await request.json()
      sent.push(body)
      if (status === 422) {
        return HttpResponse.json({ detail: 'Retencja: 5 s ≤ domyślna ≤ maksymalna ≤ 604800 s' }, { status: 422 })
      }
      return HttpResponse.json({ ...SETTINGS, ...(body as object) })
    }),
  )
  return sent
}

describe('RetentionPage (WF-39, T-27)', () => {
  it('shows the current retention with units', async () => {
    retentionApi()
    const { container } = renderWithProviders(<RetentionPage />, { me: admin })

    const amount = await screen.findByRole('spinbutton', { name: 'Domyślna retencja' })
    expect(amount).toHaveValue(3)
    expect(screen.getByRole('combobox', { name: 'Jednostka: domyślna retencja' })).toHaveValue('dni')
    expect(screen.getByRole('spinbutton', { name: 'Maksymalna retencja' })).toHaveValue(7)
    expect(screen.getByText('Dozwolony zakres: od 5 sekund do 7 dni.')).toBeInTheDocument()
    await expectNoAxeViolations(container)
  })

  it('saves the retention in seconds', async () => {
    const sent = retentionApi()
    const { user } = renderWithProviders(<RetentionPage />, { me: admin })
    const amount = await screen.findByRole('spinbutton', { name: 'Domyślna retencja' })

    await user.clear(amount)
    await user.type(amount, '36')
    await user.selectOptions(screen.getByRole('combobox', { name: 'Jednostka: domyślna retencja' }), 'godziny')
    await user.click(screen.getByRole('button', { name: 'Zapisz retencję' }))

    await waitFor(() => expect(sent).toEqual([{ default_retention_s: 129600, max_retention_s: 604800 }]))
    expect(await screen.findByText('Zapisano retencję')).toBeInTheDocument()
  })

  it('shows the validation message from the server', async () => {
    retentionApi(422)
    const { user } = renderWithProviders(<RetentionPage />, { me: admin })
    const amount = await screen.findByRole('spinbutton', { name: 'Domyślna retencja' })

    await user.clear(amount)
    await user.type(amount, '8')
    await user.click(screen.getByRole('button', { name: 'Zapisz retencję' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Retencja: 5 s ≤ domyślna ≤ maksymalna ≤ 604800 s')
  })

  it('requires whole positive numbers', async () => {
    const sent = retentionApi()
    const { user } = renderWithProviders(<RetentionPage />, { me: admin })
    const amount = await screen.findByRole('spinbutton', { name: 'Maksymalna retencja' })

    await user.clear(amount)
    await user.click(screen.getByRole('button', { name: 'Zapisz retencję' }))

    expect(screen.getByRole('alert')).toHaveTextContent('Wpisz liczbę całkowitą większą od zera.')
    expect(sent).toHaveLength(0)
  })
})
