import type { ReactNode } from 'react'
import { Link, Navigate, useLocation } from 'react-router'
import type { Role } from '../api/types'
import { Button } from '../components/Button'
import { useAuth } from './context'
import { homeFor } from './roles'

interface RequireRoleProps {
  roles: readonly Role[]
  children: ReactNode
}

export function RequireRole({ roles, children }: RequireRoleProps) {
  const { me, status, refresh } = useAuth()
  const location = useLocation()
  if (status === 'loading') {
    return (
      <p className="page-status" role="status">
        Wczytywanie…
      </p>
    )
  }
  if (status === 'error') {
    return (
      <section className="page-message">
        <h1>Brak połączenia z serwerem</h1>
        <p>Nie udało się sprawdzić sesji. Sprawdź sieć i spróbuj ponownie.</p>
        <Button variant="primary" onClick={() => void refresh()}>
          Spróbuj ponownie
        </Button>
      </section>
    )
  }
  if (!me) {
    return <Navigate to="/logowanie" replace state={{ from: location.pathname + location.search }} />
  }
  if (!roles.includes(me.role)) {
    return (
      <section className="page-message">
        <h1>Brak dostępu</h1>
        <p>Ta strona jest przeznaczona dla innej roli.</p>
        <p>
          <Link to={homeFor(me.role)}>Przejdź do swojej strony startowej</Link>
        </p>
      </section>
    )
  }
  return children
}
