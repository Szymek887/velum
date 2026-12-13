import { FilePlus2, ListVideo, LogOut, Moon, ScrollText, Sun, Timer, UserRound, Users } from 'lucide-react'
import type { ReactNode } from 'react'
import { useEffect, useState } from 'react'
import { NavLink } from 'react-router'
import { lastApiActivity } from '../api/client'
import type { Me, Role } from '../api/types'
import type { Theme } from '../app/theme'
import { APP_NAME, ROLE, T } from '../teksty'
import styles from './AppShell.module.css'

export interface NavItem {
  to: string
  label: string
  icon: ReactNode
  roles: Role[]
}

export const NAV_ITEMS: NavItem[] = [
  { to: '/zadania', label: T.nav.jobs, icon: <ListVideo size={18} />, roles: ['operator', 'redaktor'] },
  { to: '/zadania/nowe', label: T.nav.newJob, icon: <FilePlus2 size={18} />, roles: ['operator', 'redaktor'] },
  { to: '/reporterzy', label: T.nav.reporters, icon: <UserRound size={18} />, roles: ['admin', 'redaktor', 'operator'] },
  { to: '/admin/uzytkownicy', label: T.nav.users, icon: <Users size={18} />, roles: ['admin'] },
  { to: '/admin/retencja', label: T.nav.retention, icon: <Timer size={18} />, roles: ['admin'] },
  { to: '/admin/audyt', label: T.nav.audit, icon: <ScrollText size={18} />, roles: ['admin', 'iod'] },
]

export function navFor(role: Role): NavItem[] {
  return NAV_ITEMS.filter((item) => item.roles.includes(role))
}

const IDLE_MS = 30 * 60 * 1000

/** Pozostały czas bezczynności sesji (30 min od ostatniego żądania, NF-11). */
function SessionTimer() {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 15_000)
    return () => window.clearInterval(timer)
  }, [])
  const minutes = Math.max(0, Math.ceil((IDLE_MS - (now - lastApiActivity())) / 60_000))
  return (
    <span className={`${styles.timer} ${minutes <= 5 ? styles.timerLow : ''}`}>
      Sesja: {minutes} min
    </span>
  )
}

export interface AppShellProps {
  user: Me
  theme: Theme
  onToggleTheme: () => void
  onLogout: () => void
  children: ReactNode
}

export function AppShell({ user, theme, onToggleTheme, onLogout, children }: AppShellProps) {
  const items = navFor(user.role)
  return (
    <div className={styles.shell}>
      <a href="#tresc" className={styles.skip}>
        {T.skipLink}
      </a>
      <nav aria-label={T.nav.label} className={styles.nav}>
        <div className={styles.brand}>{APP_NAME.toUpperCase()}</div>
        <ul className={styles.navList}>
          {items.map((item) => (
            <li key={item.to}>
              <NavLink
                to={item.to}
                end
                className={({ isActive }) => `${styles.navLink} ${isActive ? styles.active : ''}`}
              >
                <span aria-hidden="true">{item.icon}</span>
                {item.label}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
      <div className={styles.main}>
        <header className={styles.header}>
          <span className={styles.user}>
            {user.login} · <strong>{ROLE[user.role]}</strong>
          </span>
          <SessionTimer />
          <button
            type="button"
            className={styles.iconButton}
            onClick={onToggleTheme}
            aria-label={theme === 'dark' ? T.themeLight : T.themeDark}
          >
            {theme === 'dark' ? <Sun size={18} aria-hidden="true" /> : <Moon size={18} aria-hidden="true" />}
          </button>
          <button type="button" className={styles.logout} onClick={onLogout}>
            <LogOut size={16} aria-hidden="true" />
            {T.logout}
          </button>
        </header>
        <main id="tresc" tabIndex={-1} className={styles.content}>
          {children}
        </main>
      </div>
    </div>
  )
}
