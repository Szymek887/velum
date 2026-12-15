import { http, HttpResponse } from 'msw'
import { beforeEach, describe, expect, it } from 'vitest'
import { server } from '../test/server'
import { FileUpload, forgetStored, MIB, storedUploads, type UploadSnapshot } from './uploader'

const ID = '7d8c2a35-3b1e-4a35-9a8e-2a1f5b0c9d11'

function file(size: number, name = 'wywiad.mp4') {
  return new File([new Uint8Array(size)], name, { lastModified: 1_765_000_000_000 })
}

interface Put {
  offset: number
  size: number
}

/** Serwer wysyłek: zapamiętuje porcje i pozwala wstrzyknąć błędy kolejnych żądań PUT. */
function uploadServer(options: { size: number; received?: number; chunk?: number; failures?: Array<'network' | 503 | 409> }) {
  const state = { received: options.received ?? 0, puts: [] as Put[], completed: false, deleted: false, created: 0 }
  const failures = [...(options.failures ?? [])]
  server.use(
    http.post('/api/uploads', async ({ request }) => {
      const body = (await request.json()) as { filename: string; size: number }
      state.created += 1
      expect(body.size).toBe(options.size)
      return HttpResponse.json({ id: ID, chunk_bytes: options.chunk ?? MIB, received: 0 }, { status: 201 })
    }),
    http.get(`/api/uploads/${ID}`, () =>
      HttpResponse.json({ id: ID, filename: 'wywiad.mp4', size: options.size, received: state.received, complete: false, media: null }),
    ),
    http.put(`/api/uploads/${ID}`, async ({ request }) => {
      const failure = failures.shift()
      if (failure === 'network') return HttpResponse.error()
      if (failure === 503) return HttpResponse.json({ detail: 'Przeciążenie' }, { status: 503 })
      const offset = Number(request.headers.get('Upload-Offset'))
      if (failure === 409 || offset !== state.received) {
        return HttpResponse.json({ detail: `Nieprawidłowe przesunięcie porcji; serwer ma ${state.received} B pliku` }, { status: 409 })
      }
      const size = (await request.arrayBuffer()).byteLength
      state.puts.push({ offset, size })
      state.received = offset + size
      return HttpResponse.json({ received: state.received })
    }),
    http.post(`/api/uploads/${ID}/complete`, () => {
      state.completed = true
      return HttpResponse.json({ media: { container: 'mp4', video_codec: 'h264', duration_s: 252.4, width: 1920, height: 1080 } })
    }),
    http.delete(`/api/uploads/${ID}`, () => {
      state.deleted = true
      return new HttpResponse(null, { status: 204 })
    }),
  )
  return state
}

function track(upload: FileUpload) {
  const seen: UploadSnapshot[] = []
  upload.subscribe((snapshot) => seen.push(snapshot))
  return seen
}

const noWait = { sleep: async () => undefined }

beforeEach(() => sessionStorage.clear())

