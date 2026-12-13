import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ManualTrackCreate, SegmentOut, TrackOut } from '../../api/types'
import { expectNoAxeViolations } from '../../test/axe'
import { type MockCall, mockApi } from '../../test/mockApi'
import { renderApp } from '../../test/renderApp'
import { ANALYSIS, reviewJob } from './fixtures'

function setup(role: 'redaktor' | 'operator' = 'redaktor', extra: Parameters<typeof mockApi>[0] = {}) {
  const api = mockApi({
    'GET /api/auth/me': { body: { id: 2, login: 'jan.k', role } },
    'GET /api/jobs/j1': { body: reviewJob() },
    'GET /api/jobs/j1/analysis': { body: ANALYSIS },
    'GET /api/jobs': { body: { items: [], total: 0 } },
    ...extra,
  })
  const utils = renderApp('/zadania/j1/przeglad')
  return { api, ...utils }
}

const objects = async () => within(await screen.findByRole('list', { name: 'Wykryte obiekty' }))

afterEach(() => {
  vi.restoreAllMocks()
})

describe('przegląd: korekty redaktora', () => {
  it('toggles a mask with PATCH and keeps the analysis from the response, without a refetch', async () => {
    const user = userEvent.setup()
    const { api } = setup('redaktor', {
      'PATCH /api/jobs/j1/tracks/11': ({ body }: MockCall) => ({
        body: { ...ANALYSIS.tracks[0], enabled: (body as { enabled: boolean }).enabled } satisfies TrackOut,
      }),
    })
    const box = (await objects()).getByRole('checkbox', { name: 'Maskuj Twarz #1' })
    expect(box).toBeChecked()
    await user.click(box)
    await waitFor(() => expect(box).not.toBeChecked())
    expect(api.callsTo('PATCH', '/api/jobs/j1/tracks/11')[0].body).toEqual({ enabled: false })
    expect(api.callsTo('GET', '/api/jobs/j1/analysis')).toHaveLength(1)
    expect(screen.getByText(/Maskowane obiekty: 2 z 4/)).toBeInTheDocument()
  })

  it('lists low-confidence objects first with a text label', async () => {
    setup()
    const items = (await objects()).getAllByRole('listitem')
    expect(items[0]).toHaveTextContent('Twarz #2')
    expect(items[0]).toHaveTextContent('do sprawdzenia')
    expect(screen.getByText(/Do sprawdzenia: 1/)).toBeInTheDocument()
  })

  it('adds a manual mask from the number fields and validates it first', async () => {
    const user = userEvent.setup()
    const created: TrackOut = {
      id: 99,
      category: 'recznie',
      confidence: 1,
      is_reporter: false,
      needs_review: false,
      enabled: true,
      source: 'redaktor',
      frames: [[0, 10, 20, 100, 50]],
    }
    const { api } = setup('redaktor', { 'POST /api/jobs/j1/tracks': { status: 201, body: created } })
    await user.click(await screen.findByRole('button', { name: 'Dodaj maskę ręczną' }))
    const form = within(screen.getByRole('form', { name: 'Maska ręczna' }))

    await user.click(form.getByRole('button', { name: 'Dodaj maskę' }))
    expect(form.getByRole('alert')).toHaveTextContent('Zaznacz prostokąt początkowy')
    expect(api.callsTo('POST', '/api/jobs/j1/tracks')).toHaveLength(0)

    await user.type(form.getByRole('spinbutton', { name: 'X' }), '1250')
    await user.type(form.getByRole('spinbutton', { name: 'Szerokość' }), '100')
    await user.type(form.getByRole('spinbutton', { name: 'Wysokość' }), '50')
    await user.click(form.getByRole('button', { name: 'Dodaj maskę' }))
    expect(form.getByRole('alert')).toHaveTextContent('wychodzi poza kadr 1280×720')

    await user.clear(form.getByRole('spinbutton', { name: 'X' }))
    await user.type(form.getByRole('spinbutton', { name: 'X' }), '10')
    await user.type(form.getByRole('spinbutton', { name: 'Y' }), '20')
    await user.click(form.getByRole('button', { name: 'Dodaj maskę' }))

    await waitFor(() => expect(api.callsTo('POST', '/api/jobs/j1/tracks')).toHaveLength(1))
    expect(api.callsTo('POST', '/api/jobs/j1/tracks')[0].body).toEqual({
      start_frame: 0,
      end_frame: 50,
      box: { x: 10, y: 20, w: 100, h: 50 },
      end_box: null,
    } satisfies ManualTrackCreate)
    expect(await (await objects()).findByRole('button', { name: 'Ręcznie #1' })).toBeInTheDocument()
    expect(screen.queryByRole('form', { name: 'Maska ręczna' })).toBeNull()
  })

  it('draws a manual mask with the mouse in frame pixels', async () => {
    const user = userEvent.setup()
    setup()
    await user.click(await screen.findByRole('button', { name: 'Dodaj maskę ręczną' }))
    const layer = screen.getByTestId('warstwa-maski')
    // Odtwarzacz 640×360 pokazuje kadr 1280×720 w skali 0,5.
    vi.spyOn(layer, 'getBoundingClientRect').mockReturnValue(DOMRect.fromRect({ x: 0, y: 0, width: 640, height: 360 }))
    fireEvent.pointerDown(layer, { clientX: 100, clientY: 50, pointerId: 1 })
    fireEvent.pointerMove(layer, { clientX: 200, clientY: 150, pointerId: 1 })
    fireEvent.pointerUp(layer, { clientX: 200, clientY: 150, pointerId: 1 })

    const form = within(screen.getByRole('form', { name: 'Maska ręczna' }))
    expect(form.getByRole('spinbutton', { name: 'X' })).toHaveValue(200)
    expect(form.getByRole('spinbutton', { name: 'Y' })).toHaveValue(100)
    expect(form.getByRole('spinbutton', { name: 'Szerokość' })).toHaveValue(200)
    expect(form.getByRole('spinbutton', { name: 'Wysokość' })).toHaveValue(200)
  })

  it('deletes only a manual mask, after confirmation', async () => {
    const user = userEvent.setup()
    const manual: TrackOut = { ...ANALYSIS.tracks[0], id: 50, category: 'recznie', source: 'redaktor' }
    const { api } = setup('redaktor', {
      'GET /api/jobs/j1/analysis': { body: { ...ANALYSIS, tracks: [...ANALYSIS.tracks, manual] } },
      'DELETE /api/jobs/j1/tracks/50': { status: 204 },
    })
    const list = await objects()
    expect(list.getAllByRole('button', { name: /^Usuń/ })).toHaveLength(1)
    await user.click(list.getByRole('button', { name: 'Usuń Ręcznie #1' }))
    const dialog = within(screen.getByRole('alertdialog'))
    await user.click(dialog.getByRole('button', { name: 'Usuń maskę' }))
    await waitFor(() => expect(list.queryByRole('button', { name: 'Ręcznie #1' })).toBeNull())
    expect(api.callsTo('DELETE', '/api/jobs/j1/tracks/50')).toHaveLength(1)
  })

  it('restores a cut word and marks a speaker as the reporter', async () => {
    const user = userEvent.setup()
    const segment = ANALYSIS.segments[1]
    const { api } = setup('redaktor', {
      'PATCH /api/jobs/j1/segments/22/words/2': {
        body: {
          ...segment,
          words: segment.words.map((w, i) => (i === 2 ? { ...w, redacted: false } : w)),
        } satisfies SegmentOut,
      },
      'PATCH /api/jobs/j1/segments/24': { body: { ...ANALYSIS.segments[3], is_reporter: true } satisfies SegmentOut },
    })
    await user.click(await screen.findByRole('tab', { name: 'Transkrypcja' }))
    const word = screen.getByRole('button', { name: 'Kowalski (dane osobowe: nazwisko)' })
    expect(word).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText(/Wycięte fragmenty dźwięku: 2/)).toBeInTheDocument()

    await user.click(word)
    await waitFor(() => expect(word).toHaveAttribute('aria-pressed', 'false'))
    expect(api.callsTo('PATCH', '/api/jobs/j1/segments/22/words/2')[0].body).toEqual({ redacted: false })
    expect(screen.getByText(/Wycięte fragmenty dźwięku: 1/)).toBeInTheDocument()

    expect(screen.getByText('Brak rozpoznanych słów — wypowiedź zostanie wycięta w całości.')).toBeInTheDocument()
    await user.click(screen.getByRole('checkbox', { name: 'Głos reportera (bez zmiany), 0:06,5' }))
    await waitFor(() => expect(screen.getByText(/Wycięte fragmenty dźwięku: 0/)).toBeInTheDocument())
    expect(api.callsTo('PATCH', '/api/jobs/j1/segments/24')[0].body).toEqual({ is_reporter: true })
  })

  it('reloads the job when a correction conflicts with its state', async () => {
    const user = userEvent.setup()
    let status: 'do_przegladu' | 'zatwierdzone' = 'do_przegladu'
    const { api } = setup('redaktor', {
      'GET /api/jobs/j1': () => ({ body: reviewJob({ status }) }),
      'PATCH /api/jobs/j1/tracks/11': () => {
        status = 'zatwierdzone'
        return { status: 409, body: { detail: 'Zadanie nie czeka na przegląd' } }
      },
    })
    await user.click((await objects()).getByRole('checkbox', { name: 'Maskuj Twarz #1' }))
    expect(await screen.findByText('Zadanie nie czeka na przegląd')).toBeInTheDocument()
    expect(await screen.findByText('To zadanie nie czeka na przegląd')).toBeInTheDocument()
    expect(api.callsTo('GET', '/api/jobs/j1').length).toBeGreaterThan(1)
  })
})

