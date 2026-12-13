import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useState } from 'react'
import { users } from '../../api/endpoints'
import type { Role, UserOut } from '../../api/types'
import { formatDateTime } from '../../format'
import { ROLE, ROLES, T } from '../../teksty'
import { Button } from '../../ui/Button'
import { ConfirmDialog } from '../../ui/Dialog'
import { SelectField } from '../../ui/fields'
import { Alert, DataTable, PageHeader } from '../../ui/parts'
import { Spinner } from '../../ui/Spinner'
import { useToast } from '../../ui/Toast'
import { useAuth } from '../auth/AuthProvider'
import styles from './Admin.module.css'
import { TemporaryPassword } from './TemporaryPassword'
import { UserForm } from './UserForm'

type Action = 'block' | 'unblock' | 'reset-password' | 'reset-2fa'

const CONFIRM: Record<Action, { title: string; text: (login: string) => string; label: string; danger: boolean }> = {
  block: {
    title: 'Zablokować konto?',
    text: (l) => `Sesje konta ${l} zostaną zakończone, a logowanie będzie niemożliwe, dopóki nie odblokujesz konta.`,
    label: 'Zablokuj',
    danger: true,
  },
  unblock: {
    title: 'Odblokować konto?',
    text: (l) => `Logowanie na konto ${l} znów będzie możliwe.`,
    label: 'Odblokuj',
    danger: false,
  },
  'reset-password': {
    title: 'Zresetować hasło?',
    text: (l) => `Sesje konta ${l} zostaną zakończone. Zobaczysz hasło tymczasowe do przekazania.`,
    label: 'Resetuj hasło',
    danger: true,
  },
  'reset-2fa': {
    title: 'Zresetować weryfikację dwuetapową?',
    text: (l) =>
      `Sesje konta ${l} zostaną zakończone, a przy następnym logowaniu trzeba będzie od nowa skonfigurować aplikację uwierzytelniającą.`,
    label: 'Resetuj 2FA',
    danger: true,
  },
}

function accountState(u: UserOut): string {
  if (!u.active) return 'Zablokowane przez administratora'
  if (u.locked_until && new Date(u.locked_until) > new Date()) {
    return `Zablokowane po nieudanych logowaniach do ${formatDateTime(u.locked_until)}`
  }
  return 'Aktywne'
}

export default function UsersPage() {
  const { user: me } = useAuth()
  const client = useQueryClient()
  const notify = useToast()
  const list = useQuery({ queryKey: ['users'], queryFn: users.list })
  const [creating, setCreating] = useState(false)
  const [asking, setAsking] = useState<{ action: Action; user: UserOut } | null>(null)
  const [secret, setSecret] = useState<{ login: string; password: string; isNew: boolean } | null>(null)

  const putUser = (u: UserOut) =>
    client.setQueryData<UserOut[]>(['users'], (old) => old?.map((x) => (x.id === u.id ? u : x)))

  const setRole = useMutation({
    mutationFn: ({ user, role }: { user: UserOut; role: Role }) => users.update(user.id, { role }),
    onSuccess: (u) => {
      putUser(u)
      notify(`Zmieniono rolę ${u.login}: ${ROLE[u.role]}.`, 'success')
    },
    onError: (error) => notify(error.message, 'error'),
  })

  const act = useMutation({
    mutationFn: async ({ action, user }: { action: Action; user: UserOut }) => {
      switch (action) {
        case 'block':
        case 'unblock':
          return { user: await users.update(user.id, { active: action === 'unblock' }) }
        case 'reset-2fa':
          return { user: await users.resetTotp(user.id) }
        case 'reset-password':
          return { password: (await users.resetPassword(user.id)).temporary_password }
      }
    },
    onSuccess: (result, { action, user }) => {
      if (result.user) putUser(result.user)
      if (result.password) setSecret({ login: user.login, password: result.password, isNew: false })
      else notify(`${CONFIRM[action].label}: ${user.login} — gotowe.`, 'success')
    },
    onError: (error) => notify(error.message, 'error'),
    onSettled: () => setAsking(null),
  })

  return (
    <>
      <PageHeader
        title="Użytkownicy"
        description="Konta pracowników redakcji i ich role."
        actions={
          <Button variant="primary" onClick={() => setCreating(true)}>
            <Plus aria-hidden="true" size={16} /> Dodaj użytkownika
          </Button>
        }
      />
      {list.isPending ? (
        <Spinner label="Wczytywanie użytkowników" />
      ) : list.isError ? (
        <Alert tone="danger" title="Nie udało się wczytać użytkowników">
          {list.error.message}{' '}
          <Button variant="ghost" onClick={() => void list.refetch()}>
            {T.retry}
          </Button>
        </Alert>
      ) : (
        <DataTable caption="Użytkownicy">
          <thead>
            <tr>
              <th scope="col">Login</th>
              <th scope="col">Rola</th>
              <th scope="col">Stan konta</th>
              <th scope="col">2FA</th>
              <th scope="col">
                <span className="visually-hidden">Akcje</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {list.data.map((u) => {
              const self = u.id === me?.id
              return (
                <tr key={u.id}>
                  <td>
                    {u.login}
                    {self ? <span className={styles.self}> (Ty)</span> : null}
                  </td>
                  <td>
                    <SelectField
                      className={styles.roleSelect}
                      label={<span className="visually-hidden">Rola użytkownika {u.login}</span>}
                      value={u.role}
                      disabled={self || (setRole.isPending && setRole.variables?.user.id === u.id)}
                      onChange={(e) => setRole.mutate({ user: u, role: e.target.value as Role })}
                    >
                      {ROLES.map((r) => (
                        <option key={r} value={r}>
                          {ROLE[r]}
                        </option>
                      ))}
                    </SelectField>
                  </td>
                  <td>{accountState(u)}</td>
                  <td>{u.totp_confirmed ? 'Skonfigurowana' : 'Nieskonfigurowana'}</td>
                  <td>
                    {self ? (
                      <span className={styles.muted}>Własne konto zmienisz po zalogowaniu jako inny administrator.</span>
                    ) : (
                      <div className={styles.rowActions}>
                        {(['reset-password', 'reset-2fa', u.active ? 'block' : 'unblock'] as Action[]).map((action) => (
                          <Button key={action} size="sm" variant="ghost" onClick={() => setAsking({ action, user: u })}>
                            {CONFIRM[action].label}{' '}
                            <span className="visually-hidden">{u.login}</span>
                          </Button>
                        ))}
                      </div>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </DataTable>
      )}
      <UserForm
        open={creating}
        onOpenChange={setCreating}
        onCreated={(u) => setSecret({ login: u.login, password: u.temporary_password, isNew: true })}
      />
      <TemporaryPassword
        login={secret?.login ?? ''}
        password={secret?.password ?? null}
        isNew={secret?.isNew ?? true}
        onClose={() => setSecret(null)}
      />
      {asking ? (
        <ConfirmDialog
          open
          onOpenChange={(open) => !open && setAsking(null)}
          title={CONFIRM[asking.action].title}
          description={CONFIRM[asking.action].text(asking.user.login)}
          confirmLabel={CONFIRM[asking.action].label}
          danger={CONFIRM[asking.action].danger}
          pending={act.isPending}
          onConfirm={() => act.mutate(asking)}
        />
      ) : null}
    </>
  )
}
