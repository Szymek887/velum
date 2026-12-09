import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import type { Review } from '../../api/types'
import { expectNoAxeViolations } from '../../test/axe'
import { renderWithProviders } from '../../test/render'
import { JOB_ID, makeReview, reviewApi } from '../../test/review'
import { operator, redaktor, server } from '../../test/server'
import { ReviewPage } from './ReviewPage'

interface Call {
  method: string
  path: string
  body: unknown
}

/** API przeglądu z zapisem korekt: każda korekta trafia do `calls` i zmienia stan przeglądu. */
function editableApi(review: Review = makeReview()) {
  const state = reviewApi(review)
  const calls: Call[] = []
  const record = async (request: Request) => {
    const body = request.method === 'DELETE' || request.method === 'POST' && request.url.endsWith('/approve') ? null : await request.json().catch(() => null)
    calls.push({ method: request.method, path: new URL(request.url).pathname, body })
    return body as Record<string, unknown>
  }
  const bump = () => {
    state.review = {
      ...state.review,
      corrections: state.review.corrections + 1,
      preview: { ...state.review.preview, version: state.review.preview.version + 1 },
    }
  }
  server.use(
    http.patch(`/api/jobs/${JOB_ID}/tracks/:trackId`, async ({ request, params }) => {
      const body = await record(request)
      const id = Number(params.trackId)
      const track = { ...state.review.tracks.find((t) => t.id === id)!, ...body }
      state.review = { ...state.review, tracks: state.review.tracks.map((t) => (t.id === id ? track : t)) }
      bump()
      return HttpResponse.json(track)
    }),
    http.post(`/api/jobs/${JOB_ID}/tracks`, async ({ request }) => {
      const body = (await record(request)) as { frame: number; last_frame?: number }
      const track = {
        id: 9,
        category: 'recznie' as const,
        label: 2,
        source: 'redaktor' as const,
        enabled: true,
        is_reporter: false,
        needs_review: false,
        confidence: 1,
        first_frame: body.frame,
        last_frame: body.frame,
        tracking: 'w_toku' as const,
      }
      state.review = { ...state.review, tracks: [...state.review.tracks, track] }
      bump()
      return HttpResponse.json(track, { status: 201 })
    }),
    http.delete(`/api/jobs/${JOB_ID}/tracks/:trackId`, async ({ request, params }) => {
      await record(request)
      state.review = { ...state.review, tracks: state.review.tracks.filter((t) => t.id !== Number(params.trackId)) }
      bump()
      return new HttpResponse(null, { status: 204 })
    }),
    http.patch(`/api/jobs/${JOB_ID}/segments/:segmentId/words/:index`, async ({ request, params }) => {
      const body = (await record(request)) as { redacted: boolean }
      const segment = state.review.segments.find((s) => s.id === Number(params.segmentId))!
      const word = { ...segment.words[Number(params.index)], redacted: body.redacted, edited: true }
      state.review = {
        ...state.review,
        segments: state.review.segments.map((s) =>
          s.id === segment.id ? { ...s, words: s.words.map((w) => (w.index === word.index ? word : w)) } : s,
        ),
      }
      bump()
      return HttpResponse.json(word)
    }),
    http.post(`/api/jobs/${JOB_ID}/approve`, async ({ request }) => {
      await record(request)
      return HttpResponse.json({ ...state.review.job, status: 'zatwierdzone' })
    }),
    http.post(`/api/jobs/${JOB_ID}/reject`, async ({ request }) => {
      await record(request)
      return HttpResponse.json({ ...state.review.job, status: 'odrzucone' })
    }),
  )
  return { state, calls }
}

const noTracking = () =>
  makeReview({ tracks: makeReview().tracks.map((t) => (t.tracking === 'w_toku' ? { ...t, tracking: 'gotowe' as const } : t)) })

function renderReview(me = redaktor) {
  return renderWithProviders(<ReviewPage />, {
    me,
    path: '/zadania/:id/przeglad',
    route: `/zadania/${JOB_ID}/przeglad`,
    routes: [{ path: '/zadania', element: <h1>Lista zadań</h1> }],
  })
}

