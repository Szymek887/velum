import type { ReactNode } from 'react'
import { Link, NavLink, useNavigate } from 'react-router'
import { useAuth } from '../auth/context'
import { NAVIGATION, ROLE_LABEL } from '../auth/roles'
import { Button } from '../components/Button'

/** Górny pasek (szkic z rozdz. 8.2): znak i nazwa, nawigacja roli, użytkownik i „Wyloguj”. */
export function AppShell({ children }: { children: ReactNode }) {
  const { me, logout } = useAuth()
  const navigate = useNavigate()
  const items = me ? NAVIGATION[me.role] : []

  const onLogout = async () => {
    await logout()
    navigate('/logowanie', { replace: true })
  }

  return (
    <div className="shell">
      <a className="skip-link" href="#tresc">
        Przejdź do treści
      </a>
      <header className="topbar">
        <Link to="/" className="brand" aria-label="Velum, strona startowa">
          <span className="brand-mark" aria-hidden="true" />
          <span className="brand-name">Velum</span>
        </Link>
        {me && (
          <nav aria-label="Główna" className="topnav">
            <ul>
              {items.map((item) => (
                <li key={item.to}>
                  <NavLink to={item.to} end>
                    {item.label}
                  </NavLink>
                </li>
              ))}
            </ul>
          </nav>
        )}
        {me && (
          <div className="whoami">
            <span className="whoami-login">{me.login}</span>
            <span className="whoami-role">{ROLE_LABEL[me.role]}</span>
            <Button variant="quiet" className="topbar-logout" onClick={() => void onLogout()}>
              Wyloguj
            </Button>
          </div>
        )}
      </header>
      <main id="tresc" tabIndex={-1} className="content">
        {children}
      </main>
    </div>
  )
}
