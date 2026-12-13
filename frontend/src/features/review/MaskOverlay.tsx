import { useEffect, useRef, useState } from 'react'
import type { MaskStyle } from '../../api/types'
import type { ReviewModel, TrackView } from './analysisModel'
import {
  type Corners,
  type Fit,
  displaySize,
  expandBox,
  fitContain,
  frameAt,
  pixelBlock,
  rotateCorners,
  toScreen,
} from './maskGeometry'
import styles from './Player.module.css'

export type ViewMode = 'oryginal' | 'podglad'

/** Kolor wypełnienia z silnika (Y = 16 w zakresie ograniczonym). */
const FILL = '#101010'

interface Props {
  video: HTMLVideoElement | null
  model: ReviewModel
  time: number
  mode: ViewMode
  maskStyle: MaskStyle
  selectedId: number | null
}

/**
 * Nakładka ``<canvas>`` nad odtwarzaczem. W trybie oryginału obrysowuje wykryte obiekty kolorem
 * kategorii (wyłączone linią przerywaną), w trybie podglądu nakłada maski tak jak render.
 */
export function MaskOverlay({ video, model, time, mode, maskStyle, selectedId }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const scratchRef = useRef<HTMLCanvasElement | null>(null)
  const [size, setSize] = useState<[number, number]>([0, 0])

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(([entry]) => {
      setSize([entry.contentRect.width, entry.contentRect.height])
    })
    observer.observe(canvas)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    const canvas = canvasRef.current
    const ctx = canvas?.getContext('2d')
    if (!canvas || !ctx) return
    const [cssW, cssH] = size
    const dpr = window.devicePixelRatio || 1
    canvas.width = Math.round(cssW * dpr)
    canvas.height = Math.round(cssH * dpr)
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, cssW, cssH)
    if (!cssW || !cssH || !model.width || !model.height) return

    const [dw, dh] = displaySize(model.width, model.height, model.rotation)
    const fit = fitContain(dw, dh, cssW, cssH)
    const frame = frameAt(time, model.fps)
    const style = getComputedStyle(canvas)
    scratchRef.current ??= document.createElement('canvas')

    for (const tv of model.tracks) {
      const box = tv.byFrame.get(frame)
      if (!box) continue
      if (mode === 'podglad' && !tv.track.enabled) continue
      const expanded = expandBox(box, model.width, model.height)
      if (!expanded) continue
      const shown = rotateCorners(expanded, model.width, model.height, model.rotation)
      if (mode === 'podglad') {
        if (maskStyle === 'pikselizacja' && video) {
          pixelate(ctx, scratchRef.current, video, shown, [dw, dh], fit, pixelBlock(box[4]))
        } else {
          const r = toScreen(shown, fit)
          ctx.fillStyle = FILL
          ctx.fillRect(r.x, r.y, r.w, r.h)
        }
      } else {
        outline(ctx, tv, toScreen(shown, fit), style, tv.track.id === selectedId)
      }
    }
  }, [video, model, time, mode, maskStyle, selectedId, size])

  return <canvas ref={canvasRef} className={styles.overlay} aria-hidden="true" />
}

function outline(
  ctx: CanvasRenderingContext2D,
  tv: TrackView,
  r: { x: number; y: number; w: number; h: number },
  style: CSSStyleDeclaration,
  selected: boolean,
) {
  const color = style.getPropertyValue(`--c-cat-${tv.track.category}`).trim() || '#ffffff'
  ctx.save()
  ctx.strokeStyle = color
  ctx.lineWidth = selected ? 4 : 2
  ctx.setLineDash(tv.track.enabled ? [] : [6, 4])
  ctx.strokeRect(r.x, r.y, r.w, r.h)
  const text = tv.track.enabled ? tv.label : `${tv.label} (wyłączona)`
  ctx.font = '600 12px system-ui, sans-serif'
  const tw = ctx.measureText(text).width + 8
  const ty = r.y >= 18 ? r.y - 18 : r.y + r.h
  ctx.setLineDash([])
  ctx.fillStyle = color
  ctx.fillRect(r.x, ty, tw, 18)
  ctx.fillStyle = '#ffffff'
  ctx.fillText(text, r.x + 4, ty + 13)
  ctx.restore()
}

/** Pikselizacja jak w silniku: średnia z bloków o boku ``block`` pikseli klatki. */
function pixelate(
  ctx: CanvasRenderingContext2D,
  scratch: HTMLCanvasElement,
  video: HTMLVideoElement,
  c: Corners,
  [dw, dh]: [number, number],
  fit: Fit,
  block: number,
) {
  const small = scratch.getContext('2d')
  if (!small || !video.videoWidth) return
  const cols = Math.max(1, Math.ceil((c[2] - c[0]) / block))
  const rows = Math.max(1, Math.ceil((c[3] - c[1]) / block))
  scratch.width = cols
  scratch.height = rows
  const sx = video.videoWidth / dw
  const sy = video.videoHeight / dh
  small.imageSmoothingEnabled = true
  small.drawImage(video, c[0] * sx, c[1] * sy, (c[2] - c[0]) * sx, (c[3] - c[1]) * sy, 0, 0, cols, rows)
  const r = toScreen(c, fit)
  ctx.imageSmoothingEnabled = false
  ctx.drawImage(scratch, 0, 0, cols, rows, r.x, r.y, r.w, r.h)
}