async function objects() {
  return screen.findByRole('region', { name: /Wykryte obiekty/ })
}

describe('ReviewPage: corrections (WF-25, T-12)', () => {
  it('disables a mask and adds a manual mask drawn with the keyboard (T-12)', async () => {
    const { calls } = editableApi()
    const { user } = renderReview()

    const toggle = within(await objects()).getByRole('switch', { name: 'Maska: Twarz 1' })
    expect(toggle).toBeChecked()
    await user.click(toggle)

    expect(toggle).not.toBeChecked()
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]).toEqual({ method: 'PATCH', path: `/api/jobs/${JOB_ID}/tracks/1`, body: { enabled: false } })

    await user.click(screen.getByRole('button', { name: 'Dodaj maskę ręcznie' }))
    const layer = screen.getByRole('application', { name: 'Rysowanie ręcznej maski' })
    expect(layer).toHaveFocus()
    expect(layer).toHaveAccessibleDescription(/Strzałki przesuwają ramkę/)

    await user.keyboard('{ArrowRight}{ArrowRight}{Shift>}{ArrowDown}{/Shift}{Enter}')

    await waitFor(() => expect(calls).toHaveLength(2))
    expect(calls[1]).toEqual({
      method: 'POST',
      path: `/api/jobs/${JOB_ID}/tracks`,
      body: { frame: 0, x: 874, y: 432, w: 216, h: 227 },
    })
    expect(await within(await objects()).findByRole('button', { name: 'Ręczna maska 2' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Pobierz wynik/ })).not.toBeInTheDocument()
  })

  it('tracks a manual mask until a chosen moment', async () => {
    const { calls } = editableApi()
    const { user } = renderReview()
    await objects()

    await user.click(screen.getByRole('button', { name: 'Dodaj maskę ręcznie' }))
    await user.click(screen.getByRole('radio', { name: 'Wybrana chwila' }))
    const until = screen.getByRole('textbox', { name: 'Śledź do chwili' })
    await user.clear(until)
    await user.type(until, '00:00:02:00')
    await user.click(screen.getByRole('button', { name: 'Zapisz maskę' }))

    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0].body).toEqual({ frame: 0, x: 852, y: 432, w: 216, h: 216, last_frame: 50 })
  })

  it('cancels drawing with Escape', async () => {
    const { calls } = editableApi()
    const { user } = renderReview()
    await objects()

    await user.click(screen.getByRole('button', { name: 'Dodaj maskę ręcznie' }))
    await user.keyboard('{Escape}')

    expect(screen.queryByRole('application', { name: 'Rysowanie ręcznej maski' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Dodaj maskę ręcznie' })).toHaveFocus()
    expect(calls).toHaveLength(0)
  })

  it('rolls back a correction the server refused', async () => {
    editableApi()
    server.use(
      http.patch(`/api/jobs/${JOB_ID}/tracks/:trackId`, () =>
        HttpResponse.json({ detail: 'Zadanie nie jest już w przeglądzie' }, { status: 409 }),
      ),
    )
    const { user } = renderReview()
    const toggle = within(await objects()).getByRole('switch', { name: 'Maska: Twarz 1' })

    await user.click(toggle)

    expect(await screen.findByText('Zadanie nie jest już w przeglądzie')).toBeInTheDocument()
    await waitFor(() => expect(toggle).toBeChecked())
  })

  it('changes the time range of a mask', async () => {
    const { calls } = editableApi()
    const { user } = renderReview()
    await objects()
    const slider = screen.getByRole('slider', { name: 'Pozycja odtwarzania' })
    slider.focus()
    await user.keyboard('{ArrowRight}{ArrowRight}')

    await user.click(screen.getByRole('button', { name: 'Zmień zakres: Twarz 1' }))
    const dialog = screen.getByRole('dialog', { name: 'Zakres maski: Twarz 1' })
    expect(within(dialog).getByRole('textbox', { name: 'Początek' })).toHaveValue('00:00:00:00')
    expect(within(dialog).getByRole('textbox', { name: 'Koniec' })).toHaveValue('00:00:03:24')

    await user.click(within(dialog).getByRole('button', { name: 'Ustaw koniec na bieżącej klatce' }))
    expect(within(dialog).getByRole('textbox', { name: 'Koniec' })).toHaveValue('00:00:02:00')
    await user.click(within(dialog).getByRole('button', { name: 'Zapisz zakres' }))

    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0].body).toEqual({ first_frame: 0, last_frame: 50 })
  })

  it('validates the range before saving', async () => {
    const { calls } = editableApi()
    const { user } = renderReview()
    await objects()

    await user.click(screen.getByRole('button', { name: 'Zmień zakres: Twarz 1' }))
    const dialog = screen.getByRole('dialog', { name: 'Zakres maski: Twarz 1' })
    const start = within(dialog).getByRole('textbox', { name: 'Początek' })
    await user.clear(start)
    await user.type(start, '5 sekund')
    await user.click(within(dialog).getByRole('button', { name: 'Zapisz zakres' }))

    expect(within(dialog).getByRole('alert')).toHaveTextContent('Wpisz czas jako gg:mm:ss:kk, np. 00:01:05:12.')
    await user.clear(start)
    await user.type(start, '00:00:05:00')
    await user.click(within(dialog).getByRole('button', { name: 'Zapisz zakres' }))
    expect(within(dialog).getByRole('alert')).toHaveTextContent('Początek musi być przed końcem.')
    expect(calls).toHaveLength(0)
  })

  it('removes a manual mask', async () => {
    const { calls } = editableApi(noTracking())
    const { user } = renderReview()
    const list = await objects()

    await user.click(within(list).getByRole('button', { name: 'Usuń: Ręczna maska 1' }))

    await waitFor(() => expect(calls[0]).toMatchObject({ method: 'DELETE', path: `/api/jobs/${JOB_ID}/tracks/4` }))
    expect(within(list).queryByRole('button', { name: 'Ręczna maska 1' })).not.toBeInTheDocument()
    expect(within(list).queryByRole('button', { name: 'Usuń: Twarz 1' })).not.toBeInTheDocument()
  })

  it('filters objects by category and review need', async () => {
    editableApi()
    const { user } = renderReview()
    const list = await objects()

    await user.click(within(list).getByRole('checkbox', { name: 'Tylko do sprawdzenia' }))
    expect(within(list).getAllByRole('switch')).toHaveLength(1)
    expect(within(list).getByRole('switch', { name: 'Maska: Tablica 1' })).toBeInTheDocument()

    await user.click(within(list).getByRole('checkbox', { name: 'Tylko do sprawdzenia' }))
    await user.selectOptions(within(list).getByRole('combobox', { name: 'Kategoria' }), 'twarz')
    expect(within(list).getAllByRole('switch')).toHaveLength(2)
  })
})

