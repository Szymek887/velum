import type { ReactNode } from 'react'
import { Navigate, Outlet, useLocation, useNavigate } from 'react-router'
import type { Role } from '../../api/types'
import { useTheme } from '../../app/theme'
import { T } from '../../teksty'
import { AppShell } from '../../ui/AppShell'
import { Alert } from '../../ui/parts'
import { Spinner } from '../../ui/Spinner'
import { useAuth } from './AuthProvider'

/** Strona startowa zależna od roli: operator i redaktor pracują z zadaniami. */
export function homeFor(role: Role): string {
  if (role === 'admin') return '/admin/uzytkownicy'
  if (role === 'iod') return '/admin/audyt'
  return '/zadania'
}

function FullPageSpinner() {
  return (
    <main id="tresc" style={{ display: 'grid', placeItems: 'center', minHeight: '100vh' }}>
      <Spinner size={28} label={T.loading} />
    </main>
  )
}

/** Trasy dla zalogowanych: bez sesji przekierowuje do logowania, z sesją pokazuje szkielet. */
export function RequireAuth() {
  const { user, loading, expired, logout } = useAuth()
  const [theme, toggleTheme] = useTheme()
  const location = useLocation()
  const navigate = useNavigate()

  if (loading) return <FullPageSpinner />
  if (!user) {
    return <Navigate to="/logowanie" replace state={{ from: location.pathname, expired }} />
  }
  return (
    <AppShell
      user={user}
      theme={theme}
      onToggleTheme={toggleTheme}
      onLogout={() => {
        void logout().finally(() => navigate('/logowanie', { replace: true }))
      }}
    >
      <Outlet />
    </AppShell>
  )
}

export function RequireRole({ roles, children }: { roles: Role[]; children: ReactNode }) {
  const { user } = useAuth()
  if (!user || !roles.includes(user.role)) {
    return (
      <>
        <h1>Brak dostępu</h1>
        <Alert tone="warning" title={T.forbidden} />
      </>
    )
  }
  return <>{children}</>
}

export function HomeRedirect() {
  const { user } = useAuth()
  return <Navigate to={user ? homeFor(user.role) : '/logowanie'} replace />
}
