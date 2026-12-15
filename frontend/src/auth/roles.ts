import type { Role } from '../api/types'

export const ROLE_LABEL: Record<Role, string> = {
  operator: 'Operator',
  redaktor: 'Redaktor',
  admin: 'Administrator',
  iod: 'Inspektor ochrony danych',
}

export interface NavItem {
  to: string
  label: string
}

const WORK: NavItem[] = [
  { to: '/zadania', label: 'Zadania' },
  { to: '/zadania/nowe', label: 'Nowe zadanie' },
]
const AUDIT: NavItem = { to: '/audyt', label: 'Dziennik audytu' }

export const NAVIGATION: Record<Role, NavItem[]> = {
  operator: WORK,
  redaktor: WORK,
  admin: [
    { to: '/admin/konta', label: 'Konta' },
    { to: '/admin/retencja', label: 'Retencja' },
    { to: '/admin/reporterzy', label: 'Reporterzy' },
    AUDIT,
  ],
  iod: [AUDIT],
}

/** Strona startowa roli. */
export function homeFor(role: Role): string {
  return NAVIGATION[role][0].to
}
