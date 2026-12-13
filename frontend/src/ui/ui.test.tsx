import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import type { JobStatus } from '../api/types'
import { STATUS } from '../teksty'
import { expectNoAxeViolations } from '../test/axe'
import { AppShell, navFor } from './AppShell'
import { Button } from './Button'
import { ConfirmDialog, Dialog } from './Dialog'
import { CheckboxField, RadioGroup, SelectField, TextField } from './fields'
import { Alert, DataTable, ProgressBar, StatusBadge } from './parts'
import { ToastProvider, useToast } from './Toast'

describe('fields', () => {
  it('links label, hint and error to the input', async () => {
    const { container } = render(<TextField label="Login" hint="Małe litery" error="Pole wymagane" />)
    const input = screen.getByLabelText('Login')

    expect(input).toHaveAttribute('aria-invalid', 'true')
    expect(input).toHaveAccessibleDescription('Małe litery Pole wymagane')
    await expectNoAxeViolations(container)
  })

  it('renders select, checkbox and radio group accessibly', async () => {
    const onChange = vi.fn()
    const { container } = render(
      <form>
        <SelectField label="Język" defaultValue="pl">
          <option value="pl">Polski</option>
        </SelectField>
        <CheckboxField label="Tryb ścisły" hint="Więcej masek" />
        <RadioGroup
          legend="Styl maski"
          name="mask"
          value="a"
          onChange={onChange}
          options={[
            { value: 'a', label: 'Wypełnienie' },
            { value: 'b', label: 'Pikselizacja' },
          ]}
        />
      </form>,
    )
    await userEvent.click(screen.getByLabelText('Pikselizacja'))

    expect(onChange).toHaveBeenCalledWith('b')
    expect(screen.getByRole('group', { name: 'Styl maski' })).toBeInTheDocument()
    await expectNoAxeViolations(container)
  })
})

describe('Dialog', () => {
  function Harness() {
    const [open, setOpen] = useState(false)
    return (
      <>
        <Button onClick={() => setOpen(true)}>Otwórz</Button>
        <Dialog open={open} onOpenChange={setOpen} title="Nowe konto">
          <TextField label="Login" />
        </Dialog>
      </>
    )
  }

  it('keeps focus inside and returns it to the trigger', async () => {
    const user = userEvent.setup()
    render(<Harness />)
    const trigger = screen.getByRole('button', { name: 'Otwórz' })

    await user.click(trigger)
    const dialog = screen.getByRole('dialog', { name: 'Nowe konto' })
    expect(dialog).toContainElement(document.activeElement as HTMLElement)
    await user.tab()
    await user.tab()
    await user.tab()
    expect(dialog).toContainElement(document.activeElement as HTMLElement)

    await user.keyboard('{Escape}')
    await waitFor(() => expect(trigger).toHaveFocus())
  })

  it('confirm dialog calls onConfirm', async () => {
    const onConfirm = vi.fn()
    render(
      <ConfirmDialog
        open
        onOpenChange={() => undefined}
        title="Usunąć wynik?"
        description="Tej operacji nie można cofnąć."
        confirmLabel="Usuń"
        onConfirm={onConfirm}
        danger
      />,
    )

    expect(screen.getByRole('alertdialog', { name: 'Usunąć wynik?' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Usuń' }))
    expect(onConfirm).toHaveBeenCalledTimes(1)
  })
})

describe('parts', () => {
  it('status badge has text for every status', () => {
    for (const status of Object.keys(STATUS) as JobStatus[]) {
      const { unmount } = render(<StatusBadge status={status} />)
      expect(screen.getByText(STATUS[status])).toBeInTheDocument()
      unmount()
    }
  })

  it('progress bar exposes its value', async () => {
    const { container } = render(<ProgressBar value={0.643} label="Postęp analizy" valueText="64% · ok. 3 min" />)
    const bar = screen.getByRole('progressbar', { name: 'Postęp analizy' })

    expect(bar).toHaveAttribute('aria-valuenow', '64')
    expect(bar).toHaveAttribute('aria-valuetext', '64% · ok. 3 min')
    await expectNoAxeViolations(container)
  })

  it('danger alert is announced and table has a caption', async () => {
    const { container } = render(
      <>
        <Alert tone="danger" title="Nie udało się" />
        <DataTable caption="Zadania">
          <thead>
            <tr>
              <th scope="col">Plik</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>a.mp4</td>
            </tr>
          </tbody>
        </DataTable>
      </>,
    )

    expect(screen.getByRole('alert')).toHaveTextContent('Nie udało się')
    expect(screen.getByRole('table', { name: 'Zadania' })).toBeInTheDocument()
    await expectNoAxeViolations(container)
  })
})

describe('Toast', () => {
  function Notifier() {
    const notify = useToast()
    return (
      <>
        <Button onClick={() => notify('Analiza zakończona', 'success')}>ok</Button>
        <Button onClick={() => notify('Błąd wysyłki', 'error')}>err</Button>
      </>
    )
  }

  it('announces messages in live regions', async () => {
    render(
      <ToastProvider>
        <Notifier />
      </ToastProvider>,
    )
    await userEvent.click(screen.getByRole('button', { name: 'ok' }))
    await userEvent.click(screen.getByRole('button', { name: 'err' }))

    expect(screen.getByRole('status')).toHaveTextContent('Analiza zakończona')
    expect(screen.getByRole('alert')).toHaveTextContent('Błąd wysyłki')
  })
})

describe('AppShell', () => {
  it('shows navigation for the role only', () => {
    expect(navFor('operator').map((i) => i.to)).toEqual(['/zadania', '/zadania/nowe', '/reporterzy'])
    expect(navFor('iod').map((i) => i.to)).toEqual(['/admin/audyt'])
    expect(navFor('admin').map((i) => i.to)).not.toContain('/zadania')
  })

  it('has skip link, landmarks and no violations', async () => {
    const onLogout = vi.fn()
    const { container } = render(
      <MemoryRouter initialEntries={['/zadania']}>
        <AppShell user={{ id: 1, login: 'jan.k', role: 'redaktor' }} theme="light" onToggleTheme={() => undefined} onLogout={onLogout}>
          <h1>Zadania</h1>
        </AppShell>
      </MemoryRouter>,
    )

    expect(screen.getByRole('link', { name: 'Przejdź do treści' })).toHaveAttribute('href', '#tresc')
    expect(screen.getByRole('link', { name: 'Zadania' })).toHaveAttribute('aria-current', 'page')
    expect(screen.queryByRole('link', { name: 'Użytkownicy' })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Wyloguj' }))
    expect(onLogout).toHaveBeenCalled()
    await expectNoAxeViolations(container)
  })
})
