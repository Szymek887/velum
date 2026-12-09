import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createBrowserRouter, Navigate, Outlet, RouterProvider, type RouteObject } from 'react-router'
import { CREATORS } from './api/jobs'
import type { Role } from './api/types'
import { AuthProvider } from './auth/AuthProvider'
import { useAuth } from './auth/context'
import { RequireRole } from './auth/RequireRole'
import { homeFor } from './auth/roles'
import { ToastProvider } from './components/Toast'
import { AppShell } from './layout/AppShell'
import { LoginPage } from './pages/auth/LoginPage'
import { JobsPage } from './pages/jobs/JobsPage'
import { NewJobPage } from './pages/jobs/NewJobPage'
import { ReviewPage } from './pages/review/ReviewPage'

const EVERYONE: Role[] = ['operator', 'redaktor', 'admin', 'iod']

function Home() {
  const { me } = useAuth()
  return me ? <Navigate to={homeFor(me.role)} replace /> : null
}

function Shell() {
  return (
    <RequireRole roles={EVERYONE}>
      <AppShell>
        <Outlet />
      </AppShell>
    </RequireRole>
  )
}

function NotFound() {
  return (
    <section className="page-message">
      <h1>Nie ma takiej strony</h1>
      <p>Adres mógł się zmienić. Wybierz miejsce z menu na górze.</p>
    </section>
  )
}

const routes: RouteObject[] = [
  { path: '/logowanie', element: <LoginPage /> },
  {
    element: <Shell />,
    children: [
      { index: true, element: <Home /> },
      {
        path: 'zadania',
        element: (
          <RequireRole roles={CREATORS}>
            <JobsPage />
          </RequireRole>
        ),
      },
      {
        path: 'zadania/:id/przeglad',
        element: (
          <RequireRole roles={CREATORS}>
            <ReviewPage />
          </RequireRole>
        ),
      },
      {
        path: 'zadania/nowe',
        element: (
          <RequireRole roles={CREATORS}>
            <NewJobPage />
          </RequireRole>
        ),
      },
      { path: '*', element: <NotFound /> },
    ],
  },
]

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: 1, refetchOnWindowFocus: false },
  },
})

const router = createBrowserRouter(routes)

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <AuthProvider>
          <RouterProvider router={router} />
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>
  )
}
