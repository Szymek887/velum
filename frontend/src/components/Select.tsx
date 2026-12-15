import type { ReactNode, SelectHTMLAttributes } from 'react'
import { Field } from './Field'

export interface Option<T extends string> {
  value: T
  label: string
}

interface SelectProps<T extends string> extends Omit<SelectHTMLAttributes<HTMLSelectElement>, 'onChange' | 'value' | 'id'> {
  label: ReactNode
  hint?: ReactNode
  error?: string | null
  value: T
  options: readonly Option<T>[]
  onChange: (value: T) => void
}

/**
 * Natywna lista wyboru: pełna obsługa klawiatury i czytników ekranu w każdej przeglądarce
 * (NF-16, NF-18), bez warstwy nad oknem jak w Radix Select.
 */
export function Select<T extends string>({ label, hint, error, value, options, onChange, ...rest }: SelectProps<T>) {
  return (
    <Field label={label} hint={hint} error={error}>
      {(control) => (
        <span className="select">
          <select {...rest} {...control} value={value} onChange={(event) => onChange(event.target.value as T)}>
            {options.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </span>
      )}
    </Field>
  )
}
