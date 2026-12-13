import type { InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from 'react'
import { forwardRef, useId } from 'react'
import { PERIOD_UNITS } from '../format'
import styles from './fields.module.css'

interface FieldText {
  label: ReactNode
  hint?: ReactNode
  error?: string | null
}

function describedBy(hintId: string, errorId: string, hint: unknown, error: unknown) {
  const ids = [hint ? hintId : null, error ? errorId : null].filter(Boolean)
  return ids.length ? ids.join(' ') : undefined
}

function Messages({ hintId, errorId, hint, error }: { hintId: string; errorId: string; hint?: ReactNode; error?: string | null }) {
  return (
    <>
      {hint ? (
        <p id={hintId} className={styles.hint}>
          {hint}
        </p>
      ) : null}
      {error ? (
        <p id={errorId} className={styles.error}>
          {error}
        </p>
      ) : null}
    </>
  )
}

export type TextFieldProps = FieldText & InputHTMLAttributes<HTMLInputElement>

/** Pole tekstowe z etykietą, podpowiedzią i błędem powiązanymi przez ``aria-describedby``. */
export const TextField = forwardRef<HTMLInputElement, TextFieldProps>(function TextField(
  { label, hint, error, id, className, ...rest },
  ref,
) {
  const auto = useId()
  const inputId = id ?? auto
  const hintId = `${inputId}-hint`
  const errorId = `${inputId}-error`
  return (
    <div className={[styles.field, className].filter(Boolean).join(' ')}>
      <label htmlFor={inputId} className={styles.label}>
        {label}
      </label>
      <input
        ref={ref}
        id={inputId}
        className={styles.input}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(hintId, errorId, hint, error)}
        {...rest}
      />
      <Messages hintId={hintId} errorId={errorId} hint={hint} error={error} />
    </div>
  )
})

export type SelectFieldProps = FieldText & SelectHTMLAttributes<HTMLSelectElement>

export function SelectField({ label, hint, error, id, className, children, ...rest }: SelectFieldProps) {
  const auto = useId()
  const selectId = id ?? auto
  const hintId = `${selectId}-hint`
  const errorId = `${selectId}-error`
  return (
    <div className={[styles.field, className].filter(Boolean).join(' ')}>
      <label htmlFor={selectId} className={styles.label}>
        {label}
      </label>
      <select
        id={selectId}
        className={styles.input}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(hintId, errorId, hint, error)}
        {...rest}
      >
        {children}
      </select>
      <Messages hintId={hintId} errorId={errorId} hint={hint} error={error} />
    </div>
  )
}

export type CheckboxFieldProps = Omit<FieldText, 'error'> & Omit<InputHTMLAttributes<HTMLInputElement>, 'type'>

export function CheckboxField({ label, hint, id, className, ...rest }: CheckboxFieldProps) {
  const auto = useId()
  const inputId = id ?? auto
  const hintId = `${inputId}-hint`
  return (
    <div className={[styles.check, className].filter(Boolean).join(' ')}>
      <input
        id={inputId}
        type="checkbox"
        className={styles.box}
        aria-describedby={hint ? hintId : undefined}
        {...rest}
      />
      <div>
        <label htmlFor={inputId}>{label}</label>
        {hint ? (
          <p id={hintId} className={styles.hint}>
            {hint}
          </p>
        ) : null}
      </div>
    </div>
  )
}

export interface RadioOption<V extends string> {
  value: V
  label: ReactNode
  hint?: ReactNode
  disabled?: boolean
}

export interface RadioGroupProps<V extends string> {
  legend: ReactNode
  name: string
  value: V
  options: RadioOption<V>[]
  onChange: (value: V) => void
  inline?: boolean
}

export function RadioGroup<V extends string>({ legend, name, value, options, onChange, inline }: RadioGroupProps<V>) {
  const base = useId()
  return (
    <fieldset className={styles.fieldset}>
      <legend className={styles.label}>{legend}</legend>
      <div className={inline ? styles.inline : styles.stack}>
        {options.map((option) => {
          const optionId = `${base}-${option.value}`
          return (
            <div key={option.value} className={styles.check}>
              <input
                id={optionId}
                type="radio"
                name={name}
                className={styles.box}
                value={option.value}
                checked={value === option.value}
                disabled={option.disabled}
                onChange={() => onChange(option.value)}
              />
              <div>
                <label htmlFor={optionId}>{option.label}</label>
                {option.hint ? <p className={styles.hint}>{option.hint}</p> : null}
              </div>
            </div>
          )
        })}
      </div>
    </fieldset>
  )
}

export interface PeriodValue {
  amount: string
  unit: number
}

/** Okres czasu: liczba i jednostka (dni, godziny, minuty, sekundy). */
export function PeriodField({
  legend,
  value,
  onChange,
  error,
  note,
}: {
  legend: ReactNode
  value: PeriodValue
  onChange: (value: PeriodValue) => void
  error?: string | null
  note?: ReactNode
}) {
  return (
    <fieldset className={styles.fieldset}>
      <legend className={styles.label}>{legend}</legend>
      <div className={styles.period}>
        <TextField
          label="Okres"
          type="number"
          min={1}
          inputMode="numeric"
          value={value.amount}
          onChange={(e) => onChange({ amount: e.target.value, unit: value.unit })}
          error={error}
        />
        <SelectField
          label="Jednostka"
          value={value.unit}
          onChange={(e) => onChange({ amount: value.amount, unit: Number(e.target.value) })}
        >
          {PERIOD_UNITS.map((u) => (
            <option key={u.value} value={u.value}>
              {u.label}
            </option>
          ))}
        </SelectField>
      </div>
      {note ? <p className={styles.hint}>{note}</p> : null}
    </fieldset>
  )
}
