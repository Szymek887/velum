import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { apiFetch } from '../../api/client'
import type { CreatedUser, Role, UserAccount } from '../../api/types'
import { useAuth } from '../../auth/context'
import { ROLE_LABEL } from '../../auth/roles'
import { Button } from '../../components/Button'
import { Dialog, DialogClose } from '../../components/Dialog'
import { TextField } from '../../components/Field'
import { Select } from '../../components/Select'
import { useToast } from '../../components/toast-context'
import { formatDateTime } from '../../format'
import { messageOf } from '../auth/errors'
import { SecretDialog } from './SecretDialog'
import './admin.css'

const USERS_KEY = ['users'] as const
const ROLES = (Object.keys(ROLE_LABEL) as Role[]).map((value) => ({ value, label: ROLE_LABEL[value] }))

type ActionKind = 'role' | 'disable' | 'enable' | 'totp' | 'password'

interface Pending {
  kind: ActionKind
  account: UserAccount
}

function accountState(account: UserAccount): string {
  if (!account.active) return 'Wyłączone'
  if (account.locked_until && new Date(account.locked_until) > new Date()) {
    return `Zablokowane do ${formatDateTime(account.locked_until)}`
  }
  return 'Aktywne'
}

/** Konta użytkowników (WF-03): zakładanie, role, blokada i resety. */
export function UsersPage() {
  const { me } = useAuth()
  const client = useQueryClient()
  const toast = useToast()
  const users = useQuery({ queryKey: USERS_KEY, queryFn: () => apiFetch<UserAccount[]>('/api/users') })
  const [login, setLogin] = useState('')
  const [role, setRole] = useState<Role>('operator')
  const [secret, setSecret] = useState<{ title: string; password: string } | null>(null)
  const [pending, setPending] = useState<Pending | null>(null)
  const [newRole, setNewRole] = useState<Role>('operator')

  const create = useMutation({
    mutationFn: () => apiFetch<CreatedUser>('/api/users', { method: 'POST', json: { login, role } }),
    onSuccess: (created) => {
      setSecret({ title: `Konto ${created.login} jest gotowe`, password: created.temporary_password })
      setLogin('')
      void client.invalidateQueries({ queryKey: USERS_KEY })
    },
  })

  const act = useMutation({
    mutationFn: async ({ kind, account }: Pending) => {
      const path = `/api/users/${account.id}`
      if (kind === 'role') return apiFetch(path, { method: 'PATCH', json: { role: newRole } })
      if (kind === 'disable' || kind === 'enable') return apiFetch(path, { method: 'PATCH', json: { active: kind === 'enable' } })
      if (kind === 'totp') return apiFetch(`${path}/reset-2fa`, { method: 'POST' })
      return apiFetch<{ temporary_password: string }>(`${path}/reset-password`, { method: 'POST' })
    },
    onSuccess: (result, { kind, account }) => {
      setPending(null)
      void client.invalidateQueries({ queryKey: USERS_KEY })
      if (kind === 'password') {
        setSecret({ title: `Nowe hasło konta ${account.login}`, password: (result as { temporary_password: string }).temporary_password })
        return
      }
      const done: Record<Exclude<ActionKind, 'password'>, string> = {
        role: `Zmieniono rolę konta ${account.login}`,
        disable: `Wyłączono konto ${account.login}`,
        enable: `Włączono konto ${account.login}`,
        totp: `Zresetowano 2FA konta ${account.login}`,
      }
      toast({ title: done[kind], tone: 'success' })
    },
    onError: (error) => {
      setPending(null)
      toast({ title: 'Nie zapisano zmiany', description: messageOf(error), tone: 'error' })
    },
  })

  const open = (kind: ActionKind, account: UserAccount) => {
    act.reset()
    if (kind === 'role') setNewRole(ROLES.find((r) => r.value !== account.role)?.value ?? account.role)
    setPending({ kind, account })
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    create.mutate()
  }

  return (
    <>
      <div className="page-header">
        <h1>Konta</h1>
      </div>

      <section className="panel admin-form" aria-labelledby="nowe-konto">
        <h2 id="nowe-konto">Nowe konto</h2>
        <form className="inline-form" onSubmit={submit}>
          <TextField
            label="Login"
            hint="3–64 znaki: małe litery, cyfry, kropka, myślnik, podkreślnik."
            value={login}
            onChange={(e) => setLogin(e.target.value)}
            autoComplete="off"
            spellCheck={false}
            required
          />
          <Select label="Rola" value={role} options={ROLES} onChange={setRole} />
          <Button variant="primary" type="submit" busy={create.isPending}>
            Dodaj konto
          </Button>
        </form>
        {create.isError && (
          <div className="alert" role="alert">
            <p>{messageOf(create.error)}</p>
          </div>
        )}
      </section>

      {users.isPending && <p role="status">Wczytywanie kont…</p>}
      {users.isError && (
        <div className="alert" role="alert">
          <p>{messageOf(users.error)}</p>
        </div>
      )}
      {users.data && (
        <table className="table">
          <caption className="visually-hidden">Konta</caption>
          <thead>
            <tr>
              <th scope="col">Login</th>
              <th scope="col">Rola</th>
              <th scope="col">Stan</th>
              <th scope="col">2FA</th>
              <th scope="col">Działania</th>
            </tr>
          </thead>
          <tbody>
            {users.data.map((account) => {
              const own = account.id === me?.id
              const id = `konto-${account.id}`
              return (
                <tr key={account.id}>
                  <th scope="row" id={id} className="account-login">
                    {account.login}
                  </th>
                  <td>{ROLE_LABEL[account.role]}</td>
                  <td>{accountState(account)}</td>
                  <td>{account.totp_confirmed ? 'Skonfigurowane' : 'Nieskonfigurowane'}</td>
                  <td>
                    {own ? (
                      <span className="muted">Twoje konto</span>
                    ) : (
                      <div className="row-actions">
                        <Button variant="quiet" aria-describedby={id} onClick={() => open('role', account)}>
                          Zmień rolę
                        </Button>
                        <Button variant="quiet" aria-describedby={id} onClick={() => open(account.active ? 'disable' : 'enable', account)}>
                          {account.active ? 'Wyłącz' : 'Włącz'}
                        </Button>
                        <Button variant="quiet" aria-describedby={id} onClick={() => open('totp', account)}>
                          Resetuj 2FA
                        </Button>
                        <Button variant="quiet" aria-describedby={id} onClick={() => open('password', account)}>
                          Resetuj hasło
                        </Button>
                      </div>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      )}

      {pending && <ActionDialog pending={pending} newRole={newRole} onNewRole={setNewRole} busy={act.isPending} onConfirm={() => act.mutate(pending)} onClose={() => setPending(null)} />}
      {secret && <SecretDialog title={secret.title} password={secret.password} onClose={() => setSecret(null)} />}
    </>
  )
}

interface ActionDialogProps {
  pending: Pending
  newRole: Role
  onNewRole: (role: Role) => void
  busy: boolean
  onConfirm: () => void
  onClose: () => void
}

const SESSIONS = 'Trwające sesje tego konta zostaną zakończone.'

function ActionDialog({ pending, newRole, onNewRole, busy, onConfirm, onClose }: ActionDialogProps) {
  const { kind, account } = pending
  const copy: Record<ActionKind, { title: string; description: string; confirm: string; danger: boolean }> = {
    role: {
      title: `Zmienić rolę konta ${account.login}?`,
      description: `Obecna rola: ${ROLE_LABEL[account.role]}. Nowa obowiązuje od razu. ${SESSIONS}`,
      confirm: 'Zmień rolę',
      danger: false,
    },
    disable: {
      title: `Wyłączyć konto ${account.login}?`,
      description: `Trwające sesje zostaną zakończone, a logowanie będzie niemożliwe do ponownego włączenia konta.`,
      confirm: 'Wyłącz konto',
      danger: true,
    },
    enable: {
      title: `Włączyć konto ${account.login}?`,
      description: 'Właściciel konta znów będzie mógł się zalogować.',
      confirm: 'Włącz konto',
      danger: false,
    },
    totp: {
      title: `Zresetować 2FA konta ${account.login}?`,
      description: `Przy następnym logowaniu właściciel skonfiguruje 2FA od nowa. ${SESSIONS}`,
      confirm: 'Resetuj 2FA',
      danger: true,
    },
    password: {
      title: `Zresetować hasło konta ${account.login}?`,
      description: `Obecne hasło przestanie działać. Zobaczysz nowe hasło tymczasowe do przekazania właścicielowi. ${SESSIONS}`,
      confirm: 'Resetuj hasło',
      danger: true,
    },
  }
  const text = copy[kind]
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
      tone={text.danger ? 'danger' : 'default'}
      title={text.title}
      description={text.description}
      footer={
        <>
          <DialogClose asChild>
            <Button>Anuluj</Button>
          </DialogClose>
          <Button
            variant={text.danger ? 'danger' : 'primary'}
            busy={busy}
            disabled={kind === 'role' && newRole === account.role}
            onClick={onConfirm}
          >
            {text.confirm}
          </Button>
        </>
      }
    >
      {kind === 'role' && <Select label="Nowa rola" value={newRole} options={ROLES} onChange={onNewRole} />}
    </Dialog>
  )
}
