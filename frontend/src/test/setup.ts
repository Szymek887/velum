import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

// jsdom nie odtwarza mediów ani nie rysuje: zamiast komunikatów „not implemented” proste atrapy.
// Test, który sprawdza brak obsługi kodeka, nadpisuje ``canPlayType`` u siebie.
Object.defineProperties(HTMLMediaElement.prototype, {
  play: {
    configurable: true,
    writable: true,
    value(this: HTMLMediaElement) {
      Object.defineProperty(this, 'paused', { configurable: true, value: false })
      this.dispatchEvent(new Event('play'))
      return Promise.resolve()
    },
  },
  pause: {
    configurable: true,
    writable: true,
    value(this: HTMLMediaElement) {
      Object.defineProperty(this, 'paused', { configurable: true, value: true })
      this.dispatchEvent(new Event('pause'))
    },
  },
  load: { configurable: true, writable: true, value() {} },
  canPlayType: { configurable: true, writable: true, value: () => 'probably' },
})
HTMLCanvasElement.prototype.getContext = (() => null) as typeof HTMLCanvasElement.prototype.getContext

afterEach(() => {
  cleanup()
})
