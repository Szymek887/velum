import { Check, Copy } from 'lucide-react'
import { useState } from 'react'
import { Button } from '../../ui/Button'
import { Dialog } from '../../ui/Dialog'
import styles from './Admin.module.css'

/**
 * Hasło tymczasowe pokazane jeden raz. Nie trafia do pamięci przeglądarki ani adresu strony;
 * po zamknięciu okna nie da się go odczytać ponownie.
 */
export function TemporaryPassword({
  login,
  password,
  isNew,
  onClose,
}: {
  login: string
  password: string | null
  /** Nowe konto: przy pierwszym logowaniu ustawia się też weryfikację dwuetapową. */
  isNew: boolean
  onClose: () => void
}) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(password ?? '')
      setCopied(true)
    } catch {
      setCopied(false)
    }
  }
  return (
    <Dialog
      open={password !== null}
      onOpenChange={(open) => {
        if (!open) {
          setCopied(false)
          onClose()
        }
      }}
      title="Hasło tymczasowe"
      description={`Przekaż je użytkownikowi ${login} bezpiecznym kanałem. Po zamknięciu tego okna nie będzie można go wyświetlić ponownie. ${isNew ? 'Przy pierwszym logowaniu trzeba będzie ustawić własne hasło i weryfikację dwuetapową.' : 'Sesje tego konta zostały zakończone; przy następnym logowaniu trzeba będzie ustawić własne hasło.'}`}
      footer={
        <Button
          variant="primary"
          onClick={() => {
            setCopied(false)
            onClose()
          }}
        >
          Gotowe
        </Button>
      }
    >
      <div className={styles.secret}>
        <code className={styles.secretValue} aria-label="Hasło tymczasowe">
          {password}
        </code>
        <Button variant="secondary" onClick={() => void copy()}>
          {copied ? <Check aria-hidden="true" size={16} /> : <Copy aria-hidden="true" size={16} />}
          {copied ? 'Skopiowano' : 'Kopiuj'}
        </Button>
      </div>
      <p className="visually-hidden" role="status">
        {copied ? 'Hasło skopiowano do schowka.' : ''}
      </p>
    </Dialog>
  )
}
