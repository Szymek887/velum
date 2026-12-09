import { screen } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { makeJob } from '../test/jobs'
import { renderWithProviders } from '../test/render'
import { redaktor, server } from '../test/server'
import { useJobNotifications } from './useJobNotifications'

function Probe() {
  useJobNotifications({ activeMs: 30, idleMs: 30 })
  return <h1>Strona</h1>
}

describe('useJobNotifications', () => {
  it('announces when a job leaves processing', async () => {
    let call = 0
    server.use(
      http.get('/api/jobs', () => {
        call += 1
        const items = call === 1 ? [makeJob({ id: 'a', status: 'analiza' }), makeJob({ id: 'b', status: 'eksport', source: 'sonda.mov' })] : []
        return HttpResponse.json({ items, total: items.length })
      }),
      http.get('/api/jobs/a', () => HttpResponse.json(makeJob({ id: 'a', status: 'do_przegladu' }))),
      http.get('/api/jobs/b', () => HttpResponse.json(makeJob({ id: 'b', status: 'blad', source: 'sonda.mov', error: 'Uszkodzony plik' }))),
    )
    const { user, router } = renderWithProviders(<Probe />, {
      me: redaktor,
      routes: [{ path: '/zadania/:id/przeglad', element: <h1>Przegląd</h1> }],
    })

    expect(await screen.findByText('Analiza zakończona: wywiad_rynek_0312.mp4')).toBeInTheDocument()
    expect(await screen.findByText('Błąd przetwarzania: sonda.mov')).toBeInTheDocument()
    expect(screen.getByText('Uszkodzony plik')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Przejrzyj' }))
    expect(router.state.location.pathname).toBe('/zadania/a/przeglad')
  })

  it('stays quiet about jobs that were already finished', async () => {
    server.use(http.get('/api/jobs', () => HttpResponse.json({ items: [], total: 0 })))
    renderWithProviders(<Probe />, { me: redaktor })

    await new Promise((resolve) => setTimeout(resolve, 120))
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })
})
