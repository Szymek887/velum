import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// Backend w trybie deweloperskim: domyślnie stos z `docker compose up` za Caddy (https://localhost),
// albo np. `VELUM_BACKEND_URL=http://localhost:8000` dla uvicorna uruchomionego lokalnie.
const backend = process.env.VELUM_BACKEND_URL ?? 'https://localhost'
// Backend przyjmuje żądania zmieniające stan tylko z adresu publicznego (ochrona przed CSRF).
// Serwer deweloperski działa pod innym adresem, więc tylko tutaj, lokalnie, podmienia nagłówek Origin.
const publicOrigin = process.env.VELUM_PUBLIC_ORIGIN ?? 'https://localhost'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': {
        target: backend,
        changeOrigin: true,
        // Certyfikat z wewnętrznego CA Caddy.
        secure: false,
        configure: (proxy) => {
          proxy.on('proxyReq', (request) => {
            if (request.getHeader('origin')) request.setHeader('origin', publicOrigin)
          })
        },
      },
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
  },
})
