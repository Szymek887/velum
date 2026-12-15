import { keepPreviousData, useQueries } from '@tanstack/react-query'
import { useCallback } from 'react'
import { apiFetch } from '../../api/client'
import type { Boxes } from '../../api/types'
import type { Rect } from './geometry'
import { boxesKey } from './reviewApi'

/** Okno ramek: 10 s materiału, w granicach limitu API (1500 klatek). */
export function windowSize(fps: readonly [number, number] | null) {
  const perSecond = fps ? fps[0] / fps[1] : 25
  return Math.max(25, Math.min(1500, Math.round(perSecond * 10)))
}

export interface FrameBox {
  trackId: number
  rect: Rect
}

type Index = Map<number, FrameBox[]>

function index(data: Boxes): Index {
  const byFrame: Index = new Map()
  for (const [trackId, rows] of Object.entries(data.tracks)) {
    for (const [frame, x, y, w, h] of rows) {
      const list = byFrame.get(frame) ?? []
      list.push({ trackId: Number(trackId), rect: { x, y, w, h } })
      byFrame.set(frame, list)
    }
  }
  return byFrame
}

/**
 * Ramki masek oknami wokół bieżącej klatki, z wyprzedzeniem następnego okna. Klucz zawiera
 * wersję korekt, więc po korekcie albo zakończeniu śledzenia ramki są pobierane od nowa.
 */
export function useBoxes(jobId: string, version: number, frame: number, fps: readonly [number, number] | null, enabled: boolean) {
  const size = windowSize(fps)
  const current = Math.floor(frame / size)
  const windows = [current, current + 1]
  const results = useQueries({
    queries: windows.map((k) => ({
      queryKey: [...boxesKey(jobId), version, k],
      queryFn: () => apiFetch<Boxes>(`/api/jobs/${jobId}/boxes?from_frame=${k * size}&to_frame=${(k + 1) * size - 1}`),
      select: index,
      enabled,
      staleTime: Infinity,
      placeholderData: keepPreviousData,
    })),
  })
  const here = results[0].data
  const ahead = results[1].data
  return useCallback(
    (at: number): FrameBox[] => {
      const k = Math.floor(at / size)
      const found = k === current ? here : k === current + 1 ? ahead : undefined
      return found?.get(at) ?? []
    },
    [current, here, ahead, size],
  )
}
