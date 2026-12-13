import { CircleAlert, CircleCheck, Info, X } from 'lucide-react'
import type { ReactNode } from 'react'
import { createContext, useCallback, useContext, useMemo, useRef, useState } from 'react'
import { T } from '../teksty'
import styles from './Toast.module.css'

export type ToastTone = 'info' | 'success' | 'error'

interface ToastItem {
  id: number
  tone: ToastTone
  message: string
}

type Notify = (message: string, tone?: ToastTone) => void

const ToastContext = createContext<Notify>(() => undefined)

const ICON = { info: Info, success: CircleCheck, error: CircleAlert }
const DURATION_MS = 7000

/**
 * Komunikaty w prawym dolnym rogu, ogłaszane czytnikom ekranu przez ``aria-live``
 * (WF-11: zakończenie analizy). Błędy są ogłaszane od razu (``assertive``).
 */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([])
  const next = useRef(1)

  const dismiss = useCallback((id: number) => {
    setItems((current) => current.filter((item) => item.id !== id))
  }, [])

  const notify = useCallback<Notify>(
    (message, tone = 'info') => {
      const id = next.current++
      setItems((current) => [...current.slice(-3), { id, tone, message }])
      window.setTimeout(() => dismiss(id), DURATION_MS)
    },
    [dismiss],
  )

  const value = useMemo(() => notify, [notify])
  const polite = items.filter((item) => item.tone !== 'error')
  const urgent = items.filter((item) => item.tone === 'error')

  const render = (item: ToastItem) => {
    const Icon = ICON[item.tone]
    return (
      <div key={item.id} className={`${styles.toast} ${styles[item.tone]}`}>
        <Icon size={18} aria-hidden="true" />
        <p>{item.message}</p>
        <button type="button" className={styles.close} aria-label={T.close} onClick={() => dismiss(item.id)}>
          <X size={16} aria-hidden="true" />
        </button>
      </div>
    )
  }

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div className={styles.region}>
        <div role="status" aria-live="polite">
          {polite.map(render)}
        </div>
        <div role="alert" aria-live="assertive">
          {urgent.map(render)}
        </div>
      </div>
    </ToastContext.Provider>
  )
}

export function useToast(): Notify {
  return useContext(ToastContext)
}
