import { focusManager } from '@tanstack/react-query'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Job } from '../../../api/types'
import { expectNoAxeViolations } from '../../../test/axe'
import { mockApi } from '../../../test/mockApi'
import { renderApp } from '../../../test/renderApp'
import { groupByBatch } from './JobsPage'
import { transitionMessage } from './useJobsPolling'

function job(overrides: Partial<Job> = {}): Job {
  return {
    id: 'j1',
    batch_id: null,
    type: 'plik',
    source: 'wywiad_rynek.mp4',
    status: 'gotowe',
    container: 'mp4',
    video_codec: 'h264',
    audio_codec: 'aac',
    width: 1920,
    height: 1080,
    duration_s: 250,
    categories: ['twarze', 'tekst', 'glos'],
    text_strict_mode: false,
    language: 'auto',
    reporter_ids: [],
    mask_style: 'wypelnienie',
    audio_redaction: 'bip',
    retention_s: 604800,
    progress: 0,
    eta_s: null,
    error: null,
    created_at: '2026-12-13T10:00:00Z',
    analyzed_at: null,
    approved_at: null,
    expires_at: null,
    result: null,
    ...overrides,
  }
}

const ME = { 'GET /api/auth/me': { body: { id: 2, login: 'jan.k', role: 'redaktor' } } }

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  focusManager.setFocused(undefined)
})

describe('lista zadań', () => {
  it('groups consecutive jobs of a batch', () => {
    const groups = groupByBatch([job({ id: 'a', batch_id: 'b' }), job({ id: 'c', batch_id: 'b' }), job({ id: 'd' })])
    expect(groups.map((g) => g.jobs.length)).toEqual([2, 1])
  })

  it('announces finished analysis, results and errors', () => {
    expect(transitionMessage(job({ status: 'do_przegladu' }), 'analiza')?.text).toBe(
      'Analiza zakończona: wywiad_rynek.mp4. Zadanie czeka na przegląd.',
    )
    expect(transitionMessage(job({ status: 'blad', error: 'Uszkodzony plik' }), 'analiza')).toEqual({
      text: 'Błąd przetwarzania: wywiad_rynek.mp4. Uszkodzony plik',
      tone: 'error',
    })
    expect(transitionMessage(job({ status: 'analiza' }), 'analiza')).toBeNull()
  })

  it('shows status, progress, actions and a batch header', async () => {
    mockApi({
      ...ME,
      'GET /api/jobs': {
        body: {
          total: 3,
          items: [
            job({ id: 'a', batch_id: 'b1', status: 'analiza', progress: 0.64, eta_s: 170 }),
            job({ id: 'b', batch_id: 'b1', source: 'konferencja.mov', status: 'do_przegladu' }),
            job({ id: 'c', source: 'sonda.mp3', container: 'mp3', result: { filename: 'sonda_anon_20261213.mp3', size_bytes: 2048, has_subtitles: true } }),
          ],
        },
      },
    })
    const { container } = renderApp('/zadania')

    const bar = await screen.findByRole('progressbar', { name: 'Analiza: wywiad_rynek.mp4' })
    expect(bar).toHaveAttribute('aria-valuetext', '64% · ok. 3 min')
    expect(screen.getByText(/Partia: 2 pliki/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Przejrzyj: konferencja.mov' })).toHaveAttribute('href', '/zadania/b/przeglad')
    expect(screen.getByRole('link', { name: /Pobierz: sonda_anon_20261213\.mp3/ })).toHaveAttribute('href', '/api/jobs/c/result')
    expect(screen.queryAllByRole('button', { name: /Usuń wynik/ })).toHaveLength(1)
    expect(screen.getByRole('link', { name: 'Napisy SRT: sonda.mp3' })).toHaveAttribute(
      'href',
      '/api/jobs/c/result/subtitles?format=srt',
    )
    expect(screen.getByRole('link', { name: 'Transkrypcja: sonda.mp3' })).toHaveAttribute(
      'href',
      '/api/jobs/c/result/subtitles?format=txt',
    )
    expect(screen.getAllByRole('link', { name: /^Napisy SRT/ })).toHaveLength(1)
    await expectNoAxeViolations(container)
  })

  it('filters by status and pages through the list', async () => {
    const api = mockApi({ ...ME, 'GET /api/jobs': { body: { total: 45, items: [job()] } } })
    const user = userEvent.setup()
    const { router } = renderApp('/zadania')

    await user.selectOptions(await screen.findByLabelText('Status'), 'do_przegladu')
    await waitFor(() => expect(router.state.location.search).toBe('?status=do_przegladu'))
    await user.click(await screen.findByRole('button', { name: 'Następna' }))

    await waitFor(() => expect(api.calls.at(-1)?.path).toBe('/api/jobs?status=do_przegladu&limit=20&offset=20'))
    expect(screen.getByText('Strona 2 z 3')).toBeInTheDocument()
  })

  it('polls while a job is running and announces the end of analysis', async () => {
    let status: Job['status'] = 'analiza'
    const api = mockApi({ ...ME, 'GET /api/jobs': () => ({ body: { total: 1, items: [job({ status, progress: 0.5 })] } }) })
    renderApp('/zadania')
    await screen.findByRole('progressbar')

    status = 'do_przegladu'
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Analiza zakończona: wywiad_rynek.mp4'), {
      timeout: 4000,
    })
    const calls = api.callsTo('GET', '/api/jobs').length
    await new Promise((resolve) => setTimeout(resolve, 2500))
    // Po zakończeniu nic nie jest w toku: odpytywanie się zatrzymuje.
    expect(api.callsTo('GET', '/api/jobs').length).toBe(calls)
  })

  it('does not poll when the tab is hidden', async () => {
    const api = mockApi({ ...ME, 'GET /api/jobs': { body: { total: 1, items: [job({ status: 'analiza' })] } } })
    renderApp('/zadania')
    await screen.findByRole('progressbar')
    act(() => focusManager.setFocused(false))
    const calls = api.callsTo('GET', '/api/jobs').length

    await new Promise((resolve) => setTimeout(resolve, 2500))

    expect(api.callsTo('GET', '/api/jobs').length).toBe(calls)
  })

  it('deletes a result after confirmation', async () => {
    let result: Job['result'] = { filename: 'a_anon.mp4', size_bytes: 10 }
    const api = mockApi({
      ...ME,
      'GET /api/jobs': () => ({ body: { total: 1, items: [job({ result })] } }),
      'DELETE /api/jobs/j1/result': () => {
        result = null
        return { status: 204 }
      },
    })
    const user = userEvent.setup()
    renderApp('/zadania')

    await user.click(await screen.findByRole('button', { name: 'Usuń wynik: a_anon.mp4' }))
    const dialog = screen.getByRole('alertdialog', { name: 'Usunąć wynik?' })
    await user.click(within(dialog).getByRole('button', { name: 'Usuń wynik' }))

    await waitFor(() => expect(screen.queryByRole('link', { name: /Pobierz/ })).not.toBeInTheDocument())
    expect(api.callsTo('DELETE', '/api/jobs/j1/result')).toHaveLength(1)
  })
})
