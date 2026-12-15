import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { beforeEach, describe, expect, it } from 'vitest'
import type { JobCreate } from '../../api/types'
import { expectNoAxeViolations } from '../../test/axe'
import { renderWithProviders } from '../../test/render'
import { redaktor, server } from '../../test/server'
import { MIB } from '../../upload/uploader'
import { filesLabel } from './labels'
import { NewJobPage } from './NewJobPage'

const MEDIA = {
  mp4: { container: 'mp4', video_codec: 'h264', width: 1920, height: 1080, duration_s: 252.4 },
  mp3: { container: 'mp3', video_codec: 'brak', width: null, height: null, duration_s: 1805 },
}

function file(name: string, size = MIB) {
  return new File([new Uint8Array(size)], name, { lastModified: 1_765_000_000_000 })
}

/** API nowego zadania: wysyłki (identyfikator z nazwy pliku), profile, retencja, zadania. */
function api() {
  const state = { created: [] as JobCreate[], jobsResponse: null as Response | null }
  server.use(
    http.get('/api/reporters', () =>
      HttpResponse.json([
        { id: 1, name: 'Jan Kowalski', has_voice: true },
        { id: 2, name: 'Ewa Nowak', has_voice: false },
      ]),
    ),
    http.get('/api/settings/retention', () =>
      HttpResponse.json({ default_retention_s: 259200, max_retention_s: 604800, min_retention_s: 5, limit_retention_s: 604800 }),
    ),
    http.post('/api/uploads', async ({ request }) => {
      const { filename } = (await request.json()) as { filename: string }
      if (filename.endsWith('.avi')) {
        return HttpResponse.json({ detail: 'Nieobsługiwany format pliku. Dozwolone: MP4, MOV, MP3.' }, { status: 422 })
      }
      return HttpResponse.json({ id: `u-${filename}`, chunk_bytes: 8 * MIB, received: 0 }, { status: 201 })
    }),
    http.put('/api/uploads/:id', async ({ request }) => {
      const size = (await request.arrayBuffer()).byteLength
      return HttpResponse.json({ received: Number(request.headers.get('Upload-Offset')) + size })
    }),
    http.post('/api/uploads/:id/complete', ({ params }) =>
      HttpResponse.json({ media: String(params.id).endsWith('.mp3') ? MEDIA.mp3 : MEDIA.mp4 }),
    ),
    http.post('/api/jobs', async ({ request }) => {
      const body = (await request.json()) as JobCreate
      state.created.push(body)
      if (state.jobsResponse) return state.jobsResponse
      return HttpResponse.json({
        batch_id: body.upload_ids.length > 1 ? 'partia-1' : null,
        results: body.upload_ids.map((id) => ({ upload_id: id, job_id: `job-${id}`, error: null })),
      })
    }),
  )
  return state
}

function renderPage() {
  return renderWithProviders(<NewJobPage />, {
    me: redaktor,
    path: '/zadania/nowe',
    route: '/zadania/nowe',
    routes: [{ path: '/zadania', element: <h1>Lista zadań</h1> }],
  })
}

async function choose(user: ReturnType<typeof userEvent.setup>, ...files: File[]) {
  await user.upload(await screen.findByLabelText('Wybierz pliki z dysku'), files)
}

async function waitReady(name: string) {
  const row = await screen.findByRole('listitem', { name })
  await within(row).findByText('Sprawdzony', {}, { timeout: 3000 })
  return row
}

beforeEach(() => sessionStorage.clear())

describe('filesLabel', () => {
  it('declines the number of files', () => {
    expect(filesLabel(1)).toBe('1 plik')
    expect(filesLabel(3)).toBe('3 pliki')
    expect(filesLabel(5)).toBe('5 plików')
    expect(filesLabel(22)).toBe('22 pliki')
    expect(filesLabel(12)).toBe('12 plików')
  })
})

