import * as RadixProgress from '@radix-ui/react-progress'

interface ProgressBarProps {
  /** Od 0 do 1; `null` – postęp nieznany. */
  value: number | null
  label: string
  /** Tekst obok paska (np. pozostały czas); domyślnie procent. */
  valueText?: string
}

export function ProgressBar({ value, label, valueText }: ProgressBarProps) {
  const percent = value === null ? null : Math.round(Math.min(1, Math.max(0, value)) * 100)
  const text = valueText ?? (percent === null ? 'w toku' : `${percent}%`)
  return (
    <div className="progress">
      <RadixProgress.Root
        className="progress-track"
        value={percent}
        max={100}
        aria-label={label}
        getValueLabel={() => text}
      >
        <RadixProgress.Indicator
          className="progress-fill"
          style={{ transform: `translateX(-${100 - (percent ?? 0)}%)` }}
          data-indeterminate={percent === null || undefined}
        />
      </RadixProgress.Root>
      <span className="progress-text">{text}</span>
    </div>
  )
}
