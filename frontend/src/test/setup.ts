import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterAll, afterEach, beforeAll } from 'vitest'
import { server } from './server'

// jsdom nie ma ResizeObserver, którego używają prymitywy Radix (np. Checkbox).
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= ResizeObserverStub as unknown as typeof ResizeObserver

// jsdom nie ma przechwytywania wskaźnika (Radix Toast przy kliknięciu w komunikat).
Element.prototype.hasPointerCapture ??= () => false
Element.prototype.setPointerCapture ??= () => undefined
Element.prototype.releasePointerCapture ??= () => undefined

// jsdom nie odtwarza mediów: stan odtwarzania i pozycja jak w przeglądarce, bez dekodowania.
type MediaState = HTMLMediaElement & { _paused?: boolean; _time?: number }
Object.defineProperty(HTMLMediaElement.prototype, 'paused', {
  configurable: true,
  get(this: MediaState) {
    return this._paused ?? true
  },
})
Object.defineProperty(HTMLMediaElement.prototype, 'currentTime', {
  configurable: true,
  get(this: MediaState) {
    return this._time ?? 0
  },
  set(this: MediaState, value: number) {
    this._time = value
    this.dispatchEvent(new Event('timeupdate'))
  },
})
HTMLMediaElement.prototype.play = function (this: MediaState) {
  this._paused = false
  this.dispatchEvent(new Event('play'))
  return Promise.resolve()
}
HTMLMediaElement.prototype.pause = function (this: MediaState) {
  this._paused = true
  this.dispatchEvent(new Event('pause'))
}
HTMLMediaElement.prototype.load = () => undefined
HTMLCanvasElement.prototype.getContext = (() => null) as typeof HTMLCanvasElement.prototype.getContext

beforeAll(() => server.listen({ onUnhandledFrame: 'error' }))

afterEach(() => {
  cleanup()
  server.resetHandlers()
})

afterAll(() => server.close())
