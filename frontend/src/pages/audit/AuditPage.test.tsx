import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import type { AuditEntry } from '../../api/types'
import { routes } from '../../routes'
import { expectNoAxeViolations } from '../../test/axe'
import { renderWithProviders } from '../../test/render'
import { admin, iod, server } from '../../test/server'
import { AuditPage } from './AuditPage'

const ENTRIES: AuditEntry[] = [
  {
    id: 12,
    user_id: 2,
    user_login: 'redaktor',
    action: 'job.approved',
    object_type: 'job',
    object_id: '3f2a9c41-8b7e-4d2a-9c1f-0a1b2c3d4e5f',
    details: {},
    ip: '10.0.0.7',
    created_at: '2026-12-09T08:15:00Z',
  },
  {
    id: 11,
    user_id: 3,
    user_login: 'admin',
    action: 'settings.updated',
    object_type: 'settings',
    object_id: 'retention',
    details: { default_retention_s: { old: 259200, new: 172800 } },
    ip: '10.0.0.2',
    created_at: '2026-12-08T16:00:00Z',
  },
  {
    id: 10,
    user_id: null,
    user_login: null,
    action: 'voice.enrolled',
    object_type: null,
    object_id: null,
    details: {},
    ip: null,
    created_at: '2026-12-08T12:00:00Z',
  },
]

function auditApi(total = ENTRIES.length) {
  const queries: URLSearchParams[] = []
  server.use(
    http.get('/api/audit', ({ request }) => {
      queries.push(new URL(request.url).searchParams)
      return HttpResponse.json({ items: ENTRIES, total })
    }),
  )
  return queries
}

describe('AuditPage (WF-43, NF-15)', () => {
  it('shows entries with Polish action names and no edit actions', async () => {
    auditApi()
    const { container } = renderWithProviders(<AuditPage />, { me: iod, route: '/audyt' })

    const table = await screen.findByRole('table', { name: 'Dziennik audytu' })
    const [, approved, settings, unknown] = within(table).getAllByRole('row')
    expect(approved).toHaveTextContent('Zatwierdzenie zadania')
    expect(approved).toHaveTextContent('redaktor')
    expect(approved).toHaveTextContent('Zadanie 3f2a9c41')
    expect(approved).toHaveTextContent('10.0.0.7')
    expect(settings).toHaveTextContent('Zmiana ustawień')
    expect(settings).toHaveTextContent('default_retention_s: 259200 → 172800')
    expect(unknown).toHaveTextContent('voice.enrolled')
    expect(unknown).toHaveTextContent('system')
    expect(within(table).queryAllByRole('button')).toHaveLength(0)
    await expectNoAxeViolations(container)
  })

  it('sends the filters in the query', async () => {
    const queries = auditApi()
    const { user } = renderWithProviders(<AuditPage />, { me: admin, route: '/audyt' })
    await screen.findByRole('table', { name: 'Dziennik audytu' })

    await user.selectOptions(screen.getByRole('combobox', { name: 'Działanie' }), 'job.approved')
    await user.type(screen.getByRole('textbox', { name: 'Login użytkownika' }), 'jan')
    await user.type(screen.getByLabelText('Od dnia'), '2026-12-01')
    await user.type(screen.getByLabelText('Do dnia'), '2026-12-02')
    await user.click(screen.getByRole('button', { name: 'Filtruj' }))

    await waitFor(() => expect(queries.at(-1)?.get('action')).toBe('job.approved'))
    const query = queries.at(-1)!
    expect(query.get('login')).toBe('jan')
    expect(query.get('from')).toBe('2026-12-01T00:00:00+01:00')
    expect(query.get('to')).toBe('2026-12-03T00:00:00+01:00')
    expect(query.get('offset')).toBe('0')
  })

  it('filters by a group of actions', async () => {
    const queries = auditApi()
    const { user } = renderWithProviders(<AuditPage />, { me: admin, route: '/audyt' })
    await screen.findByRole('table', { name: 'Dziennik audytu' })

    await user.selectOptions(screen.getByRole('combobox', { name: 'Działanie' }), 'auth.')
    await user.click(screen.getByRole('button', { name: 'Filtruj' }))

    await waitFor(() => expect(queries.at(-1)?.get('action')).toBe('auth.'))
  })

  it('pages through entries', async () => {
    const queries = auditApi(120)
    const { user } = renderWithProviders(<AuditPage />, { me: admin, route: '/audyt' })
    await screen.findByRole('table', { name: 'Dziennik audytu' })

    expect(screen.getByText('Strona 1 z 3')).toBeInTheDocument()
    await user.click(screen.getByRole('link', { name: 'Następna strona' }))

    await waitFor(() => expect(queries.at(-1)?.get('offset')).toBe('50'))
    expect(await screen.findByText('Strona 2 z 3')).toBeInTheDocument()
  })

  it('lets the data protection officer see only the audit log', async () => {
    auditApi()
    server.use(http.get('/api/users', () => HttpResponse.json([])))
    renderWithProviders(<></>, { me: iod, appRoutes: routes, route: '/admin/konta' })

    expect(await screen.findByRole('heading', { name: 'Brak dostępu' })).toBeInTheDocument()
    const nav = screen.getByRole('navigation', { name: 'Główna' })
    expect(within(nav).getAllByRole('link').map((l) => l.textContent)).toEqual(['Dziennik audytu'])
  })
})