describe('FileUpload', () => {
  it('sends 1 MiB chunks with offsets, the last one shorter, then completes', async () => {
    const state = uploadServer({ size: 2.5 * MIB })
    const upload = new FileUpload(file(2.5 * MIB), noWait)
    const seen = track(upload)

    await upload.start()

    expect(state.puts).toEqual([
      { offset: 0, size: MIB },
      { offset: MIB, size: MIB },
      { offset: 2 * MIB, size: 0.5 * MIB },
    ])
    expect(state.completed).toBe(true)
    expect(upload.snapshot).toMatchObject({ state: 'ready', sent: 2.5 * MIB, uploadId: ID })
    expect(upload.snapshot.media?.container).toBe('mp4')
    expect(seen.map((s) => s.state)).toContain('verifying')
  })

  it('uses the chunk size from the server', async () => {
    const state = uploadServer({ size: 5 * MIB, chunk: 2 * MIB })

    await new FileUpload(file(5 * MIB), noWait).start()

    expect(state.puts.map((p) => p.size)).toEqual([2 * MIB, 2 * MIB, MIB])
  })

  it('resumes a stored upload from what the server has', async () => {
    const state = uploadServer({ size: 3 * MIB, received: 2 * MIB })
    const original = file(3 * MIB)
    sessionStorage.setItem(
      'velum:uploads',
      JSON.stringify([{ id: ID, name: original.name, size: original.size, lastModified: original.lastModified, chunkBytes: MIB }]),
    )

    const upload = new FileUpload(file(3 * MIB), noWait)
    await upload.start()

    expect(state.created).toBe(0)
    expect(state.puts).toEqual([{ offset: 2 * MIB, size: MIB }])
  })

  it('retries after network errors with growing delays', async () => {
    const state = uploadServer({ size: 2 * MIB, failures: ['network', 503] })
    const delays: number[] = []
    const upload = new FileUpload(file(2 * MIB), { sleep: async (ms) => void delays.push(ms) })

    await upload.start()

    expect(delays).toEqual([1000, 2000])
    expect(state.puts).toHaveLength(2)
    expect(upload.snapshot.state).toBe('ready')
  })

  it('stops after three retries and can be resumed by the user', async () => {
    const state = uploadServer({ size: 2 * MIB, failures: ['network', 'network', 'network', 'network'] })
    const upload = new FileUpload(file(2 * MIB), noWait)

    await upload.start()

    expect(upload.snapshot.state).toBe('failed')
    expect(upload.snapshot.error).toBe('Brak połączenia z serwerem. Sprawdź sieć i spróbuj ponownie.')
    expect(state.puts).toHaveLength(0)

    await upload.resume()

    expect(upload.snapshot.state).toBe('ready')
    expect(state.puts).toHaveLength(2)
  })

  it('asks the server where to continue after an offset conflict', async () => {
    const state = uploadServer({ size: 2 * MIB, failures: [409] })

    await new FileUpload(file(2 * MIB), noWait).start()

    expect(state.puts).toEqual([
      { offset: 0, size: MIB },
      { offset: MIB, size: MIB },
    ])
  })

  it('shows the reason a file was rejected (WF-05, T-22)', async () => {
    server.use(
      http.post('/api/uploads', () =>
        HttpResponse.json({ detail: 'Nieobsługiwany format pliku. Dozwolone: MP4, MOV, MP3.' }, { status: 422 }),
      ),
    )
    const upload = new FileUpload(file(MIB, 'nagranie.avi'), noWait)

    await upload.start()

    expect(upload.snapshot).toMatchObject({
      state: 'rejected',
      error: 'Nieobsługiwany format pliku. Dozwolone: MP4, MOV, MP3.',
    })
  })

  it('pauses between chunks and resumes', async () => {
    const state = uploadServer({ size: 3 * MIB })
    const upload = new FileUpload(file(3 * MIB), noWait)
    let paused = false
    upload.subscribe((snapshot) => {
      if (!paused && snapshot.sent === MIB && snapshot.state === 'uploading') {
        paused = true
        upload.pause()
      }
    })

    await upload.start()

    expect(upload.snapshot.state).toBe('paused')
    expect(state.puts).toHaveLength(1)

    await upload.resume()

    expect(upload.snapshot.state).toBe('ready')
    expect(state.puts.map((p) => p.offset)).toEqual([0, MIB, 2 * MIB])
  })

  it('remembers only metadata in sessionStorage and forgets it on removal', async () => {
    const state = uploadServer({ size: MIB })
    const upload = new FileUpload(file(MIB), noWait)
    await upload.start()

    expect(storedUploads()).toEqual([
      { id: ID, name: 'wywiad.mp4', size: MIB, lastModified: 1_765_000_000_000, chunkBytes: MIB },
    ])

    await upload.remove()

    expect(state.deleted).toBe(true)
    expect(storedUploads()).toEqual([])
  })

  it('forgets stored uploads after jobs are created', async () => {
    uploadServer({ size: MIB })
    await new FileUpload(file(MIB), noWait).start()

    forgetStored([ID])

    expect(storedUploads()).toEqual([])
  })
})
