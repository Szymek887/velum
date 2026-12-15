import type { JobStatus } from '../api/types'
import { STATUS_LABEL } from './status'

/** Grupa wizualna stanu: kolor i kształt znacznika powtarzają informację z tekstu. */
const TONE: Record<JobStatus, 'wait' | 'work' | 'action' | 'done' | 'stop'> = {
  w_kolejce: 'wait',
  analiza: 'work',
  do_przegladu: 'action',
  zatwierdzone: 'work',
  eksport: 'work',
  gotowe: 'done',
  odrzucone: 'stop',
  blad: 'stop',
  wygasle: 'wait',
}

export function StatusBadge({ status }: { status: JobStatus }) {
  return (
    <span className={`status status-${TONE[status]}`}>
      <span className="status-mark" aria-hidden="true" />
      {STATUS_LABEL[status]}
    </span>
  )
}
