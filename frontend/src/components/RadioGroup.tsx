import * as RadixRadio from '@radix-ui/react-radio-group'
import { useId, type ReactNode } from 'react'

export interface RadioOption<T extends string> {
  value: T
  label: ReactNode
  description?: ReactNode
  disabled?: boolean
}

interface RadioGroupProps<T extends string> {
  legend: ReactNode
  value: T
  options: readonly RadioOption<T>[]
  onValueChange: (value: T) => void
  /** Układ opcji w wierszu (krótkie etykiety). */
  inline?: boolean
}

export function RadioGroup<T extends string>({ legend, value, options, onValueChange, inline }: RadioGroupProps<T>) {
  const id = useId()
  return (
    <fieldset className="fieldset">
      <legend className="field-label" id={`${id}-legenda`}>
        {legend}
      </legend>
      <RadixRadio.Root
        className={inline ? 'radio-group radio-group-inline' : 'radio-group'}
        value={value}
        onValueChange={(next) => onValueChange(next as T)}
        aria-labelledby={`${id}-legenda`}
      >
        {options.map((option) => {
          const itemId = `${id}-${option.value}`
          const descriptionId = option.description ? `${itemId}-opis` : undefined
          return (
            <div className="choice" key={option.value}>
              <RadixRadio.Item
                id={itemId}
                className="radio"
                value={option.value}
                disabled={option.disabled}
                aria-describedby={descriptionId}
              >
                <RadixRadio.Indicator className="radio-mark" />
              </RadixRadio.Item>
              <div>
                <label htmlFor={itemId} className="choice-label">
                  {option.label}
                </label>
                {option.description && (
                  <p className="choice-description" id={descriptionId}>
                    {option.description}
                  </p>
                )}
              </div>
            </div>
          )
        })}
      </RadixRadio.Root>
    </fieldset>
  )
}