describe('ReviewPage: transcript', () => {
  it('cuts and restores words with one tab stop and arrow navigation', async () => {
    const { calls } = editableApi()
    const { user } = renderReview()
    const transcript = await screen.findByRole('region', { name: 'Transkrypcja' })
    const words = within(transcript).getAllByRole('button')

    expect(words.filter((w) => w.tabIndex === 0)).toHaveLength(1)
    expect(within(transcript).getByRole('button', { name: 'Wytnij słowo „nazywam”' })).toHaveAttribute('aria-pressed', 'false')
    const cut = within(transcript).getByRole('button', { name: 'Przywróć słowo „Kowalski” (nazwisko)' })
    expect(cut).toHaveAttribute('aria-pressed', 'true')
    expect(within(transcript).getByRole('button', { name: /„Marek”/ })).toHaveAccessibleDescription('zmienione ręcznie')

    words[0].focus()
    await user.keyboard('{ArrowRight}{ArrowRight}')
    expect(within(transcript).getByRole('button', { name: 'Wytnij słowo „nazywam”' })).toHaveFocus()
    await user.keyboard('{End}')
    expect(within(transcript).getByRole('button', { name: /„Marek”/ })).toHaveFocus()

    await user.click(cut)
    expect(within(transcript).getByRole('button', { name: 'Wytnij słowo „Kowalski”' })).toHaveAttribute('aria-pressed', 'false')
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]).toEqual({ method: 'PATCH', path: `/api/jobs/${JOB_ID}/segments/11/words/2`, body: { redacted: false } })
  })
})

