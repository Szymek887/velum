import { Download, Plus } from 'lucide-react'
import { useState } from 'react'
import type { JobStatus } from '../../api/types'
import { useTheme } from '../../app/theme'
import { STATUS } from '../../teksty'
import { Button } from '../../ui/Button'
import { ConfirmDialog, Dialog } from '../../ui/Dialog'
import { CheckboxField, RadioGroup, SelectField, TextField } from '../../ui/fields'
import { Alert, DataTable, EmptyState, PageHeader, Panel, ProgressBar, StatusBadge } from '../../ui/parts'
import { Spinner } from '../../ui/Spinner'
import { useToast } from '../../ui/Toast'
import styles from './UiGallery.module.css'

/** Galeria komponentów do oceny wyglądu w obu motywach (tylko w trybie deweloperskim). */
export default function UiGallery() {
  const [theme, toggleTheme] = useTheme()
  const [dialog, setDialog] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [mask, setMask] = useState<'wypelnienie' | 'pikselizacja'>('wypelnienie')
  const notify = useToast()

  return (
    <main id="tresc" className={styles.page}>
      <PageHeader
        title="Komponenty interfejsu"
        description="Kierunek A „Redakcja”. Wygląd wynika z frontend/src/styles/tokens.css."
        actions={<Button onClick={toggleTheme}>{theme === 'dark' ? 'Jasny motyw' : 'Ciemny motyw'}</Button>}
      />

      <Panel title="Przyciski">
        <div className={styles.row}>
          <Button variant="primary">Zatwierdź i renderuj</Button>
          <Button>Odrzuć</Button>
          <Button variant="danger">Usuń wynik</Button>
          <Button variant="ghost">Anuluj</Button>
          <Button variant="primary" icon={<Plus size={16} aria-hidden="true" />}>
            Nowe zadanie
          </Button>
          <Button size="sm" icon={<Download size={14} aria-hidden="true" />}>
            Pobierz
          </Button>
          <Button variant="primary" loading>
            Zapisywanie
          </Button>
          <Button disabled>Niedostępny</Button>
        </div>
      </Panel>

      <Panel title="Statusy i postęp">
        <div className={styles.row}>
          {(Object.keys(STATUS) as JobStatus[]).map((status) => (
            <StatusBadge key={status} status={status} />
          ))}
        </div>
        <ProgressBar value={0.64} label="Postęp przykładowy" valueText="64% · ok. 3 min" />
        <Spinner label="Wczytywanie" />
      </Panel>

      <Panel title="Komunikaty">
        <Alert tone="info" title="Podgląd nie odtwarza zmiany głosu">Zmiana głosu będzie słyszalna dopiero w wyniku.</Alert>
        <Alert tone="warning" title="1 element do sprawdzenia" />
        <Alert tone="danger" title="Nie udało się zapisać korekty">Spróbuj ponownie.</Alert>
        <Alert tone="success" title="Zadanie zatwierdzone" />
        <div className={styles.row}>
          <Button onClick={() => notify('Analiza zakończona: wywiad_rynek.mp4', 'success')}>Komunikat: sukces</Button>
          <Button onClick={() => notify('Nie udało się wysłać porcji pliku', 'error')}>Komunikat: błąd</Button>
        </div>
      </Panel>

      <Panel title="Formularze">
        <div className={styles.grid}>
          <TextField label="Login" hint="3–64 znaki: litery a–z, cyfry, kropka, myślnik" />
          <TextField label="Hasło" type="password" error="Nieprawidłowy login lub hasło" />
          <SelectField label="Język materiału" defaultValue="auto">
            <option value="auto">Wykryj automatycznie</option>
            <option value="pl">Polski</option>
          </SelectField>
          <CheckboxField label="Tryb ścisły dla tekstu" hint="Maskuje każdy odczytany tekst" />
          <RadioGroup
            legend="Styl maski"
            name="mask"
            value={mask}
            onChange={setMask}
            inline
            options={[
              { value: 'wypelnienie', label: 'Wypełnienie' },
              { value: 'pikselizacja', label: 'Pikselizacja' },
            ]}
          />
        </div>
      </Panel>

      <Panel title="Tabela i pusty stan">
        <DataTable caption="Przykładowe zadania">
          <thead>
            <tr>
              <th scope="col">Plik</th>
              <th scope="col">Status</th>
              <th scope="col">Postęp</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>wywiad_rynek.mp4</td>
              <td>
                <StatusBadge status="analiza" />
              </td>
              <td>
                <ProgressBar value={0.4} label="Postęp: wywiad_rynek.mp4" />
              </td>
            </tr>
            <tr>
              <td>sonda.mp3</td>
              <td>
                <StatusBadge status="gotowe" />
              </td>
              <td />
            </tr>
          </tbody>
        </DataTable>
        <EmptyState title="Brak zadań">Wgraj pierwszy materiał.</EmptyState>
      </Panel>

      <Panel title="Okna">
        <div className={styles.row}>
          <Button onClick={() => setDialog(true)}>Otwórz okno</Button>
          <Button variant="danger" onClick={() => setConfirm(true)}>
            Otwórz potwierdzenie
          </Button>
        </div>
        <Dialog open={dialog} onOpenChange={setDialog} title="Nowe konto" footer={<Button variant="primary">Utwórz</Button>}>
          <TextField label="Login konta" />
        </Dialog>
        <ConfirmDialog
          open={confirm}
          onOpenChange={setConfirm}
          title="Usunąć wynik?"
          description="Plik wynikowy zostanie usunięty z serwera. Tej operacji nie można cofnąć."
          confirmLabel="Usuń wynik"
          danger
          onConfirm={() => setConfirm(false)}
        />
      </Panel>
    </main>
  )
}
