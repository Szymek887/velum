import { describe, expect, it } from 'vitest'
import { frameAt, timeOfFrame } from './frameClock'

describe('frame clock', () => {
  const times = [0, 40, 120, 160, 280]

  it('finds the frame shown at a time, also with variable frame rate', () => {
    expect(frameAt(0, { times })).toBe(0)
    expect(frameAt(39, { times })).toBe(0)
    expect(frameAt(40, { times })).toBe(1)
    expect(frameAt(119, { times })).toBe(1)
    expect(frameAt(200, { times })).toBe(3)
    expect(frameAt(5000, { times })).toBe(4)
  })

  it('tolerates a player stopping just before the frame time', () => {
    expect(frameAt(119.6, { times })).toBe(2)
  })

  it('falls back to a constant frame rate without times', () => {
    expect(frameAt(1000, { fps: [25, 1] })).toBe(25)
    expect(frameAt(1001, { fps: [30000, 1001] })).toBe(30)
    expect(timeOfFrame(25, { fps: [25, 1] })).toBe(1000)
  })

  it('gives the start time of a frame', () => {
    expect(timeOfFrame(2, { times })).toBe(120)
    expect(timeOfFrame(99, { times })).toBe(280)
  })
})
