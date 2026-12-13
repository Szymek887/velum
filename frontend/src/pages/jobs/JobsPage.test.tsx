import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import type { Job } from '../../api/types'
import { expectNoAxeViolations } from '../../test/axe'
import { makeJob } from '../../test/jobs'
import { renderWithProviders } from '../../test/render'
import { operator, redaktor, server } from '../../test/server'
import type { Me } from '../../api/types'
import { JobsPage } from './JobsPage'

function jobsApi(pages: Job[][]) {
  const state = { requests: [] as URL[] }
  server.use(
    http.get('/api/jobs', ({ request }) => {
      const url = new URL(request.url)
      state.requests.push(url)
      const items = pages[Math.min(state.requests.length - 1, pages.length - 1)]
      return HttpResponse.json({ items, total: items.length })
    }),
  )
  return state
}

function renderJobs(me: Me, route = '/zadania') {
  return renderWithProviders(<JobsPage pollMs={40} />, {
    me,
    path: '/zadania',
    route,
    routes: [{ path: '/zadania/:id/przeglad', element: <h1>Przegląd</h1> }],
  })
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

describe('JobsPage', () => {
  it('lists jobs in a table with progress and actions', async () => {
    jobsApi([
      [
        makeJob({ id: 'a', status: 'analiza', progress: 0.42, eta_s: 170, source: 'sonda_plac.mov' }),
        makeJob({ id: 'b', status: 'do_przegladu' }),
        makeJob({
          id: 'c',
          status: 'gotowe',
          source: 'rozmowa.mp3',
          expires_at: '2026-12-12T13:05:00Z',
          result: { filename: 'rozmowa_anon.mp3', size_bytes: 1_500_000, has_subtitles: true },
        }),
      ],
    ])
    const { container } = renderJobs(redaktor)

    const table = await screen.findByRole('table', { name: 'Zadania' })
    expect(within(table).getAllByRole('columnheader').map((th) => th.textContent)).toEqual([
      'Plik',
      'Stan',
      'Postęp',
      'Utworzono',
      'Wygasa',
      'Działania',
    ])
    const progress = screen.getByRole('progressbar', { name: 'Postęp sonda_plac.mov' })
    expect(progress).toHaveAttribute('aria-valuenow', '42')
    expect(screen.getByText('42%, zostało ok. 3 min')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Przejrzyj wywiad_rynek_0312.mp4' })).toHaveAttribute(
      'href',
      '/zadania/b/przeglad',
    )
    expect(screen.getByRole('link', { name: 'Pobierz wynik rozmowa.mp3' })).toHaveAttribute('href', '/api/jobs/c/result')
    expect(screen.getByRole('link', { name: 'Pobierz napisy SRT rozmowa.mp3' })).toHaveAttribute(
      'href',
      '/api/jobs/c/result/subtitles?format=srt',
    )
    expect(screen.getByRole('link', { name: 'Pobierz transkrypcję TXT rozmowa.mp3' })).toHaveAttribute(
      'href',
      '/api/jobs/c/result/subtitles?format=txt',
    )
    expect(screen.getByText('12 grudnia 2026, 14:05')).toBeInTheDocument()
    await expectNoAxeViolations(container)
  })

  it('offers only a read-only preview to the operator', async () => {
    jobsApi([[makeJob({ id: 'b', status: 'do_przegladu' })]])
    renderJobs(operator)

    expect(await screen.findByRole('link', { name: 'Podgląd wywiad_rynek_0312.mp4' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Przejrzyj/ })).not.toBeInTheDocument()
  })

  it('filters by status and batch from the address', async () => {
    const state = jobsApi([[makeJob({ batch_id: 'p1' })]])
    renderJobs(redaktor, '/zadania?stan=w-toku&partia=p1')

    await screen.findByRole('table', { name: 'Zadania' })
    const url = state.requests[0]
    expect(url.searchParams.getAll('status')).toEqual(['w_kolejce', 'analiza', 'zatwierdzone', 'eksport'])
    expect(url.searchParams.get('batch_id')).toBe('p1')
    expect(screen.getByRole('link', { name: 'W toku' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('link', { name: 'Pokaż wszystkie partie' })).toBeInTheDocument()
  })

  it('polls while jobs are in progress and stops afterwards', async () => {
    const state = jobsApi([
      [makeJob({ status: 'analiza', progress: 0.1 })],
      [makeJob({ status: 'analiza', progress: 0.6 })],
      [makeJob({ status: 'do_przegladu' })],
    ])
    renderJobs(redaktor)

    expect(await screen.findByRole('link', { name: /Przejrzyj/ }, { timeout: 2000 })).toBeInTheDocument()
    const count = state.requests.length
    await sleep(200)
    expect(state.requests.length).toBe(count)
  })

  it('deletes a result after confirmation', async () => {
    jobsApi([[makeJob({ id: 'c', status: 'gotowe', result: { filename: 'w.mp4', size_bytes: 10, has_subtitles: false } })], [makeJob({ id: 'c', status: 'gotowe' })]])
    let deleted = false
    server.use(
      http.delete('/api/jobs/c/result', () => {
        deleted = true
        return new HttpResponse(null, { status: 204 })
      }),
    )
    const { user } = renderJobs(redaktor)

    await user.click(await screen.findByRole('button', { name: 'Usuń wynik wywiad_rynek_0312.mp4' }))
    // Zadanie bez mowy: bez napisów i transkrypcji.
    expect(screen.queryByRole('link', { name: /napisy|transkrypcję/i })).not.toBeInTheDocument()
    const dialog = await screen.findByRole('alertdialog', { name: 'Usunąć wynik?' })
    await user.click(within(dialog).getByRole('button', { name: 'Anuluj' }))
    expect(deleted).toBe(false)

    await user.click(screen.getByRole('button', { name: 'Usuń wynik wywiad_rynek_0312.mp4' }))
    await user.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Usuń wynik' }))

    expect(await screen.findByText('Usunięto wynik')).toBeInTheDocument()
    expect(deleted).toBe(true)
  })

  it('invites to create the first job', async () => {
    jobsApi([[]])
    renderJobs(operator)

    expect(await screen.findByText('Nie ma tu jeszcze zadań.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Utwórz nowe zadanie' })).toHaveAttribute('href', '/zadania/nowe')
  })
})
