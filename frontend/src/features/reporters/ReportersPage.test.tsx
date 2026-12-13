import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { expectNoAxeViolations } from '../../test/axe'
import { type MockCall, mockApi } from '../../test/mockApi'
import { renderApp } from '../../test/renderApp'
import { MAX_PHOTO_BYTES, toBase64 } from './photos'

const LIST = [
  { id: 1, name: 'Anna Nowak', has_voice: true },
  { id: 2, name: 'Piotr Lis', has_voice: false },
]

function setup(role: 'admin' | 'redaktor' | 'operator', extra: Parameters<typeof mockApi>[0] = {}) {
  const api = mockApi({
    'GET /api/auth/me': { body: { id: 1, login: 'x', role } },
    'GET /api/reporters': { body: LIST },
    ...extra,
  })
  return { api, ...renderApp('/reporterzy') }
}

const jpeg = (name: string, size = 10) => new File([new Uint8Array(size).fill(65)], name, { type: 'image/jpeg' })

afterEach(() => {
  vi.restoreAllMocks()
  localStorage.clear()
  sessionStorage.clear()
})

describe('profile reporterów', () => {
  it('lists profiles with the voice sample state, read-only for non-admins', async () => {
    setup('operator')
    const table = await screen.findByRole('table', { name: 'Profile reporterów' })
    const rows = within(table).getAllByRole('row')
    expect(rows[1]).toHaveTextContent('Anna Nowak')
    expect(rows[1]).toHaveTextContent('Jest — głos rozpoznawany')
    expect(rows[2]).toHaveTextContent('Brak — rozpoznawanie tylko po twarzy')
    expect(screen.queryByRole('button', { name: 'Dodaj profil' })).toBeNull()
    expect(screen.queryByRole('button', { name: /Usuń/ })).toBeNull()
    expect(screen.queryByLabelText(/próbkę głosu/)).toBeNull()
  })

  it('creates a profile from photos sent as base64, never kept in web storage', async () => {
    const user = userEvent.setup({ applyAccept: false })
    const { api } = setup('admin', {
      'POST /api/reporters': ({ body }: MockCall) => ({
        status: 201,
        body: { id: 3, name: (body as { name: string }).name, has_voice: false, photo_count: 3, created_at: '' },
      }),
    })
    await user.click(await screen.findByRole('button', { name: 'Dodaj profil' }))
    const dialog = within(screen.getByRole('dialog', { name: 'Nowy profil reportera' }))

    await user.click(dialog.getByRole('button', { name: 'Utwórz profil' }))
    expect(dialog.getByText('Podaj nazwę profilu.')).toBeInTheDocument()
    expect(dialog.getByRole('alert')).toHaveTextContent('Dodaj co najmniej 3 zdjęcia twarzy (teraz: 0)')

    await user.type(dialog.getByLabelText('Nazwa profilu'), '  Jan Kowalski ')
    const input = dialog.getByLabelText('Wybierz zdjęcia twarzy')
    await user.upload(input, [
      jpeg('a.jpg'),
      jpeg('b.jpg'),
      new File(['x'], 'c.gif', { type: 'image/gif' }),
      jpeg('d.jpg', MAX_PHOTO_BYTES + 1),
    ])
    const problems = dialog.getByRole('alert')
    expect(problems).toHaveTextContent('c.gif: dozwolone są tylko zdjęcia JPEG i PNG.')
    expect(problems).toHaveTextContent('d.jpg: zdjęcie jest większe niż 5 MB.')
    await user.upload(input, [jpeg('e.jpg')])
    expect(dialog.getByRole('list', { name: 'Wybrane zdjęcia: 3 z 10' })).toBeInTheDocument()

    await user.click(dialog.getByRole('button', { name: 'Utwórz profil' }))
    await waitFor(() => expect(api.callsTo('POST', '/api/reporters')).toHaveLength(1))
    const sent = api.callsTo('POST', '/api/reporters')[0].body as { name: string; photos: string[] }
    expect(sent.name).toBe('Jan Kowalski')
    expect(sent.photos).toEqual([await toBase64(jpeg('a.jpg')), await toBase64(jpeg('b.jpg')), await toBase64(jpeg('e.jpg'))])
    expect(await screen.findByText('Dodano profil: Jan Kowalski.')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(localStorage.length + sessionStorage.length).toBe(0)
  })

  it('shows the backend reason when a photo is rejected', async () => {
    const user = userEvent.setup()
    setup('admin', {
      'POST /api/reporters': { status: 422, body: { detail: 'Zdjęcie 2: nie znaleziono twarzy' } },
    })
    await user.click(await screen.findByRole('button', { name: 'Dodaj profil' }))
    const dialog = within(screen.getByRole('dialog'))
    await user.type(dialog.getByLabelText('Nazwa profilu'), 'Jan')
    await user.upload(dialog.getByLabelText('Wybierz zdjęcia twarzy'), [jpeg('a.jpg'), jpeg('b.jpg'), jpeg('c.jpg')])
    await user.click(dialog.getByRole('button', { name: 'Usuń zdjęcie 2: b.jpg' }))
    await user.upload(dialog.getByLabelText('Wybierz zdjęcia twarzy'), [jpeg('d.jpg')])
    await user.click(dialog.getByRole('button', { name: 'Utwórz profil' }))
    expect(await dialog.findByText('Zdjęcie 2: nie znaleziono twarzy')).toBeInTheDocument()
    expect(dialog.getByRole('list', { name: 'Wybrane zdjęcia: 3 z 10' })).toHaveTextContent('d.jpg')
  })

  it('deletes a profile after confirmation', async () => {
    const user = userEvent.setup()
    const { api } = setup('admin', { 'DELETE /api/reporters/2': { status: 204 } })
    await user.click(await screen.findByRole('button', { name: 'Usuń profil Piotr Lis' }))
    const dialog = within(screen.getByRole('alertdialog'))
    expect(dialog.getByText(/Piotr Lis/)).toBeInTheDocument()
    await user.click(dialog.getByRole('button', { name: 'Usuń profil' }))
    await waitFor(() => expect(screen.queryByText('Piotr Lis', { selector: 'td' })).toBeNull())
    expect(api.callsTo('DELETE', '/api/reporters/2')).toHaveLength(1)
  })

  it('sends an optional voice sample with a new profile and checks its format first', async () => {
    const user = userEvent.setup({ applyAccept: false })
    const { api } = setup('admin', {
      'POST /api/reporters': { status: 201, body: { id: 3, name: 'Jan', has_voice: true, photo_count: 3, created_at: '' } },
    })
    await user.click(await screen.findByRole('button', { name: 'Dodaj profil' }))
    const dialog = within(screen.getByRole('dialog'))
    await user.type(dialog.getByLabelText('Nazwa profilu'), 'Jan')
    await user.upload(dialog.getByLabelText('Wybierz zdjęcia twarzy'), [jpeg('a.jpg'), jpeg('b.jpg'), jpeg('c.jpg')])
    const voiceInput = dialog.getByLabelText('Wybierz próbkę głosu')
    await user.upload(voiceInput, new File(['x'], 'glos.ogg', { type: 'audio/ogg' }))
    expect(dialog.getByText('glos.ogg: próbka głosu musi być w formacie WAV, MP3 lub M4A.')).toBeInTheDocument()
    const sample = new File([new Uint8Array(16).fill(7)], 'glos.M4A', { type: '' })
    await user.upload(voiceInput, sample)
    expect(dialog.getByText(/glos\.M4A/)).toBeInTheDocument()
    await user.click(dialog.getByRole('button', { name: 'Utwórz profil' }))
    await waitFor(() => expect(api.callsTo('POST', '/api/reporters')).toHaveLength(1))
    expect((api.callsTo('POST', '/api/reporters')[0].body as { voice: string }).voice).toBe(await toBase64(sample))
  })

  it('adds a voice sample to an existing profile and reports a rejected sample', async () => {
    const user = userEvent.setup()
    let reject = true
    const { api } = setup('admin', {
      'PUT /api/reporters/2/voice': () =>
        reject
          ? { status: 422, body: { detail: 'Próbka głosu musi zawierać co najmniej 30 s mowy' } }
          : { body: { id: 2, name: 'Piotr Lis', has_voice: true } },
    })
    const input = await screen.findByLabelText('Dodaj próbkę głosu: Piotr Lis')
    const sample = new File([new Uint8Array(8)], 'piotr.wav', { type: 'audio/wav' })
    await user.upload(input, sample)
    expect(await screen.findByText('Próbka głosu musi zawierać co najmniej 30 s mowy')).toBeInTheDocument()

    reject = false
    await user.upload(screen.getByLabelText('Dodaj próbkę głosu: Piotr Lis'), sample)
    expect(await screen.findByText('Zapisano próbkę głosu: Piotr Lis.')).toBeInTheDocument()
    expect(screen.getByLabelText('Zmień próbkę głosu: Piotr Lis')).toBeInTheDocument()
    expect(api.callsTo('PUT', '/api/reporters/2/voice')[1].body).toEqual({ voice: await toBase64(sample) })
  })

  it('has no accessibility violations, also with the form open', async () => {
    const user = userEvent.setup()
    const { container } = setup('admin')
    await screen.findByRole('table')
    await expectNoAxeViolations(container)
    await user.click(screen.getByRole('button', { name: 'Dodaj profil' }))
    await expectNoAxeViolations(document.body)
  })
})