describe('NewJobPage', () => {
  it('uploads files and runs a batch', async () => {
    const state = api()
    const { user, container } = renderPage()

    expect(await screen.findByRole('heading', { name: 'Nowe zadanie anonimizacji' })).toBeInTheDocument()
    const run = await screen.findByRole('button', { name: /Uruchom anonimizację/ })
    expect(run).toBeDisabled()

    await choose(user, file('wywiad_rynek_0312.mp4', 3 * MIB), file('sonda_plac.mov'))
    const row = await waitReady('wywiad_rynek_0312.mp4')
    expect(row).toHaveTextContent('MP4, 1920×1080, 4:12')
    await waitReady('sonda_plac.mov')
    await expectNoAxeViolations(container)

    expect(run).toHaveAccessibleName('Uruchom anonimizację (2 pliki)')
    await user.click(screen.getByRole('checkbox', { name: /Jan Kowalski/ }))
    await user.click(run)

    expect(await screen.findByRole('heading', { name: 'Lista zadań' })).toBeInTheDocument()
    expect(state.created).toEqual([
      {
        upload_ids: ['u-wywiad_rynek_0312.mp4', 'u-sonda_plac.mov'],
        categories: ['twarze', 'tekst', 'glos'],
        text_strict_mode: false,
        language: 'auto',
        reporter_ids: [1],
        retention_s: 259200,
        mask_style: 'wypelnienie',
        audio_redaction: 'bip',
      },
    ])
    expect(sessionStorage.getItem('velum:uploads')).toBeNull()
  })

  it('locks voice and voiceless profiles when the batch has MP3', async () => {
    api()
    const { user } = renderPage()

    await choose(user, file('wywiad.mp4'), file('rozmowa_tel.mp3'))
    await waitReady('rozmowa_tel.mp3')

    expect(screen.getByText('Dla MP3 dostępna tylko kategoria Głos.')).toBeInTheDocument()
    const voice = screen.getByRole('checkbox', { name: /Głos i dane osobowe w mowie/ })
    expect(voice).toBeChecked()
    expect(voice).toBeDisabled()
    expect(screen.getByRole('checkbox', { name: /Twarze/ })).toBeEnabled()
    expect(screen.getByRole('checkbox', { name: /Ewa Nowak/ })).toBeDisabled()
    expect(screen.getByRole('checkbox', { name: /Jan Kowalski/ })).toBeEnabled()
  })

  it('shows why a file was rejected and runs only the checked ones (T-22)', async () => {
    api()
    const { container } = renderPage()
    const user = userEvent.setup({ applyAccept: false })

    await choose(user, file('nagranie.avi'), file('wywiad.mp4'))

    const rejected = await screen.findByRole('listitem', { name: 'nagranie.avi' })
    expect(await within(rejected).findByText('Nieobsługiwany format pliku. Dozwolone: MP4, MOV, MP3.')).toBeInTheDocument()
    await waitReady('wywiad.mp4')
    expect(screen.getByRole('button', { name: 'Uruchom anonimizację (1 plik)' })).toBeEnabled()
    await expectNoAxeViolations(container)

    await user.click(within(rejected).getByRole('button', { name: 'Usuń nagranie.avi' }))
    expect(screen.queryByRole('listitem', { name: 'nagranie.avi' })).not.toBeInTheDocument()
  })

  it('keeps retention within the administrator limits (T-27)', async () => {
    const state = api()
    const { user } = renderPage()

    const value = await screen.findByLabelText('Okres przechowywania')
    expect(value).toHaveValue(3)
    expect(screen.getByLabelText('Jednostka')).toHaveValue('d')
    expect(value).toHaveAccessibleDescription(/Od 5 sekund do 7 dni/)
    await choose(user, file('wywiad.mp4'))
    await waitReady('wywiad.mp4')

    await user.clear(value)
    await user.type(value, '8')
    await user.click(screen.getByRole('button', { name: 'Uruchom anonimizację (1 plik)' }))

    expect(value).toHaveAccessibleDescription(/Retencja może wynosić od 5 sekund do 7 dni/)
    expect(state.created).toEqual([])

    // Administrator obniżył limit po wczytaniu strony: komunikat z backendu przy polu.
    state.jobsResponse = HttpResponse.json({ detail: 'Retencja musi wynosić od 5 s do 86400 s' }, { status: 422 })
    await user.clear(value)
    await user.type(value, '2')
    await user.click(screen.getByRole('button', { name: 'Uruchom anonimizację (1 plik)' }))

    expect(await screen.findByText('Retencja musi wynosić od 5 s do 86400 s')).toBeInTheDocument()
    expect(value).toHaveAccessibleDescription(/Retencja musi wynosić od 5 s do 86400 s/)
  })

  it('shows files the server did not accept as jobs', async () => {
    const state = api()
    const { user } = renderPage()
    await choose(user, file('wywiad.mp4'), file('rozmowa.mp3'))
    await waitReady('rozmowa.mp3')
    state.jobsResponse = HttpResponse.json({
      batch_id: 'partia-1',
      results: [
        { upload_id: 'u-wywiad.mp4', job_id: 'job-1', error: null },
        { upload_id: 'u-rozmowa.mp3', job_id: null, error: 'Profil reportera bez próbki głosu' },
      ],
    })

    await user.click(screen.getByRole('button', { name: 'Uruchom anonimizację (2 pliki)' }))

    const row = await screen.findByRole('listitem', { name: 'rozmowa.mp3' })
    expect(await within(row).findByText('Profil reportera bez próbki głosu')).toBeInTheDocument()
    expect(screen.queryByRole('listitem', { name: 'wywiad.mp4' })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Zobacz uruchomione zadania' })).toHaveAttribute('href', '/zadania?partia=partia-1')
  })

  it('offers to resume uploads left after a page refresh', async () => {
    api()
    sessionStorage.setItem(
      'velum:uploads',
      JSON.stringify([{ id: 'u-stary.mp4', name: 'stary.mp4', size: 2 * MIB, lastModified: 1_765_000_000_000, chunkBytes: 8 * MIB }]),
    )
    server.use(
      http.get('/api/uploads/u-stary.mp4', () =>
        HttpResponse.json({ id: 'u-stary.mp4', filename: 'stary.mp4', size: 2 * MIB, received: MIB, complete: false, media: null }),
      ),
    )
    const { user } = renderPage()

    expect(await screen.findByText(/stary\.mp4/)).toBeInTheDocument()
    expect(screen.getByText(/Wskaż te same pliki, żeby dokończyć wysyłkę/)).toBeInTheDocument()

    await choose(user, file('stary.mp4', 2 * MIB))

    await waitReady('stary.mp4')
    expect(screen.queryByText(/Wskaż te same pliki/)).not.toBeInTheDocument()
  })
})
