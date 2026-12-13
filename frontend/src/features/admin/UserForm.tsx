import { useMutation, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useState } from 'react'
import { users } from '../../api/endpoints'
import type { CreatedUser, Role } from '../../api/types'
import { ROLE, ROLES } from '../../teksty'
import { Button } from '../../ui/Button'
import { Dialog } from '../../ui/Dialog'
import { SelectField, TextField } from '../../ui/fields'
import { Alert } from '../../ui/parts'
import styles from './Admin.module.css'

const LOGIN = /^[a-z0-9._-]{3,64}$/

const ROLE_HINT: Record<Role, string> = {
  operator: 'wysyła materiały i pobiera wyniki',
  redaktor: 'przegląda wyniki analizy, poprawia i zatwierdza',
  admin: 'zarządza kontami, profilami reporterów i retencją',
  iod: 'przegląda dziennik audytu',
}

/** Nowe konto: login i rola. Hasło tymczasowe generuje backend. */
export function UserForm({
  open,
  onOpenChange,
  onCreated,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  onCreated: (user: CreatedUser) => void
}) {
  const client = useQueryClient()
  const [login, setLogin] = useState('')
  const [role, setRole] = useState<Role>('operator')
  const [error, setError] = useState<string | null>(null)

  const reset = () => {
    setLogin('')
    setRole('operator')
    setError(null)
    create.reset()
  }

  const create = useMutation({
    mutationFn: () => users.create(login.trim().toLowerCase(), role),
    onSuccess: (user) => {
      void client.invalidateQueries({ queryKey: ['users'] })
      reset()
      onOpenChange(false)
      onCreated(user)
    },
  })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    const problem = LOGIN.test(login.trim().toLowerCase())
      ? null
      : 'Login: 3–64 znaki, litery a–z, cyfry, kropka, myślnik, podkreślnik.'
    setError(problem)
    if (!problem) create.mutate()
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) reset()
        onOpenChange(next)
      }}
      title="Nowy użytkownik"
      description="Po utworzeniu konta zobaczysz hasło tymczasowe do przekazania użytkownikowi."
    >
      <form className={styles.form} onSubmit={submit} noValidate>
        <TextField
          label="Login"
          hint="Małe litery, cyfry, kropka, myślnik lub podkreślnik."
          value={login}
          error={error}
          autoComplete="off"
          spellCheck={false}
          onChange={(e) => setLogin(e.target.value)}
        />
        <SelectField
          label="Rola"
          hint={`Uprawnienia: ${ROLE_HINT[role]}.`}
          value={role}
          onChange={(e) => setRole(e.target.value as Role)}
        >
          {ROLES.map((r) => (
            <option key={r} value={r}>
              {ROLE[r]}
            </option>
          ))}
        </SelectField>
        {create.isError && (
          <Alert tone="danger" title="Nie udało się utworzyć konta">
            {create.error.message}
          </Alert>
        )}
        <div className={styles.formActions}>
          <Button
            variant="secondary"
            onClick={() => {
              reset()
              onOpenChange(false)
            }}
          >
            Anuluj
          </Button>
          <Button type="submit" variant="primary" loading={create.isPending}>
            Utwórz konto
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
