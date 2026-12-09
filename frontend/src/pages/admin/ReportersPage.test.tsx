import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Reporter } from '../../api/types'
import { expectNoAxeViolations } from '../../test/axe'
import { renderWithProviders } from '../../test/render'
import { admin, server } from '../../test/server'
import { ReportersPage } from './ReportersPage'

const PROFILES: Reporter[] = [
  { id: 1, name: 'Anna Reporterka', has_voice: true, photo_count: 5, created_at: '2026-11-20T09:30:00Z' },
  { id: 2, name: 'Piotr Nowak', has_voice: false, photo_count: 3, created_at: '2026-12-01T14:00:00Z' },
]

const photo = (name: string, content = name, type = 'image/jpeg') => new File([content], name, { type })

function reportersApi(created: () => Response = () => HttpResponse.json({ ...PROFILES[1], id: 3, name: 'Ola' }, { status: 201 })) {
  const sent: { name: string; photos: string[] }[] = []
  const deleted: string[] = []
  server.use(
    http.get('/api/reporters', () => HttpResponse.json(PROFILES)),
    http.post('/api/reporters', async ({ request }) => {
      sent.push((await request.json()) as { name: string; photos: string[] })
      return created()
    }),
    http.delete('/api/reporters/:id', ({ params }) => {
      deleted.push(String(params.id))
      return new HttpResponse(null, { status: 204 })
    }),
  )
  return { sent, deleted }
}

describe('ReportersPage (WF-42, T-28)', () => {
  let urls: string[]
  const revoke = vi.fn()

  beforeEach(() => {
    urls = []
    revoke.mockClear()
    URL.createObjectURL = vi.fn((file: Blob) => {
      const url = `blob:${(file as File).name}`
      urls.push(url)
      return url
    })
    URL.revokeObjectURL = revoke
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('lists profiles and deletes one after confirmation', async () => {
    const { deleted } = reportersApi()
    const { user, container } = renderWithProviders(<ReportersPage />, { me: admin })

    const anna = await screen.findByRole('row', { name: /^Anna Reporterka/ })
    expect(anna).toHaveTextContent('5')
    expect(anna).toHaveTextContent('Tak')
    expect(screen.getByRole('row', { name: /^Piotr Nowak/ })).toHaveTextContent('Nie')
    await expectNoAxeViolations(container)

    await user.click(within(anna).getByRole('button', { name: 'Usuń profil Anna Reporterka' }))
    const dialog = screen.getByRole('alertdialog', { name: 'Usunąć profil Anna Reporterka?' })
    await user.click(within(dialog).getByRole('button', { name: 'Usuń profil' }))

    await waitFor(() => expect(deleted).toEqual(['1']))
  })

  it('blocks sending fewer than 3 photos (T-28)', async () => {
    const { sent } = reportersApi()
    const { user } = renderWithProviders(<ReportersPage />, { me: admin })
    await screen.findByRole('row', { name: /^Anna Reporterka/ })

    await user.type(screen.getByRole('textbox', { name: 'Imię i nazwisko' }), 'Ola Nowa')
    await user.upload(screen.getByLabelText('Zdjęcia twarzy'), [photo('a.jpg'), photo('b.jpg')])
    expect(screen.getAllByRole('img')).toHaveLength(2)
    await user.click(screen.getByRole('button', { name: 'Dodaj profil' }))

    expect(screen.getByText('Dodaj co najmniej 3 zdjęcia (wybrano 2).')).toBeInTheDocument()
    expect(sent).toHaveLength(0)
  })

  it('sends 3 photos as base64 and releases the previews (T-28)', async () => {
    const { sent } = reportersApi()
    const { user } = renderWithProviders(<ReportersPage />, { me: admin })
    await screen.findByRole('row', { name: /^Anna Reporterka/ })

    await user.type(screen.getByRole('textbox', { name: 'Imię i nazwisko' }), 'Ola Nowa')
    await user.upload(screen.getByLabelText('Zdjęcia twarzy'), [photo('a.jpg', 'AAA'), photo('b.png', 'BBB', 'image/png'), photo('c.jpg', 'CCC')])
    await user.click(screen.getByRole('button', { name: 'Dodaj profil' }))

    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0]).toEqual({ name: 'Ola Nowa', photos: [btoa('AAA'), btoa('BBB'), btoa('CCC')] })
    expect(await screen.findByText('Profil Ola Nowa zapisany')).toBeInTheDocument()
    expect(revoke.mock.calls.map(([url]) => url).sort()).toEqual([...urls].sort())
    expect(screen.queryAllByRole('img')).toHaveLength(0)
  })

  it('shows a server error next to the photo it concerns (T-28)', async () => {
    reportersApi(() => HttpResponse.json({ detail: 'Zdjęcie 2: na zdjęciu nie wykryto twarzy' }, { status: 422 }))
    const { user } = renderWithProviders(<ReportersPage />, { me: admin })
    await screen.findByRole('row', { name: /^Anna Reporterka/ })

    await user.type(screen.getByRole('textbox', { name: 'Imię i nazwisko' }), 'Ola Nowa')
    await user.upload(screen.getByLabelText('Zdjęcia twarzy'), [photo('a.jpg'), photo('b.jpg'), photo('c.jpg')])
    await user.click(screen.getByRole('button', { name: 'Dodaj profil' }))

    const thumbnails = await screen.findByRole('list', { name: 'Wybrane zdjęcia' })
    const second = within(thumbnails).getAllByRole('listitem')[1]
    expect(await within(second).findByText('Zdjęcie 2: na zdjęciu nie wykryto twarzy')).toBeInTheDocument()
    expect(within(thumbnails).getAllByRole('listitem')[0]).not.toHaveTextContent('nie wykryto')
  })

  it('rejects files of the wrong type or size before sending', async () => {
    const { sent } = reportersApi()
    renderWithProviders(<ReportersPage />, { me: admin })
    // Bez filtra `accept`: sprawdzenie typu po stronie strony, jak przy przeciągnięciu pliku.
    const user = userEvent.setup({ applyAccept: false })
    await screen.findByRole('row', { name: /^Anna Reporterka/ })
    const big = photo('d.jpg')
    Object.defineProperty(big, 'size', { value: 6 * 1024 * 1024 })

    await user.type(screen.getByRole('textbox', { name: 'Imię i nazwisko' }), 'Ola Nowa')
    await user.upload(screen.getByLabelText('Zdjęcia twarzy'), [photo('a.jpg'), photo('b.gif', 'x', 'image/gif'), photo('c.jpg'), big])
    await user.click(screen.getByRole('button', { name: 'Dodaj profil' }))

    expect(screen.getByText('Zdjęcie 2: dozwolone są tylko pliki JPEG i PNG.')).toBeInTheDocument()
    expect(screen.getByText('Zdjęcie 4 jest większe niż 5 MB.')).toBeInTheDocument()
    expect(sent).toHaveLength(0)

    await user.click(screen.getByRole('button', { name: 'Usuń zdjęcie 2' }))
    expect(screen.getAllByRole('img')).toHaveLength(3)
    expect(revoke).toHaveBeenCalledWith('blob:b.gif')
  })
})
