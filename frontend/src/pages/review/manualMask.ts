import { displaySize, fromDisplay, type FrameGeometry, type Rect } from './geometry'

/**
 * Szkic ręcznej maski w układzie obrazu wyświetlanego (po obrocie, w pikselach oryginału):
 * strzałki przesuwają ramkę tak, jak widzi ją redaktor, niezależnie od obrotu zapisu.
 */

/** Najmniejszy bok ramki przyjmowany przez API (`MIN_BOX_SIDE`). */
export const MIN_SIDE = 4

export function initialDraft(media: FrameGeometry): Rect {
  const picture = displaySize(media)
  const side = Math.round(Math.min(picture.w, picture.h) * 0.2)
  return { x: Math.round((picture.w - side) / 2), y: Math.round((picture.h - side) / 2), w: side, h: side }
}

/** Krok klawiatury: 1% krótszego boku obrazu. */
export function keyStep(media: FrameGeometry): number {
  const picture = displaySize(media)
  return Math.max(1, Math.round(Math.min(picture.w, picture.h) * 0.01))
}

export function moveDraft(draft: Rect, dx: number, dy: number, media: FrameGeometry): Rect {
  const picture = displaySize(media)
  return {
    ...draft,
    x: Math.max(0, Math.min(picture.w - draft.w, draft.x + dx)),
    y: Math.max(0, Math.min(picture.h - draft.h, draft.y + dy)),
  }
}

export function resizeDraft(draft: Rect, dw: number, dh: number, media: FrameGeometry): Rect {
  const picture = displaySize(media)
  return {
    ...draft,
    w: Math.max(MIN_SIDE, Math.min(picture.w - draft.x, draft.w + dw)),
    h: Math.max(MIN_SIDE, Math.min(picture.h - draft.y, draft.h + dh)),
  }
}

/** Ramka rozciągnięta myszą między dwoma punktami obrazu, przycięta do kadru. */
export function spanDraft(a: [number, number], b: [number, number], media: FrameGeometry): Rect {
  const picture = displaySize(media)
  const clamp = ([x, y]: [number, number]): [number, number] => [
    Math.max(0, Math.min(picture.w, x)),
    Math.max(0, Math.min(picture.h, y)),
  ]
  const [x0, y0] = clamp(a)
  const [x1, y1] = clamp(b)
  return { x: Math.min(x0, x1), y: Math.min(y0, y1), w: Math.abs(x1 - x0), h: Math.abs(y1 - y0) }
}

export function largeEnough(draft: Rect): boolean {
  return draft.w >= MIN_SIDE && draft.h >= MIN_SIDE
}

/** Szkic → ramka w układzie zapisu klatki, w całych pikselach i w kadrze. */
export function draftToBox(draft: Rect, media: FrameGeometry): Rect {
  const box = fromDisplay(draft, media)
  const x = Math.max(0, Math.round(box.x))
  const y = Math.max(0, Math.round(box.y))
  return {
    x,
    y,
    w: Math.min(media.width - x, Math.round(box.w)),
    h: Math.min(media.height - y, Math.round(box.h)),
  }
}

/** Opis położenia ramki dla czytnika ekranu, w procentach obrazu. */
export function describeDraft(draft: Rect, media: FrameGeometry): string {
  const picture = displaySize(media)
  const pct = (value: number, total: number) => Math.round((value / total) * 100)
  return `Ramka: ${pct(draft.x, picture.w)}% od lewej, ${pct(draft.y, picture.h)}% od góry, ${pct(draft.w, picture.w)}% szerokości i ${pct(draft.h, picture.h)}% wysokości obrazu.`
}
