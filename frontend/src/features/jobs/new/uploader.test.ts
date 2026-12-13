import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../../api/client'
import { mockApi } from '../../../test/mockApi'
import { storageKey, uploadFile } from './uploader'

const MiB = 1024 * 1024
const MEDIA = { container: 'mp4', video_codec: 'h264', duration_s: 10 }

function file(size: number, name = 'wywiad_Jan_Kowalski.mp4') {
  return new File([new Uint8Array(size)], name, { lastModified: 1_700_000_000_000 })
}

const noSleep = () => Promise.resolve()

beforeEach(() => {
  window.sessionStorage.clear()
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('uploadFile', () => {
  it('sends chunks from the server offset and completes', async () => {
    const api = mockApi({
      'POST /api/uploads': { status: 201, body: { id: 'u1', chunk_bytes: 2 * MiB, received: 0 } },
      'PUT /api/uploads/u1': ({ headers }) => ({ body: { received: Math.min(5 * MiB, Number(headers.get('upload-offset')) + 2 * MiB) } }),
      'POST /api/uploads/u1/complete': { body: { media: MEDIA } },
    })
    const progress: number[] = []

    const result = await uploadFile(file(5 * MiB), { onProgress: (p) => progress.push(p), sleep: noSleep })

    expect(result).toEqual({ uploadId: 'u1', media: MEDIA })
    expect(api.callsTo('PUT', '/api/uploads/u1').map((c) => c.headers.get('upload-offset'))).toEqual([
      '0',
      String(2 * MiB),
      String(4 * MiB),
    ])
    expect(progress.at(-1)).toBe(1)
    expect(api.callsTo('POST', '/api/uploads')[0].body).toEqual({ filename: 'wywiad_Jan_Kowalski.mp4', size: 5 * MiB })
    expect(window.sessionStorage.length).toBe(0)
  })

  it('retries network errors with backoff', async () => {
    let failures = 2
    mockApi({
      'POST /api/uploads': { status: 201, body: { id: 'u1', chunk_bytes: 8 * MiB, received: 0 } },
      'PUT /api/uploads/u1': () => (failures-- > 0 ? { status: 503, body: { detail: 'x' } } : { body: { received: MiB } }),
      'POST /api/uploads/u1/complete': { body: { media: MEDIA } },
    })
    const sleep = vi.fn((_ms: number) => Promise.resolve())

    await uploadFile(file(MiB), { sleep })

    expect(sleep.mock.calls.map((c) => c[0])).toEqual([1000, 2000])
  })

  it('after 409 reads the server state and resumes from its offset', async () => {
    const api = mockApi({
      'POST /api/uploads': { status: 201, body: { id: 'u1', chunk_bytes: MiB, received: 0 } },
      'PUT /api/uploads/u1': ({ headers }) =>
        headers.get('upload-offset') === String(MiB)
          ? { status: 409, body: { detail: 'Nieprawidłowe przesunięcie porcji' } }
          : { body: { received: Number(headers.get('upload-offset')) + MiB } },
      'GET /api/uploads/u1': { body: { id: 'u1', size: 3 * MiB, received: 2 * MiB, complete: false, media: null } },
      'POST /api/uploads/u1/complete': { body: { media: MEDIA } },
    })

    await uploadFile(file(3 * MiB), { sleep: noSleep })

    expect(api.callsTo('PUT', '/api/uploads/u1').map((c) => c.headers.get('upload-offset'))).toEqual([
      '0',
      String(MiB),
      String(2 * MiB),
    ])
  })

  it('resumes an interrupted upload of the same file after reload', async () => {
    window.sessionStorage.setItem(await storageKey(file(3 * MiB)), JSON.stringify({ id: 'old' }))
    const api = mockApi({
      'GET /api/uploads/old': { body: { id: 'old', size: 3 * MiB, received: 2 * MiB, complete: false, media: null } },
      'PUT /api/uploads/old': { body: { received: 3 * MiB } },
      'POST /api/uploads/old/complete': { body: { media: MEDIA } },
    })

    await uploadFile(file(3 * MiB), { sleep: noSleep })

    expect(api.callsTo('POST', '/api/uploads')).toHaveLength(0)
    expect(api.callsTo('PUT', '/api/uploads/old')[0].headers.get('upload-offset')).toBe(String(2 * MiB))
  })

  it('gives different keys to copies with the same size and date', async () => {
    expect(await storageKey(file(MiB, 'a.mp4'))).not.toBe(await storageKey(file(MiB, 'b.mp4')))
  })

  it('keeps no file name in storage', async () => {
    mockApi({
      'POST /api/uploads': { status: 201, body: { id: 'u1', chunk_bytes: MiB, received: 0 } },
      'PUT /api/uploads/u1': () => ({ status: 400, body: { detail: 'stop' } }),
    })

    await uploadFile(file(2 * MiB), { sleep: noSleep }).catch(() => undefined)

    const dump = JSON.stringify(Object.entries(window.sessionStorage))
    expect(dump).not.toContain('Kowalski')
  })

  it('reports validation rejection with the server reason and forgets the upload', async () => {
    mockApi({
      'POST /api/uploads': { status: 201, body: { id: 'u1', chunk_bytes: MiB, received: 0 } },
      'PUT /api/uploads/u1': { body: { received: MiB } },
      'POST /api/uploads/u1/complete': { status: 422, body: { detail: 'Długość przekracza 30 minut' } },
    })

    const error = await uploadFile(file(MiB), { sleep: noSleep }).catch((e: unknown) => e)

    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).message).toBe('Długość przekracza 30 minut')
    expect(window.sessionStorage.length).toBe(0)
  })

  it('cancel aborts and deletes the upload', async () => {
    const controller = new AbortController()
    const api = mockApi({
      'POST /api/uploads': { status: 201, body: { id: 'u1', chunk_bytes: MiB, received: 0 } },
      'PUT /api/uploads/u1': () => {
        controller.abort()
        return { body: { received: MiB } }
      },
      'DELETE /api/uploads/u1': { status: 204 },
    })

    const error = await uploadFile(file(3 * MiB), { signal: controller.signal, sleep: noSleep }).catch((e: unknown) => e)

    expect((error as Error).name).toBe('AbortError')
    expect(api.callsTo('DELETE', '/api/uploads/u1')).toHaveLength(1)
    expect(window.sessionStorage.length).toBe(0)
  })
})
