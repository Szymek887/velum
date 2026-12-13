import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// Backend w trybie deweloperskim: `uv run uvicorn app.main:create_app --factory` na porcie 8000.
const backend = process.env.VELUM_BACKEND_URL ?? 'http://localhost:8000'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': { target: backend, changeOrigin: false },
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
  },
})
