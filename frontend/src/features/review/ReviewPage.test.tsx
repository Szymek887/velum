import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Analysis } from '../../api/types'
import { expectNoAxeViolations } from '../../test/axe'
import { mockApi } from '../../test/mockApi'
import { renderApp } from '../../test/renderApp'
import { ANALYSIS, reviewJob } from './fixtures'

const ME = { 'GET /api/auth/me': { body: { id: 2, login: 'jan.k', role: 'redaktor' } } }

function setup(analysis: Analysis = ANALYSIS, job = reviewJob()) {
  const api = mockApi({
    ...ME,
    'GET /api/jobs/j1': { body: job },
    'GET /api/jobs/j1/analysis': { body: analysis },
  })
  const utils = renderApp('/zadania/j1/przeglad')
  return { api, ...utils }
}

const clock = () => screen.getByTestId('czas')
const timeline = async () => within(await screen.findByRole('region', { name: 'Oś czasu' }))

afterEach(() => {
  vi.unstubAllGlobals()
  HTMLMediaElement.prototype.canPlayType = () => 'probably'
})

describe('przegląd: odtwarzacz i oś czasu', () => {
  it('shows every detected object on the timeline with its time and review state', async () => {
    setup()
    const faces = await screen.findByRole('list', { name: 'Twarz — obiekty' })
    const items = within(faces).getAllByRole('button')
    expect(items.map((b) => b.getAttribute('aria-label'))).toEqual([
      'Twarz #1, 0:00,0–0:04,0',
      'Twarz #2, 0:04,8–0:08,0, do sprawdzenia',
    ])
    expect((await timeline()).getByRole('button', { name: /^Tekst #1.*maska wyłączona/ })).toBeInTheDocument()
    const speech = screen.getByRole('list', { name: 'Wypowiedzi' })
    expect(within(speech).getAllByRole('button').map((b) => b.textContent)).toEqual([
      'Reporter',
      'Osoba 1',
      'Reporter',
      'Osoba 1',
    ])
    expect(screen.getByText(/Wycięty dźwięk: 2 fragmenty/)).toBeInTheDocument()
  })

  it('seeks the player when a timeline element is clicked', async () => {
    const user = userEvent.setup()
    setup()
    const axis = await timeline()
    await user.click(axis.getByRole('button', { name: /^Twarz #2/ }))
    expect(clock()).toHaveTextContent('0:04,8 / 0:10,0')
    expect(axis.getByRole('button', { name: /^Twarz #2/ })).toHaveAttribute('aria-pressed', 'true')
    expect(document.querySelector('video')?.currentTime).toBeCloseTo(4.8)

    await user.click(axis.getByRole('button', { name: /^Osoba 1, 0:06,5/ }))
    expect(clock()).toHaveTextContent('0:06,5')
  })

  it('switches between the original and the result preview with M and the buttons', async () => {
    const user = userEvent.setup()
    setup()
    const original = await screen.findByRole('button', { name: 'Oryginał' })
    const preview = screen.getByRole('button', { name: 'Podgląd wyniku' })
    expect(original).toHaveAttribute('aria-pressed', 'true')

    await user.keyboard('m')
    expect(preview).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText(/Podgląd jest przybliżony/)).toBeInTheDocument()

    await user.click(original)
    expect(original).toHaveAttribute('aria-pressed', 'true')
  })

  it('mutes cut audio only in the preview', async () => {
    const user = userEvent.setup()
    setup()
    await user.click((await timeline()).getByRole('button', { name: /^Osoba 1, 0:06,5/ }))
    const video = document.querySelector('video')!
    expect(video.muted).toBe(false)
    await user.keyboard('m')
    expect(video.muted).toBe(true)
  })

  it('steps frames with arrows, seconds with Shift and plays with space', async () => {
    const user = userEvent.setup()
    setup()
    await screen.findByRole('button', { name: 'Odtwórz' })
    await user.keyboard('{Shift>}{ArrowRight}{ArrowRight}{/Shift}')
    expect(clock()).toHaveTextContent('0:02,0 /')
    await user.keyboard('{ArrowLeft}')
    // klatka 49 z 25 kl./s, środek klatki
    expect(Number(document.querySelector('video')?.currentTime.toFixed(2))).toBe(1.98)

    // Spacja w polu ostrości strony (nie na przycisku) uruchamia odtwarzanie.
    document.body.focus()
    await user.keyboard(' ')
    expect(screen.getByRole('button', { name: 'Pauza' })).toBeInTheDocument()
    await user.keyboard(' ')
    expect(screen.getByRole('button', { name: 'Odtwórz' })).toBeInTheDocument()
  })

  it('explains when the browser cannot play the codec, keeping the timeline', async () => {
    HTMLMediaElement.prototype.canPlayType = () => ''
    setup({ ...ANALYSIS, media: { ...ANALYSIS.media, video_codec: 'h265' } })
    expect(await screen.findByText('Ta przeglądarka nie odtworzy materiału')).toBeInTheDocument()
    expect(screen.getByText(/H\.265 \(HEVC\)/)).toBeInTheDocument()
    expect(document.querySelector('video')).toBeNull()
    expect(screen.getByRole('region', { name: 'Oś czasu' })).toBeInTheDocument()
  })

  it('uses an audio player and only the speech row for MP3', async () => {
    setup(
      {
        media: { ...ANALYSIS.media, container: 'mp3', video_codec: 'brak', audio_codec: 'mp3', width: null, height: null, fps: null, frame_count: null },
        tracks: [],
        segments: ANALYSIS.segments,
      },
      reviewJob({ source: 'sonda.mp3', container: 'mp3', video_codec: 'brak' }),
    )
    expect(await screen.findByText(/Materiał dźwiękowy/)).toBeInTheDocument()
    expect(document.querySelector('audio')).not.toBeNull()
    expect(document.querySelector('video')).toBeNull()
    expect(screen.queryByRole('list', { name: 'Twarz — obiekty' })).toBeNull()
  })

  it('does not load the analysis of a job that is not in review', async () => {
    const { api } = setup(ANALYSIS, reviewJob({ status: 'gotowe' }))
    expect(await screen.findByText('To zadanie nie czeka na przegląd')).toBeInTheDocument()
    expect(api.callsTo('GET', '/api/jobs/j1/analysis')).toHaveLength(0)
  })

  it('has no accessibility violations', async () => {
    const { container } = setup()
    await screen.findByRole('region', { name: 'Oś czasu' })
    await expectNoAxeViolations(container)
  })
})
