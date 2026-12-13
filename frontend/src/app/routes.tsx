import type { ReactNode } from 'react'
import { Suspense, lazy } from 'react'
import type { RouteObject } from 'react-router'
import { Outlet } from 'react-router'
import type { Role } from '../api/types'
import { AuthProvider } from '../features/auth/AuthProvider'
import { HomeRedirect, RequireAuth, RequireRole } from '../features/auth/guards'
import LoginPage from '../features/auth/LoginPage'
import { T } from '../teksty'
import { Spinner } from '../ui/Spinner'

const JobsPage = lazy(() => import('../features/jobs/list/JobsPage'))
const NewJobPage = lazy(() => import('../features/jobs/new/NewJobPage'))
const ReviewPage = lazy(() => import('../features/review/ReviewPage'))
const ReportersPage = lazy(() => import('../features/reporters/ReportersPage'))
const UsersPage = lazy(() => import('../features/admin/UsersPage'))
const RetentionPage = lazy(() => import('../features/admin/RetentionPage'))
const AuditPage = lazy(() => import('../features/admin/AuditPage'))
const UiGallery = lazy(() => import('../features/dev/UiGallery'))

function Root() {
  return (
    <AuthProvider>
      <Suspense fallback={<Spinner label={T.loading} />}>
        <Outlet />
      </Suspense>
    </AuthProvider>
  )
}

function NotFound() {
  return <h1>{T.notFound}</h1>
}

const guarded = (roles: Role[], page: ReactNode) => <RequireRole roles={roles}>{page}</RequireRole>
const WORKERS: Role[] = ['operator', 'redaktor']

const devRoutes: RouteObject[] = import.meta.env.DEV ? [{ path: '_ui', element: <UiGallery /> }] : []

export const routes: RouteObject[] = [
  {
    element: <Root />,
    children: [
      { path: 'logowanie', element: <LoginPage /> },
      ...devRoutes,
      {
        element: <RequireAuth />,
        children: [
          { index: true, element: <HomeRedirect /> },
          { path: 'zadania', element: guarded(WORKERS, <JobsPage />) },
          { path: 'zadania/nowe', element: guarded(WORKERS, <NewJobPage />) },
          { path: 'zadania/:jobId/przeglad', element: guarded(WORKERS, <ReviewPage />) },
          { path: 'reporterzy', element: guarded(['admin', 'redaktor', 'operator'], <ReportersPage />) },
          { path: 'admin/uzytkownicy', element: guarded(['admin'], <UsersPage />) },
          { path: 'admin/retencja', element: guarded(['admin'], <RetentionPage />) },
          { path: 'admin/audyt', element: guarded(['admin', 'iod'], <AuditPage />) },
          { path: '*', element: <NotFound /> },
        ],
      },
    ],
  },
]
