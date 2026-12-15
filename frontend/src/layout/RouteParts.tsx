import { Navigate, Outlet } from 'react-router'
import type { Role } from '../api/types'
import { useAuth } from '../auth/context'
import { RequireRole } from '../auth/RequireRole'
import { homeFor } from '../auth/roles'
import { AppShell } from './AppShell'

const EVERYONE: Role[] = ['operator', 'redaktor', 'admin', 'iod']

/** Strona główna: przekierowanie na stronę startową roli. */
export function Home() {
  const { me } = useAuth()
  return me ? <Navigate to={homeFor(me.role)} replace /> : null
}

/** Układ aplikacji dla zalogowanych. */
export function Shell() {
  return (
    <RequireRole roles={EVERYONE}>
      <AppShell>
        <Outlet />
      </AppShell>
    </RequireRole>
  )
}

export function NotFound() {
  return (
    <section className="page-message">
      <h1>Nie ma takiej strony</h1>
      <p>Adres mógł się zmienić. Wybierz miejsce z menu na górze.</p>
    </section>
  )
}
