import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactElement } from 'react'
import { createMemoryRouter, RouterProvider, type RouteObject } from 'react-router'
import { AuthProvider } from '../auth/AuthProvider'
import { ToastProvider } from '../components/Toast'
import type { Me } from '../api/types'
import { meHandler, server } from './server'

interface Options {
  /** Zalogowany użytkownik (`null` – brak sesji); domyślnie bez zmiany odpowiedzi `/api/auth/me`. */
  me?: Me | null
  route?: string
  /** Dodatkowe trasy obok testowanej (np. cel przekierowania). */
  routes?: RouteObject[]
  path?: string
  /** Pełne trasy zamiast pojedynczego elementu (np. trasy aplikacji z kontrolą ról). */
  appRoutes?: RouteObject[]
}

export function newQueryClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity }, mutations: { retry: false } },
  })
}

/** Renderuje element z routerem, klientem zapytań, sesją i komunikatami jak w aplikacji. */
export function renderWithProviders(ui: ReactElement, options: Options = {}) {
  if (options.me !== undefined) server.use(meHandler(options.me))
  const client = newQueryClient()
  const router = createMemoryRouter(
    options.appRoutes ?? [{ path: options.path ?? '*', element: ui }, ...(options.routes ?? [])],
    { initialEntries: [options.route ?? '/'] },
  )
  const user = userEvent.setup()
  const view = render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <AuthProvider>
          <RouterProvider router={router} />
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>,
  )
  return { ...view, user, router, client }
}
