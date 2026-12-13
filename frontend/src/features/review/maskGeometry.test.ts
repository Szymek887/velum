import { describe, expect, it } from 'vitest'
import {
  displaySize,
  expandBox,
  fitContain,
  frameAt,
  pixelBlock,
  rotateCorners,
  screenToFrame,
  toScreen,
} from './maskGeometry'

describe('maskGeometry', () => {
  it('expands by 15% to even pixels like the engine', () => {
    // Silnik: dx = 200*0.15/2 = 15 → x0 = 85 → 84, x1 = 315 → 316.
    expect(expandBox([0, 100, 100, 200, 200], 1280, 720)).toEqual([84, 84, 316, 316])
  })

  it('clips to the frame and drops boxes outside it', () => {
    expect(expandBox([0, 0, 0, 40, 40], 1280, 720)).toEqual([0, 0, 44, 44])
    expect(expandBox([0, 1270, 700, 40, 40], 1280, 720)).toEqual([1266, 696, 1280, 720])
    expect(expandBox([0, 1400, 100, 40, 40], 1280, 720)).toBeNull()
  })

  it('rotates rectangles for display', () => {
    const c: [number, number, number, number] = [10, 20, 110, 70]
    expect(displaySize(1920, 1080, 270)).toEqual([1080, 1920])
    expect(rotateCorners(c, 1920, 1080, 0)).toEqual(c)
    // 270° przeciwnie = 90° zgodnie z ruchem wskazówek (typowe nagranie pionowe z telefonu).
    expect(rotateCorners(c, 1920, 1080, 270)).toEqual([1010, 10, 1060, 110])
    expect(rotateCorners(c, 1920, 1080, 180)).toEqual([1810, 1010, 1910, 1060])
    expect(rotateCorners(c, 1920, 1080, 90)).toEqual([20, 1810, 70, 1910])
  })

  it('maps screen points back to decoded frame pixels', () => {
    const fit = fitContain(1080, 1920, 540, 960)
    const corners = rotateCorners([10, 20, 110, 70], 1920, 1080, 270)
    const rect = toScreen(corners, fit)
    // Lewy górny róg na ekranie to w klatce punkt (x0, y1) po obrocie o 90° zgodnie z zegarem.
    expect(screenToFrame(rect.x, rect.y, fit, 1920, 1080, 270)).toEqual([10, 70])
    expect(screenToFrame(rect.x + rect.w, rect.y + rect.h, fit, 1920, 1080, 270)).toEqual([110, 20])
  })

  it('scales into a letterboxed element', () => {
    const fit = fitContain(1280, 720, 640, 480)
    expect(fit).toEqual({ scale: 0.5, offsetX: 0, offsetY: 60 })
    expect(toScreen([100, 100, 300, 200], fit)).toEqual({ x: 50, y: 110, w: 100, h: 50 })
  })

  it('computes frame numbers and pixel blocks', () => {
    expect(frameAt(0, 25)).toBe(0)
    expect(frameAt(0.04, 25)).toBe(1)
    expect(frameAt(1.0, 29.97)).toBe(29)
    expect(pixelBlock(200)).toBe(40)
    expect(pixelBlock(3)).toBe(1)
  })
})
