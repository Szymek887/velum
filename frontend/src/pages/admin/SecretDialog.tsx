import { Button } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { useToast } from '../../components/toast-context'

interface SecretDialogProps {
  title: string
  password: string
  onClose: () => void
}

/** Hasło tymczasowe pokazywane raz (WF-03): po zamknięciu znika z pamięci strony. */
export function SecretDialog({ title, password, onClose }: SecretDialogProps) {
  const toast = useToast()
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(password)
      toast({ title: 'Skopiowano hasło', tone: 'success' })
    } catch {
      toast({ title: 'Nie udało się skopiować', description: 'Zaznacz hasło i skopiuj je ręcznie.', tone: 'error' })
    }
  }
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
      title={title}
      description="Przekaż hasło tymczasowe właścicielowi konta. Przy pierwszym logowaniu ustawi własne hasło i 2FA."
      footer={
        <Button variant="primary" onClick={onClose}>
          Gotowe
        </Button>
      }
    >
      <div className="secret">
        <code className="secret-value">{password}</code>
        <Button onClick={() => void copy()}>Kopiuj hasło</Button>
      </div>
      <p className="secret-warning">Po zamknięciu tego okna hasła nie da się wyświetlić ponownie.</p>
    </Dialog>
  )
}
