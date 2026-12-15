import { useEffect, useRef, useState } from 'react'
import type { Media, Track } from '../../api/types'
import { expandMask, toElement, type Size } from './geometry'
import { trackName } from './labels'
import type { FrameBox } from './useBoxes'

/** `fill` – maski jak w wyniku (pełny kolor), `outline` – obrysy z etykietami na oryginale. */
export type OverlayMode = 'fill' | 'outline' | 'none'

const SYGNAL = '#f2b705'
const TUSZ = '#18212e'
const REPORTER = '#4cc38a'
const WYLACZONA = '#e6eaee'

interface MaskOverlayProps {
  media: Media
  boxes: FrameBox[]
  tracks: Map<number, Track>
  mode: OverlayMode
  /** Zaznaczony obiekt z listy: grubszy obrys. */
  selected?: number | null
}

function label(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, background: string, color: string) {
  ctx.font = '600 13px "Atkinson Hyperlegible Next", system-ui, sans-serif'
  const width = ctx.measureText(text).width + 10
  const top = Math.max(0, y - 20)
  ctx.fillStyle = background
  ctx.fillRect(x, top, width, 20)
  ctx.fillStyle = color
  ctx.fillText(text, x + 5, top + 14)
}

/**
 * Nakładka masek na `<canvas>`; dla czytników ekranu jest ukryta, bo tę samą informację podaje
 * lista obiektów i opis bieżącej klatki.
 */
export function MaskOverlay({ media, boxes, tracks, mode, selected }: MaskOverlayProps) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const [size, setSize] = useState<Size>({ w: 0, h: 0 })

  useEffect(() => {
    const element = canvas.current
    if (!element) return
    const observer = new ResizeObserver(([entry]) => {
      setSize({ w: entry.contentRect.width, h: entry.contentRect.height })
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    const element = canvas.current
    const ctx = element?.getContext('2d')
    if (!element || !ctx || !media.width || !media.height) return
    const ratio = window.devicePixelRatio || 1
    element.width = Math.round(size.w * ratio)
    element.height = Math.round(size.h * ratio)
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0)
    ctx.clearRect(0, 0, size.w, size.h)
    if (mode === 'none') return
    const geometry = { width: media.width, height: media.height, rotation: media.rotation }
    for (const { trackId, rect } of boxes) {
      const track = tracks.get(trackId)
      if (!track) continue
      if (mode === 'fill') {
        if (!track.enabled) continue
        const shown = toElement(expandMask(rect, geometry), geometry, size)
        ctx.fillStyle = SYGNAL
        ctx.fillRect(shown.x, shown.y, shown.w, shown.h)
        continue
      }
      const shown = toElement(rect, geometry, size)
      const reporter = track.is_reporter && !track.enabled
      const color = track.enabled ? SYGNAL : reporter ? REPORTER : WYLACZONA
      ctx.lineWidth = selected === trackId ? 5 : 3
      ctx.setLineDash(track.enabled || reporter ? [] : [6, 4])
      ctx.strokeStyle = color
      ctx.strokeRect(shown.x, shown.y, shown.w, shown.h)
      ctx.setLineDash([])
      const text = reporter ? 'Reporter' : track.enabled ? trackName(track) : `${trackName(track)}, bez maski`
      label(ctx, text, shown.x, shown.y, color, TUSZ)
    }
  }, [boxes, media, mode, selected, size, tracks])

  return <canvas ref={canvas} className="overlay" aria-hidden="true" />
}
