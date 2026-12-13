import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Mic, MicOff, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { reporters } from '../../api/endpoints'
import type { Reporter } from '../../api/types'
import { T } from '../../teksty'
import { Button } from '../../ui/Button'
import { ConfirmDialog } from '../../ui/Dialog'
import { Alert, DataTable, EmptyState, PageHeader } from '../../ui/parts'
import { Spinner } from '../../ui/Spinner'
import { useToast } from '../../ui/Toast'
import { useAuth } from '../auth/AuthProvider'
import { ReporterForm } from './ReporterForm'
import { VoiceUpload } from './VoiceUpload'
import styles from './ReportersPage.module.css'

export default function ReportersPage() {
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin'
  const client = useQueryClient()
  const notify = useToast()
  const list = useQuery({ queryKey: ['reporters'], queryFn: reporters.list })
  const [creating, setCreating] = useState(false)
  const [toDelete, setToDelete] = useState<Reporter | null>(null)

  const remove = useMutation({
    mutationFn: (r: Reporter) => reporters.remove(r.id).then(() => r),
    onSuccess: (r) => {
      client.setQueryData<Reporter[]>(['reporters'], (old) => old?.filter((x) => x.id !== r.id))
      notify(`Usunięto profil: ${r.name}.`, 'success')
    },
    onError: (error) => notify(error.message, 'error'),
    onSettled: () => setToDelete(null),
  })

  return (
    <>
      <PageHeader
        title="Profile reporterów"
        description="Twarz i głos reportera przypisanego do zadania pozostają bez zmian. Pozostałe osoby są anonimizowane."
        actions={
          isAdmin ? (
            <Button variant="primary" onClick={() => setCreating(true)}>
              <Plus aria-hidden="true" size={16} /> Dodaj profil
            </Button>
          ) : null
        }
      />
      {list.isPending ? (
        <Spinner label="Wczytywanie profili" />
      ) : list.isError ? (
        <Alert tone="danger" title="Nie udało się wczytać profili">
          {list.error.message}{' '}
          <Button variant="ghost" onClick={() => void list.refetch()}>
            {T.retry}
          </Button>
        </Alert>
      ) : list.data.length === 0 ? (
        <EmptyState title="Nie ma jeszcze profili reporterów">
          {isAdmin
            ? 'Dodaj profil ze zdjęciami twarzy, żeby reporter nie był maskowany.'
            : 'Profile dodaje administrator.'}
        </EmptyState>
      ) : (
        <DataTable caption="Profile reporterów">
          <thead>
            <tr>
              <th scope="col">Nazwa</th>
              <th scope="col">Próbka głosu</th>
              {isAdmin ? (
                <th scope="col">
                  <span className="visually-hidden">Akcje</span>
                </th>
              ) : null}
            </tr>
          </thead>
          <tbody>
            {list.data.map((r) => (
              <tr key={r.id}>
                <td>{r.name}</td>
                <td>
                  <div className={styles.voiceCell}>
                    <span className={styles.voice}>
                      {r.has_voice ? <Mic aria-hidden="true" size={16} /> : <MicOff aria-hidden="true" size={16} />}
                      {r.has_voice ? 'Jest — głos rozpoznawany' : 'Brak — rozpoznawanie tylko po twarzy'}
                    </span>
                    {isAdmin ? <VoiceUpload reporter={r} /> : null}
                  </div>
                </td>
                {isAdmin ? (
                  <td className={styles.actions}>
                    <Button variant="ghost" onClick={() => setToDelete(r)}>
                      <Trash2 aria-hidden="true" size={16} /> Usuń{' '}
                      <span className="visually-hidden">profil {r.name}</span>
                    </Button>
                  </td>
                ) : null}
              </tr>
            ))}
          </tbody>
        </DataTable>
      )}
      {isAdmin ? <ReporterForm open={creating} onOpenChange={setCreating} /> : null}
      <ConfirmDialog
        open={toDelete !== null}
        onOpenChange={(open) => !open && setToDelete(null)}
        title="Usunąć profil reportera?"
        description={`Profil „${toDelete?.name ?? ''}” i jego dane biometryczne zostaną trwale usunięte.`}
        confirmLabel="Usuń profil"
        danger
        pending={remove.isPending}
        onConfirm={() => toDelete && remove.mutate(toDelete)}
      />
    </>
  )
}
