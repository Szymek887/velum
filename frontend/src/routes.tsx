import type { RouteObject } from 'react-router'
import { CREATORS } from './api/jobs'
import { RequireRole } from './auth/RequireRole'
import { Home, NotFound, Shell } from './layout/RouteParts'
import { ReportersPage } from './pages/admin/ReportersPage'
import { RetentionPage } from './pages/admin/RetentionPage'
import { UsersPage } from './pages/admin/UsersPage'
import { AuditPage } from './pages/audit/AuditPage'
import { LoginPage } from './pages/auth/LoginPage'
import { JobsPage } from './pages/jobs/JobsPage'
import { NewJobPage } from './pages/jobs/NewJobPage'
import { ReviewPage } from './pages/review/ReviewPage'

/** Trasy aplikacji; każda strona sprawdza rolę (menu to tylko podpowiedź, NF-15). */
export const routes: RouteObject[] = [
  { path: '/logowanie', element: <LoginPage /> },
  {
    element: <Shell />,
    children: [
      { index: true, element: <Home /> },
      { path: 'zadania', element: <RequireRole roles={CREATORS}><JobsPage /></RequireRole> },
      { path: 'zadania/:id/przeglad', element: <RequireRole roles={CREATORS}><ReviewPage /></RequireRole> },
      { path: 'zadania/nowe', element: <RequireRole roles={CREATORS}><NewJobPage /></RequireRole> },
      { path: 'admin/konta', element: <RequireRole roles={['admin']}><UsersPage /></RequireRole> },
      { path: 'admin/retencja', element: <RequireRole roles={['admin']}><RetentionPage /></RequireRole> },
      { path: 'admin/reporterzy', element: <RequireRole roles={['admin']}><ReportersPage /></RequireRole> },
      { path: 'audyt', element: <RequireRole roles={['admin', 'iod']}><AuditPage /></RequireRole> },
      { path: '*', element: <NotFound /> },
    ],
  },
]
