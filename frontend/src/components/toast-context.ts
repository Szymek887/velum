import { createContext, useContext } from 'react'

export type ToastTone = 'info' | 'success' | 'error'

export interface ToastMessage {
  title: string
  description?: string
  tone?: ToastTone
  /** Przycisk w komunikacie, np. przejście do zadania. */
  action?: { label: string; onSelect: () => void }
}

export const ToastContext = createContext<(message: ToastMessage) => void>(() => undefined)

/** Pokazuje komunikat w regionie powiadomień (`ToastProvider`). */
export function useToast() {
  return useContext(ToastContext)
}
