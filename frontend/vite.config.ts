import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // W trybie deweloperskim API z lokalnego stosu (Caddy z certyfikatem wewnętrznym).
    proxy: {
      '/api': { target: 'https://localhost', changeOrigin: false, secure: false },
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
  },
})
