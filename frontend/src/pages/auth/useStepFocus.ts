import { useEffect, useRef } from 'react'

/** Fokus na nagłówku nowego kroku, żeby czytnik ekranu ogłosił zmianę (WCAG 2.4.3). */
export function useStepFocus<T extends HTMLElement>(enabled = true) {
  const ref = useRef<T>(null)
  useEffect(() => {
    if (enabled) ref.current?.focus()
  }, [enabled])
  return ref
}
