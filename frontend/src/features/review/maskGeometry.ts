/**
 * Geometria masek w podglądzie: te same reguły co silnik (``velum_engine/masks.py``), żeby
 * podgląd pokazywał dokładnie obszar, który zasłoni render.
 */

import type { FrameBox, Rect } from '../../api/types'

export const MARGIN = 0.15

/** Prostokąt jako ``[x0, y0, x1, y1]`` (x1, y1 poza obszarem). */
export type Corners = [number, number, number, number]

const downEven = (value: number) => {
  const v = Math.floor(value)
  return v - (((v % 2) + 2) % 2)
}

const upEven = (value: number) => {
  const v = Math.ceil(value)
  return v + (((v % 2) + 2) % 2)
}

/** Ramka powiększona o 15% wokół środka i przycięta do kadru; ``null`` poza kadrem. */
export function expandBox(box: FrameBox, width: number, height: number): Corners | null {
  const [, x, y, w, h] = box
  const dx = (w * MARGIN) / 2
  const dy = (h * MARGIN) / 2
  const x0 = Math.max(0, downEven(x - dx))
  const y0 = Math.max(0, downEven(y - dy))
  const x1 = Math.min(width - (width % 2), upEven(x + w + dx))
  const y1 = Math.min(height - (height % 2), upEven(y + h + dy))
  if (x0 >= x1 || y0 >= y1) return null
  return [x0, y0, x1, y1]
}

/**
 * Obrót obrazu do wyświetlenia. ``rotation`` z ``probe`` to kąt macierzy wyświetlania
 * (przeciwnie do ruchu wskazówek zegara, 0–359); przeglądarka obraca obraz o tyle samo.
 */
export function clockwise(rotation: number): number {
  return (((360 - rotation) % 360) + 360) % 360
}

export function displaySize(width: number, height: number, rotation: number): [number, number] {
  const cw = clockwise(rotation)
  return cw === 90 || cw === 270 ? [height, width] : [width, height]
}

/** Prostokąt z pikseli zdekodowanej klatki do pikseli obrazu wyświetlanego. */
export function rotateCorners(c: Corners, width: number, height: number, rotation: number): Corners {
  const [x0, y0, x1, y1] = c
  switch (clockwise(rotation)) {
    case 90:
      return [height - y1, x0, height - y0, x1]
    case 180:
      return [width - x1, height - y1, width - x0, height - y0]
    case 270:
      return [y0, width - x1, y1, width - x0]
    default:
      return c
  }
}

/** Obraz w elemencie ``<video>`` z ``object-fit: contain``: skala i przesunięcie pasów. */
export interface Fit {
  scale: number
  offsetX: number
  offsetY: number
}

export function fitContain(mediaW: number, mediaH: number, boxW: number, boxH: number): Fit {
  const scale = Math.min(boxW / mediaW, boxH / mediaH)
  return { scale, offsetX: (boxW - mediaW * scale) / 2, offsetY: (boxH - mediaH * scale) / 2 }
}

export function toScreen(c: Corners, fit: Fit): Rect {
  return {
    x: fit.offsetX + c[0] * fit.scale,
    y: fit.offsetY + c[1] * fit.scale,
    w: (c[2] - c[0]) * fit.scale,
    h: (c[3] - c[1]) * fit.scale,
  }
}

/** Odwrotność ``toScreen`` + ``rotateCorners``: punkt ekranu do pikseli zdekodowanej klatki. */
export function screenToFrame(
  px: number,
  py: number,
  fit: Fit,
  width: number,
  height: number,
  rotation: number,
): [number, number] {
  const dx = (px - fit.offsetX) / fit.scale
  const dy = (py - fit.offsetY) / fit.scale
  let x: number
  let y: number
  switch (clockwise(rotation)) {
    case 90:
      ;[x, y] = [dy, height - dx]
      break
    case 180:
      ;[x, y] = [width - dx, height - dy]
      break
    case 270:
      ;[x, y] = [width - dy, dx]
      break
    default:
      ;[x, y] = [dx, dy]
  }
  return [Math.round(Math.min(width, Math.max(0, x))), Math.round(Math.min(height, Math.max(0, y)))]
}

/** Numer klatki (od 0) dla czasu w sekundach przy stałej liczbie klatek na sekundę. */
export function frameAt(seconds: number, fps: number): number {
  return Math.max(0, Math.floor(seconds * fps + 1e-3))
}

/** Bok bloku pikselizacji: ``ceil(h / 5)`` wysokości obiektu przed powiększeniem (M3). */
export function pixelBlock(objectHeight: number): number {
  return Math.max(1, Math.ceil(objectHeight / 5))
}
