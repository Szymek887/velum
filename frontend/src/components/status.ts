import type { JobStatus } from '../api/types'

export const STATUS_LABEL: Record<JobStatus, string> = {
  w_kolejce: 'W kolejce',
  analiza: 'Analiza',
  do_przegladu: 'Do przeglądu',
  zatwierdzone: 'Zatwierdzone',
  odrzucone: 'Odrzucone',
  eksport: 'Eksport',
  gotowe: 'Gotowe',
  blad: 'Błąd',
  wygasle: 'Wygasłe',
}
