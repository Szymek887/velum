/**
 * Przeliczenia ramek masek. Ramki są w pikselach zdekodowanej klatki oryginału, a przeglądarka
 * pokazuje klatkę obróconą o `rotation` stopni przeciwnie do ruchu wskazówek zegara (macierz
 * wyświetlania z pliku) i przeskalowaną do elementu `<video>` z zachowaniem proporcji.
 */

export interface Rect {
  x: number
  y: number
  w: number
  h: number
}

export interface Size {
  w: number
  h: number
}

export interface FrameGeometry {
  width: number
  height: number
  rotation: number
}

const quarter = (rotation: number) => (((Math.round(rotation / 90) % 4) + 4) % 4) as 0 | 1 | 2 | 3

export function displaySize(media: FrameGeometry): Size {
  return quarter(media.rotation) % 2 ? { w: media.height, h: media.width } : { w: media.width, h: media.height }
}

/** Punkt klatki → punkt obrazu wyświetlanego (w pikselach oryginału). */
function point(x: number, y: number, media: FrameGeometry): [number, number] {
  const { width: w, height: h } = media
  switch (quarter(media.rotation)) {
    case 1:
      return [y, w - x]
    case 2:
      return [w - x, h - y]
    case 3:
      return [h - y, x]
    default:
      return [x, y]
  }
}

/** Punkt obrazu wyświetlanego → punkt klatki (odwrotność `point`). */
function unpoint(x: number, y: number, media: FrameGeometry): [number, number] {
  const { width: w, height: h } = media
  switch (quarter(media.rotation)) {
    case 1:
      return [w - y, x]
    case 2:
      return [w - x, h - y]
    case 3:
      return [y, h - x]
    default:
      return [x, y]
  }
}

function span(a: [number, number], b: [number, number]): Rect {
  const x = Math.min(a[0], b[0])
  const y = Math.min(a[1], b[1])
  return { x, y, w: Math.abs(a[0] - b[0]), h: Math.abs(a[1] - b[1]) }
}

export function toDisplay(box: Rect, media: FrameGeometry): Rect {
  return span(point(box.x, box.y, media), point(box.x + box.w, box.y + box.h, media))
}

export function fromDisplay(rect: Rect, media: FrameGeometry): Rect {
  return span(unpoint(rect.x, rect.y, media), unpoint(rect.x + rect.w, rect.y + rect.h, media))
}

/** Obszar obrazu w elemencie przy `object-fit: contain` (pasy po bokach albo u góry). */
export function contentRect(element: Size, picture: Size): Rect {
  const scale = Math.min(element.w / picture.w, element.h / picture.h)
  const w = picture.w * scale
  const h = picture.h * scale
  return { x: (element.w - w) / 2, y: (element.h - h) / 2, w, h }
}

/** Ramka klatki → prostokąt w pikselach elementu. */
export function toElement(box: Rect, media: FrameGeometry, element: Size): Rect {
  const picture = displaySize(media)
  const area = contentRect(element, picture)
  const scale = area.w / picture.w
  const shown = toDisplay(box, media)
  return { x: area.x + shown.x * scale, y: area.y + shown.y * scale, w: shown.w * scale, h: shown.h * scale }
}

/** Prostokąt w pikselach elementu → ramka klatki (zaokrąglona do pikseli, przycięta do klatki). */
export function fromElement(rect: Rect, media: FrameGeometry, element: Size): Rect {
  const picture = displaySize(media)
  const area = contentRect(element, picture)
  const scale = area.w / picture.w
  const display = { x: (rect.x - area.x) / scale, y: (rect.y - area.y) / scale, w: rect.w / scale, h: rect.h / scale }
  const box = fromDisplay(display, media)
  const x = Math.max(0, Math.round(box.x))
  const y = Math.max(0, Math.round(box.y))
  return {
    x,
    y,
    w: Math.min(media.width - x, Math.round(box.w)),
    h: Math.min(media.height - y, Math.round(box.h)),
  }
}

/** Maska w wyniku jest powiększona o 15% wokół środka i przycięta do kadru (WF-17, `masks.expand`). */
export function expandMask(box: Rect, media: FrameGeometry): Rect {
  const dx = (box.w * 0.15) / 2
  const dy = (box.h * 0.15) / 2
  const x0 = Math.max(0, box.x - dx)
  const y0 = Math.max(0, box.y - dy)
  const x1 = Math.min(media.width, box.x + box.w + dx)
  const y1 = Math.min(media.height, box.y + box.h + dy)
  return { x: x0, y: y0, w: Math.max(0, x1 - x0), h: Math.max(0, y1 - y0) }
}
