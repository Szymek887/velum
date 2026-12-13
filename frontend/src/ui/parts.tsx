import {
  Ban,
  CircleAlert,
  CircleCheck,
  CircleDashed,
  Clock,
  Cog,
  Eye,
  FileOutput,
  Hourglass,
  Info,
  TriangleAlert,
} from 'lucide-react'
import type { ReactNode } from 'react'
import type { JobStatus } from '../api/types'
import { STATUS } from '../teksty'
import styles from './parts.module.css'
import { Button } from './Button'

const STATUS_ICON: Record<JobStatus, typeof Clock> = {
  w_kolejce: Clock,
  analiza: Cog,
  do_przegladu: Eye,
  zatwierdzone: Hourglass,
  odrzucone: Ban,
  eksport: FileOutput,
  gotowe: CircleCheck,
  blad: CircleAlert,
  wygasle: CircleDashed,
}

const STATUS_TONE: Record<JobStatus, string> = {
  w_kolejce: 'neutral',
  analiza: 'accent',
  do_przegladu: 'warning',
  zatwierdzone: 'accent',
  odrzucone: 'neutral',
  eksport: 'accent',
  gotowe: 'success',
  blad: 'danger',
  wygasle: 'neutral',
}

/** Status zadania: zawsze tekst i ikona, nigdy sam kolor (WCAG 1.4.1). */
export function StatusBadge({ status }: { status: JobStatus }) {
  const Icon = STATUS_ICON[status]
  return (
    <span className={`${styles.badge} ${styles[STATUS_TONE[status]]}`}>
      <Icon size={14} aria-hidden="true" />
      {STATUS[status]}
    </span>
  )
}

export interface ProgressBarProps {
  value: number
  label: string
  /** Tekst obok paska, np. „64% · ok. 3 min”. */
  valueText?: string
}

export function ProgressBar({ value, label, valueText }: ProgressBarProps) {
  const percent = Math.round(Math.min(1, Math.max(0, value)) * 100)
  const text = valueText ?? `${percent}%`
  return (
    <div className={styles.progress}>
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        aria-valuetext={text}
        className={styles.track}
      >
        <div className={styles.fill} style={{ width: `${percent}%` }} />
      </div>
      <span className={`${styles.progressText} tabular`} aria-hidden="true">
        {text}
      </span>
    </div>
  )
}

export type AlertTone = 'info' | 'warning' | 'danger' | 'success'

const ALERT_ICON = { info: Info, warning: TriangleAlert, danger: CircleAlert, success: CircleCheck }

/** Komunikat w treści strony; błędy jako ``role="alert"``, żeby czytnik ogłosił je od razu. */
export function Alert({ tone = 'info', title, children }: { tone?: AlertTone; title?: ReactNode; children?: ReactNode }) {
  const Icon = ALERT_ICON[tone]
  return (
    <div className={`${styles.alert} ${styles[`alert_${tone}`]}`} role={tone === 'danger' ? 'alert' : undefined}>
      <Icon size={18} aria-hidden="true" />
      <div>
        {title ? <p className={styles.alertTitle}>{title}</p> : null}
        {children ? <div>{children}</div> : null}
      </div>
    </div>
  )
}

export function Panel({ title, actions, children, className }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={[styles.panel, className].filter(Boolean).join(' ')}>
      {title || actions ? (
        <div className={styles.panelHead}>
          {title ? <h2>{title}</h2> : <span />}
          {actions}
        </div>
      ) : null}
      {children}
    </section>
  )
}

export function PageHeader({ title, description, actions }: { title: ReactNode; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className={styles.pageHeader}>
      <div>
        <h1>{title}</h1>
        {description ? <p className={styles.muted}>{description}</p> : null}
      </div>
      {actions ? <div className={styles.actions}>{actions}</div> : null}
    </div>
  )
}

export function EmptyState({ title, children }: { title: ReactNode; children?: ReactNode }) {
  return (
    <div className={styles.empty}>
      <p className={styles.emptyTitle}>{title}</p>
      {children}
    </div>
  )
}

/** Tabela z podpisem dla czytników ekranu i przewijaniem poziomym na wąskim ekranie. */
export function DataTable({ caption, children }: { caption: string; children: ReactNode }) {
  return (
    <div className={styles.tableWrap} tabIndex={0} role="region" aria-label={caption}>
      <table className={styles.table}>
        <caption className="visually-hidden">{caption}</caption>
        {children}
      </table>
    </div>
  )
}

/** Przełącznik stron listy; nie pokazuje się, gdy jest tylko jedna strona. */
export function Pager({
  label,
  page,
  pages,
  onPage,
}: {
  label: string
  page: number
  pages: number
  onPage: (page: number) => void
}) {
  if (pages <= 1) return null
  return (
    <nav aria-label={label} className={styles.pager}>
      <Button size="sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>
        Poprzednia
      </Button>
      <span className="tabular">
        Strona {page} z {pages}
      </span>
      <Button size="sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>
        Następna
      </Button>
    </nav>
  )
}