describe('przegląd: decyzja', () => {
  it('approves after confirmation and returns to the job list', async () => {
    const user = userEvent.setup()
    const { api, router } = setup('redaktor', {
      'POST /api/jobs/j1/approve': { body: reviewJob({ status: 'zatwierdzone' }) },
    })
    await user.click(await screen.findByRole('button', { name: 'Zatwierdź i renderuj' }))
    const dialog = within(screen.getByRole('alertdialog', { name: 'Zatwierdzić i wyrenderować wynik?' }))
    expect(dialog.getByText(/Maskowane obiekty: 3 z 4\. Wycięte fragmenty dźwięku: 2\./)).toBeInTheDocument()
    await user.click(dialog.getByRole('button', { name: 'Zatwierdź' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/zadania'))
    expect(api.callsTo('POST', '/api/jobs/j1/approve')).toHaveLength(1)
    expect(await screen.findByText(/Zatwierdzono: wywiad_rynek\.mp4/)).toBeInTheDocument()
  })

  it('rejects only after confirmation; cancelling sends nothing', async () => {
    const user = userEvent.setup()
    const { api, router } = setup('redaktor', {
      'POST /api/jobs/j1/reject': { body: reviewJob({ status: 'odrzucone' }) },
    })
    await user.click(await screen.findByRole('button', { name: 'Odrzuć' }))
    await user.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Anuluj' }))
    expect(api.callsTo('POST', '/api/jobs/j1/reject')).toHaveLength(0)

    await user.click(screen.getByRole('button', { name: 'Odrzuć' }))
    await user.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Odrzuć zadanie' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/zadania'))
    expect(api.callsTo('POST', '/api/jobs/j1/reject')).toHaveLength(1)
  })

  it('gives the operator a read-only view', async () => {
    const user = userEvent.setup()
    setup('operator')
    expect(await screen.findByText('Podgląd tylko do odczytu')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Zatwierdź i renderuj' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Dodaj maskę ręczną' })).toBeNull()
    expect((await objects()).queryAllByRole('checkbox')).toHaveLength(0)
    await user.click(screen.getByRole('tab', { name: 'Transkrypcja' }))
    expect(screen.queryByRole('button', { name: /Kowalski/ })).toBeNull()
    expect(screen.getByText('(wycięte)', { exact: false })).toBeInTheDocument()
  })

  it('has no accessibility violations with the tools open', async () => {
    const user = userEvent.setup()
    const { container } = setup()
    await user.click(await screen.findByRole('button', { name: 'Dodaj maskę ręczną' }))
    await expectNoAxeViolations(container)
    await user.click(screen.getByRole('tab', { name: 'Transkrypcja' }))
    await expectNoAxeViolations(container)
  })
})