describe('ReviewPage: decision (WF-27)', () => {
  it('blocks approval while a manual mask is being tracked', async () => {
    editableApi()
    renderReview()

    const approve = await screen.findByRole('button', { name: 'Zatwierdź i eksportuj' })
    expect(approve).toBeDisabled()
    expect(approve).toHaveAccessibleDescription('Poczekaj na zakończenie śledzenia ręcznych masek.')
  })

  it('approves after confirmation and returns to the job list', async () => {
    const { calls } = editableApi(noTracking())
    const { user, router } = renderReview()
    await user.click(within(await objects()).getByRole('switch', { name: 'Maska: Twarz 1' }))
    await waitFor(() => expect(calls).toHaveLength(1))

    await user.click(screen.getByRole('button', { name: 'Zatwierdź i eksportuj' }))
    const dialog = screen.getByRole('dialog', { name: 'Zatwierdzić i wyeksportować?' })
    expect(dialog).toHaveTextContent('Wprowadzone korekty: 1.')
    expect(dialog).toHaveTextContent('Po zatwierdzeniu oryginał zostaje w sejfie przez 3 dni, potem jest trwale usuwany.')
    await expectNoAxeViolations(document.body)
    await user.click(within(dialog).getByRole('button', { name: 'Zatwierdź i eksportuj' }))

    await waitFor(() => expect(router.state.location.pathname).toBe('/zadania'))
    expect(calls.at(-1)).toMatchObject({ method: 'POST', path: `/api/jobs/${JOB_ID}/approve` })
    expect(await screen.findByText('Zadanie zatwierdzone')).toBeInTheDocument()
  })

  it('rejects after confirmation', async () => {
    const { calls } = editableApi()
    const { user, router } = renderReview()

    await user.click(await screen.findByRole('button', { name: 'Odrzuć' }))
    const dialog = screen.getByRole('alertdialog', { name: 'Odrzucić zadanie?' })
    expect(dialog).toHaveTextContent('Odrzucone zadanie nie wygeneruje wyniku.')
    await user.click(within(dialog).getByRole('button', { name: 'Odrzuć zadanie' }))

    await waitFor(() => expect(router.state.location.pathname).toBe('/zadania'))
    expect(calls.at(-1)).toMatchObject({ method: 'POST', path: `/api/jobs/${JOB_ID}/reject` })
  })

  it('is accessible in edit mode', async () => {
    editableApi()
    const { container } = renderReview()
    await objects()

    await expectNoAxeViolations(container)
  })
})

describe('ReviewPage: read only', () => {
  it('shows the review without controls to an operator', async () => {
    editableApi(makeReview({ can_edit: false }))
    renderReview(operator)

    const list = await objects()
    expect(screen.getByText('Tylko redaktor może poprawiać i zatwierdzać przegląd.')).toBeInTheDocument()
    expect(within(list).queryByRole('switch')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Dodaj maskę ręcznie' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Zatwierdź i eksportuj' })).not.toBeInTheDocument()
    expect(within(screen.getByRole('region', { name: 'Transkrypcja' })).queryByRole('button')).not.toBeInTheDocument()
  })

  it('explains that a decided job cannot be corrected', async () => {
    const review = makeReview({ can_edit: false })
    editableApi({ ...review, job: { ...review.job, status: 'zatwierdzone' } })
    renderReview()

    expect(await screen.findByText('Zadanie ma już decyzję, przegląd jest tylko do odczytu.')).toBeInTheDocument()
  })
})
