import { describe, expect, it } from 'vitest'
import { contentRect, displaySize, fromElement, toDisplay, toElement } from './geometry'

const frame = { width: 160, height: 120 }

describe('geometry', () => {
  it('swaps display size for quarter turns', () => {
    expect(displaySize({ ...frame, rotation: 0 })).toEqual({ w: 160, h: 120 })
    expect(displaySize({ ...frame, rotation: 90 })).toEqual({ w: 120, h: 160 })
    expect(displaySize({ ...frame, rotation: 270 })).toEqual({ w: 120, h: 160 })
  })

  // Obraz wyświetlany to klatka obrócona o `rotation` przeciwnie do ruchu wskazówek zegara
  // (sprawdzone ffmpegiem: przy 90° lewy górny róg klatki trafia w lewy dolny róg obrazu).
  it.each([
    [0, { x: 0, y: 0, w: 40, h: 30 }],
    [90, { x: 0, y: 120, w: 30, h: 40 }],
    [180, { x: 120, y: 90, w: 40, h: 30 }],
    [270, { x: 90, y: 0, w: 30, h: 40 }],
  ])('maps the top-left block for rotation %i', (rotation, expected) => {
    expect(toDisplay({ x: 0, y: 0, w: 40, h: 30 }, { ...frame, rotation })).toEqual(expected)
  })

  it('letterboxes the picture inside the element', () => {
    expect(contentRect({ w: 800, h: 450 }, { w: 1920, h: 1080 })).toEqual({ x: 0, y: 0, w: 800, h: 450 })
    expect(contentRect({ w: 800, h: 600 }, { w: 1920, h: 1080 })).toEqual({ x: 0, y: 75, w: 800, h: 450 })
    expect(contentRect({ w: 800, h: 450 }, { w: 1080, h: 1920 })).toMatchObject({ y: 0, h: 450 })
  })

  it('scales boxes to the element and back', () => {
    const media = { width: 1920, height: 1080, rotation: 0 }
    const element = { w: 960, h: 540 }
    const box = { x: 400, y: 200, w: 200, h: 100 }

    const shown = toElement(box, media, element)

    expect(shown).toEqual({ x: 200, y: 100, w: 100, h: 50 })
    expect(fromElement(shown, media, element)).toEqual(box)
  })

  it.each([90, 180, 270])('inverts rotation %i', (rotation) => {
    const media = { width: 1920, height: 1080, rotation }
    const element = { w: 900, h: 900 }
    const box = { x: 400, y: 200, w: 200, h: 100 }

    expect(fromElement(toElement(box, media, element), media, element)).toEqual(box)
  })
})
