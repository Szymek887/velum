import * as RadixCheckbox from '@radix-ui/react-checkbox'
import { useId, type ReactNode } from 'react'

interface CheckboxProps {
  label: ReactNode
  description?: ReactNode
  checked: boolean
  onCheckedChange: (checked: boolean) => void
  disabled?: boolean
  name?: string
}

export function Checkbox({ label, description, checked, onCheckedChange, disabled, name }: CheckboxProps) {
  const id = useId()
  const descriptionId = description ? `${id}-opis` : undefined
  return (
    <div className="choice">
      <RadixCheckbox.Root
        id={id}
        name={name}
        className="checkbox"
        checked={checked}
        disabled={disabled}
        aria-describedby={descriptionId}
        onCheckedChange={(state) => onCheckedChange(state === true)}
      >
        <RadixCheckbox.Indicator className="checkbox-mark" />
      </RadixCheckbox.Root>
      <div>
        <label htmlFor={id} className="choice-label">
          {label}
        </label>
        {description && (
          <p className="choice-description" id={descriptionId}>
            {description}
          </p>
        )}
      </div>
    </div>
  )
}
