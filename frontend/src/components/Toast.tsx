import * as RadixToast from '@radix-ui/react-toast'
import { useCallback, useMemo, useState, type ReactNode } from 'react'
import { ToastContext, type ToastMessage } from './toast-context'

interface ShownToast extends ToastMessage {
  id: number
}

let nextId = 0

/**
 * Region komunikatów (WCAG 4.1.3): komunikaty są ogłaszane przez czytnik ekranu,
 * błędy natychmiast, pozostałe po bieżącej wypowiedzi. F8 przenosi fokus do regionu.
 */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ShownToast[]>([])
  const notify = useCallback((message: ToastMessage) => {
    nextId += 1
    setToasts((current) => [...current.slice(-2), { ...message, id: nextId }])
  }, [])
  const remove = (id: number) => setToasts((current) => current.filter((toast) => toast.id !== id))
  const value = useMemo(() => notify, [notify])
  return (
    <ToastContext.Provider value={value}>
      <RadixToast.Provider label="Powiadomienie" duration={6000}>
        {children}
        {toasts.map((toast) => (
          <RadixToast.Root
            key={toast.id}
            className={`toast toast-${toast.tone ?? 'info'}`}
            type={toast.tone === 'error' ? 'foreground' : 'background'}
            duration={toast.tone === 'error' ? 12000 : undefined}
            onOpenChange={(open) => {
              if (!open) remove(toast.id)
            }}
          >
            <RadixToast.Title className="toast-title">{toast.title}</RadixToast.Title>
            {toast.description && (
              <RadixToast.Description className="toast-description">{toast.description}</RadixToast.Description>
            )}
            {toast.action && (
              <RadixToast.Action className="toast-action" altText={toast.action.label} onClick={toast.action.onSelect}>
                {toast.action.label}
              </RadixToast.Action>
            )}
            <RadixToast.Close className="toast-close" aria-label="Zamknij powiadomienie">
              ×
            </RadixToast.Close>
          </RadixToast.Root>
        ))}
        <RadixToast.Viewport className="toast-viewport" label="Powiadomienia ({hotkey})" hotkey={['F8']} />
      </RadixToast.Provider>
    </ToastContext.Provider>
  )
}
