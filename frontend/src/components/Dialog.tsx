import * as RadixDialog from '@radix-ui/react-dialog'
import type { ReactNode } from 'react'

interface DialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: ReactNode
  description?: ReactNode
  children?: ReactNode
  /** Przyciski na dole okna; pierwszy fokus dostaje pierwszy element do obsługi w oknie. */
  footer?: ReactNode
  /** Okno ostrzegające (np. odrzucenie zadania): czerwony pasek u góry i rola `alertdialog`. */
  tone?: 'default' | 'danger'
}

/** Okno modalne: pułapka fokusu, Escape zamyka, fokus wraca do przycisku (WCAG 2.4.3). */
export function Dialog({ open, onOpenChange, title, description, children, footer, tone = 'default' }: DialogProps) {
  return (
    <RadixDialog.Root open={open} onOpenChange={onOpenChange}>
      <RadixDialog.Portal>
        <RadixDialog.Overlay className="dialog-overlay" />
        <RadixDialog.Content
          className={`dialog dialog-${tone}`}
          role={tone === 'danger' ? 'alertdialog' : 'dialog'}
          {...(description ? {} : { 'aria-describedby': undefined })}
        >
          <RadixDialog.Title className="dialog-title">{title}</RadixDialog.Title>
          {description && <RadixDialog.Description className="dialog-description">{description}</RadixDialog.Description>}
          {children}
          {footer && <div className="dialog-footer">{footer}</div>}
        </RadixDialog.Content>
      </RadixDialog.Portal>
    </RadixDialog.Root>
  )
}

export const DialogClose = RadixDialog.Close
