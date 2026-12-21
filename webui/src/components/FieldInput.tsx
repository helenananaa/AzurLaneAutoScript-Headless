/* Adapted wess09/AzurPilot frontend/src/components/FieldInput.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-20 */
import { Switch } from './task-ui/switch'
import type { Value } from '../api/types'
type Props = {
  id: string
  value: Value
  onChange: (value: Value) => void
  type: string
  options: Value[]
  disabled: boolean
  label: string
  translateOption: (value: Value) => string
}

export function FieldInput({ id, value, onChange, type, options, disabled, label, translateOption }: Props) {
  const accessibility = { 'aria-label': label }
  if (type === 'checkbox' || type === 'bool' || typeof value === 'boolean') {
    return (
      <Switch
        id={id}
        checked={!!value}
        disabled={disabled}
        {...accessibility}
        onCheckedChange={(next) => onChange(next)}
      />
    )
  }

  if (options?.length) {
    return (
      <select
        {...accessibility}
        id={id}
        value={JSON.stringify(value)}
        disabled={disabled}
        onChange={(event) => onChange(JSON.parse(event.target.value))}
      >
        {!options.some((option) => option === value) && (
          <option value={JSON.stringify(value)}>{String(value ?? '未设置')}</option>
        )}
        {options.map((option) => (
          <option value={JSON.stringify(option)} key={JSON.stringify(option)}>
            {translateOption?.(option) ?? String(option)}
          </option>
        ))}
      </select>
    )
  }
  return <output>{String(value)}</output>
}
