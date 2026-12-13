import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { expectNoAxeViolations } from '../../../test/axe'
import { mockApi } from '../../../test/mockApi'
import { renderApp } from '../../../test/renderApp'
import { splitPeriod } from '../../../format'

const VIDEO = { container: 'mp4', video_codec: 'h264', audio_codec: 'aac', width: 1920, height: 1080, duration_s: 250 }
const AUDIO = { container: 'mp3', video_codec: 'brak', audio_codec: 'mp3', width: null, height: null, duration_s: 90 }

let uploadCount = 0

function api(extra: Record<string, Parameters<typeof mockApi>[0][string]> = {}) {
  uploadCount = 0
  const ids = new Map<string, string>()
  return mockApi({
    'GET /api/auth/me': { body: { id: 3, login: 'ola', role: 'operator' } },
    'GET /api/reporters': {
      body: [
        { id: 1, name: 'Anna Reporterka', has_voice: true },
        { id: 2, name: 'Piotr Bez Głosu', has_voice: false },
      ],
    },
    'GET /api/settings/retention': {
      body: { default_retention_s: 604800, max_retention_s: 1209600, min_retention_s: 5, limit_retention_s: 2592000 },
    },
    'POST /api/uploads': ({ body }) => {
      const id = `u${++uploadCount}`
      ids.set(id, (body as { filename: string }).filename)
      return { status: 201, body: { id, chunk_bytes: 8 * 1024 * 1024, received: 0 } }
    },
    'PUT /api/uploads/*': { body: { received: 10 } },
    'POST /api/uploads/*/complete': ({ path }) => {
      const id = path.split('/')[3]
      return { body: { media: ids.get(id)?.endsWith('.mp3') ? AUDIO : VIDEO } }
    },
    ...extra,
  })
}

function media(name: string) {
  return new File([new Uint8Array(10)], name, { lastModified: 1 })
}

async function pick(...names: string[]) {
  // Przeciągnięte pliki nie są filtrowane przez ``accept``: test ma objąć też takie.
  const user = userEvent.setup({ applyAccept: false })
  await user.upload(await screen.findByLabelText('Wybierz pliki z dysku'), names.map(media))
  return user
}

beforeEach(() => window.sessionStorage.clear())
afterEach(() => vi.unstubAllGlobals())

describe('nowe zadanie', () => {
  it('splits retention into the largest whole unit', () => {
    expect(splitPeriod(604800)).toEqual({ amount: 7, unit: 86400 })
    expect(splitPeriod(5400)).toEqual({ amount: 90, unit: 60 })
    expect(splitPeriod(5)).toEqual({ amount: 5, unit: 1 })
  })

  it('uploads files and creates a batch with the chosen settings', async () => {
    const mock = api({
      'POST /api/jobs': {
        body: {
          batch_id: 'b1',
          results: [
            { upload_id: 'u1', job_id: 'j1', error: null },
            { upload_id: 'u2', job_id: 'j2', error: null },
          ],
        },
      },
      'GET /api/jobs': { body: { items: [], total: 0 } },
    })
    const { container, router } = renderApp('/zadania/nowe')
    const user = await pick('a.mp4', 'b.mov')

    const submit = await screen.findByRole('button', { name: 'Utwórz zadania (2)' })
    await waitFor(() => expect(submit).toBeEnabled())
    await expectNoAxeViolations(container)
    await user.click(screen.getByLabelText('Tekst'))
    await user.click(screen.getByLabelText('Anna Reporterka'))
    await user.click(screen.getByLabelText('Pikselizacja'))
    await user.click(submit)

    await waitFor(() => expect(router.state.location.pathname).toBe('/zadania'))
    expect(mock.callsTo('POST', '/api/jobs')[0].body).toEqual({
      upload_ids: ['u1', 'u2'],
      categories: ['twarze', 'glos'],
      text_strict_mode: false,
      language: 'auto',
      reporter_ids: [1],
      retention_s: 604800,
      mask_style: 'pikselizacja',
      audio_redaction: 'bip',
    })
  })

  it('allows at most 10 files and rejects other formats before sending', async () => {
    api()
    renderApp('/zadania/nowe')
    await pick(...Array.from({ length: 11 }, (_, i) => `plik${i}.mp4`), 'zdjecie.jpg')

    expect(await screen.findByText(/W jednej partii może być najwyżej 10 plików/)).toBeInTheDocument()
    expect(screen.getByText(/zdjecie\.jpg: nieobsługiwany format/)).toBeInTheDocument()
    expect(within(screen.getByRole('list', { name: 'Wybrane pliki' })).getAllByRole('listitem')).toHaveLength(10)
  })

  it('MP3: only the Voice category and only reporters with a voice sample', async () => {
    api()
    renderApp('/zadania/nowe')
    await pick('sonda.mp3')

    expect(await screen.findByText('Dla plików MP3 dostępna jest tylko kategoria Głos.')).toBeInTheDocument()
    expect(screen.getByLabelText('Twarze')).toBeDisabled()
    expect(screen.getByLabelText('Twarze')).not.toBeChecked()
    expect(screen.getByLabelText('Głos')).toBeChecked()
    expect(screen.getByLabelText('Piotr Bez Głosu')).toBeDisabled()
    expect(screen.getByLabelText('Anna Reporterka')).toBeEnabled()
    expect(screen.queryByRole('group', { name: 'Styl maski' })).not.toBeInTheDocument()
  })

  it('validates the retention period against administrator limits', async () => {
    api()
    renderApp('/zadania/nowe')
    const user = await pick('a.mp4')
    const amount = await screen.findByLabelText('Okres')

    await user.clear(amount)
    await user.type(amount, '30')

    expect(screen.getByText('Podaj okres od 5 s do 14 d')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Utwórz zadanie' })).toBeDisabled())
  })

  it('shows a per-file error from the batch and keeps the failed file', async () => {
    api({
      'POST /api/jobs': {
        body: {
          batch_id: 'b1',
          results: [
            { upload_id: 'u1', job_id: 'j1', error: null },
            { upload_id: 'u2', job_id: null, error: 'Plik nie został wgrany ani sprawdzony' },
          ],
        },
      },
    })
    renderApp('/zadania/nowe')
    const user = await pick('a.mp4', 'b.mp4')
    const submit = await screen.findByRole('button', { name: 'Utwórz zadania (2)' })
    await waitFor(() => expect(submit).toBeEnabled())
    await user.click(submit)

    expect(await screen.findByText('Plik nie został wgrany ani sprawdzony')).toBeInTheDocument()
    expect(screen.getByText(/Utworzono zadania: 1\. Nie udało się dla plików: 1/)).toBeInTheDocument()
    expect(screen.queryByText('a.mp4')).not.toBeInTheDocument()
    expect(screen.getByText('b.mp4')).toBeInTheDocument()
  })

  it('shows the validation reason when a file is rejected', async () => {
    api({ 'POST /api/uploads/*/complete': { status: 422, body: { detail: 'Rozdzielczość poniżej 1280×720' } } })
    renderApp('/zadania/nowe')
    await pick('maly.mp4')

    expect(await screen.findByText('Rozdzielczość poniżej 1280×720')).toBeInTheDocument()
    expect(screen.getByText('Odrzucony')).toBeInTheDocument()
  })
})
