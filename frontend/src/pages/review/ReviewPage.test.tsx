import { act, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { expectNoAxeViolations } from '../../test/axe'
import { renderWithProviders } from '../../test/render'
import { JOB_ID, makeReview, reviewApi } from '../../test/review'
import { redaktor } from '../../test/server'
import { ReviewPage } from './ReviewPage'

function renderReview() {
  return renderWithProviders(<ReviewPage />, { me: redaktor, path: '/zadania/:id/przeglad', route: `/zadania/${JOB_ID}/przeglad` })
}

function video() {
  return document.querySelector('video') as HTMLVideoElement
}

describe('ReviewPage: player and timeline', () => {
  it('shows the player, timeline, objects and transcript (T-25)', async () => {
    reviewApi()
    const { container } = renderReview()

    expect(await screen.findByRole('heading', { name: 'Przegląd: wywiad_rynek_0312.mp4' })).toBeInTheDocument()
    const player = screen.getByRole('group', { name: 'Odtwarzacz' })
    expect(within(player).getByRole('radio', { name: 'Oryginał' })).toBeInTheDocument()
    expect(within(player).getByRole('radio', { name: 'Wynik' })).toBeChecked()
    expect(within(player).getByRole('button', { name: 'Odtwórz' })).toBeInTheDocument()

    const timeline = screen.getByRole('region', { name: 'Oś czasu' })
    for (const lane of ['Twarze', 'Tekst i tablice', 'Ręczne', 'Głos', 'Wycięte słowa']) {
      expect(within(timeline).getByText(lane)).toBeInTheDocument()
    }
    expect(within(timeline).getByRole('slider', { name: 'Pozycja odtwarzania' })).toHaveAttribute('aria-valuetext', '00:00:00:00')

    expect(screen.getByRole('heading', { name: 'Wykryte obiekty (4)' })).toBeInTheDocument()
    const transcript = screen.getByRole('region', { name: 'Transkrypcja' })
    // Język segmentu z analizy mowy (WF-18) przy nazwie mówcy.
    expect(within(transcript).getByText('Reporter')).toHaveTextContent('Reporter · polski')
    expect(within(transcript).getByText('Rozmówca 1')).toHaveTextContent('Rozmówca 1 · angielski')
    await expectNoAxeViolations(container)
  })

  it('plays the current result preview and the original on demand', async () => {
    reviewApi()
    const { user } = renderReview()
    await screen.findByRole('group', { name: 'Odtwarzacz' })

    expect(video()).toHaveAttribute('src', `/api/jobs/${JOB_ID}/preview/result?v=0`)

    await user.click(screen.getByRole('radio', { name: 'Oryginał' }))

    expect(video()).toHaveAttribute('src', `/api/jobs/${JOB_ID}/preview/original`)
  })

  it('keeps the position when switching between original and result', async () => {
    reviewApi()
    const { user } = renderReview()
    await screen.findByRole('group', { name: 'Odtwarzacz' })
    act(() => {
      video().currentTime = 4.2
    })
    await user.click(screen.getByRole('button', { name: 'Odtwórz' }))

    await user.click(screen.getByRole('radio', { name: 'Oryginał' }))
    act(() => {
      video().currentTime = 0
      video().dispatchEvent(new Event('loadedmetadata'))
    })

    expect(video().currentTime).toBe(4.2)
    expect(video().paused).toBe(false)
  })

  it('draws masks over the original while the result preview is refreshed', async () => {
    reviewApi(makeReview({ preview: { original: true, result_version: 0, version: 2, audio_processed: false, error: null } }))
    renderReview()

    expect(await screen.findByText('Podgląd wyniku jest odświeżany. Maski są dorysowane na oryginale.')).toBeInTheDocument()
    expect(video()).toHaveAttribute('src', `/api/jobs/${JOB_ID}/preview/original`)
  })

  it('does not warn about audio when the preview has the render audio changes', async () => {
    reviewApi()
    renderReview()
    await screen.findByRole('group', { name: 'Odtwarzacz' })
    // M5: podgląd wyniku ma zmiany dźwięku z renderu, więc informacji nie ma.
    expect(screen.queryByText('Podgląd wyniku nie zawiera jeszcze zmian dźwięku.')).not.toBeInTheDocument()
  })

  it('warns when the result preview audio is not processed', async () => {
    reviewApi(makeReview({ preview: { original: true, result_version: 0, version: 0, audio_processed: false, error: null } }))
    renderReview()

    expect(await screen.findByText('Podgląd wyniku nie zawiera jeszcze zmian dźwięku.')).toBeInTheDocument()
  })

  it('tells that the preview is still being prepared', async () => {
    reviewApi(makeReview({ preview: { original: false, result_version: null, version: 0, audio_processed: false, error: null } }))
    renderReview()

    expect(await screen.findByText('Podgląd jest przygotowywany. Odświeży się sam.')).toBeInTheDocument()
    expect(video()).toBeNull()
  })

  it('describes the masks in the current frame', async () => {
    reviewApi()
    const { user } = renderReview()
    await screen.findByRole('group', { name: 'Odtwarzacz' })
    await user.click(screen.getByRole('radio', { name: 'Oryginał' }))

    expect(await screen.findByText('W tej klatce: 1 maska, 1 obiekt bez maski.')).toBeInTheDocument()
  })

  it('supports keyboard shortcuts in the player', async () => {
    reviewApi()
    const { user } = renderReview()
    const player = await screen.findByRole('group', { name: 'Odtwarzacz' })
    player.focus()

    await user.keyboard('{ArrowRight}')
    expect(video().currentTime).toBeCloseTo(0.041, 3)
    expect(screen.getByText('klatka 1')).toBeInTheDocument()

    await user.keyboard('{Shift>}{ArrowRight}{/Shift}')
    expect(video().currentTime).toBeCloseTo(1.041, 3)

    await user.keyboard('{ArrowLeft}')
    expect(video().currentTime).toBeCloseTo(1.001, 3)

    await user.keyboard('o')
    expect(screen.getByRole('radio', { name: 'Oryginał' })).toBeChecked()
    await user.keyboard('w')
    expect(screen.getByRole('radio', { name: 'Wynik' })).toBeChecked()

    await user.keyboard(' ')
    expect(video().paused).toBe(false)
    await user.keyboard(' ')
    expect(video().paused).toBe(true)
  })

  it('seeks from the timeline slider', async () => {
    reviewApi()
    const { user } = renderReview()
    const slider = await screen.findByRole('slider', { name: 'Pozycja odtwarzania' })
    slider.focus()

    await user.keyboard('{ArrowRight}')

    expect(video().currentTime).toBeCloseTo(1.001, 3)
    expect(slider).toHaveAttribute('aria-valuetext', '00:00:01:00')

    // Szybkie naciśnięcia liczą od celu poprzedniego przewinięcia, nie od zdarzenia odtwarzacza.
    const seeks = vi.spyOn(HTMLMediaElement.prototype, 'dispatchEvent').mockReturnValue(true)
    await user.keyboard('{ArrowRight}{ArrowRight}')
    seeks.mockRestore()
    expect(video().currentTime).toBeCloseTo(3.001, 3)
  })

  it('explains when the browser cannot play the preview', async () => {
    reviewApi()
    renderReview()
    await screen.findByRole('group', { name: 'Odtwarzacz' })

    act(() => {
      video().dispatchEvent(new Event('error'))
    })

    expect(screen.getByText('Przeglądarka nie odtworzyła podglądu. Odśwież stronę albo użyj Chrome, Edge lub Firefoksa.')).toBeInTheDocument()
  })

  it('explains when the review data is gone', async () => {
    const { server } = await import('../../test/server')
    const { http, HttpResponse } = await import('msw')
    server.use(
      http.get(`/api/jobs/${JOB_ID}/review`, () =>
        HttpResponse.json({ detail: 'Dane zadania zostały usunięte' }, { status: 410 }),
      ),
    )
    renderReview()

    expect(await screen.findByRole('heading', { name: 'Przegląd niedostępny' })).toBeInTheDocument()
    expect(screen.getByText('Dane zadania zostały usunięte')).toBeInTheDocument()
  })
})
