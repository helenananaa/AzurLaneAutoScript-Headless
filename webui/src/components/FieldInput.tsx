/* Adapted wess09/AzurPilot frontend/src/components/FieldInput.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-22 */
import { lazy, Suspense } from 'react'
import { Select } from './Select'
import { Input } from './ui/input'
import { AutoTextarea } from './AutoTextarea'
import { Switch } from './task-ui/switch'
import type { Value } from '../api/types'
const FilterEditor = lazy(() => import('./FilterEditor').then(m => ({ default: m.FilterEditor })))
export const isFilter = (id: string, value: Value) =>
  typeof value === 'string' && (/(?:filter|priority|order)$/i.test(id) || /[>＞﹥›˃ᐳ❯]/.test(value))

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
      <Select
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
      </Select>
    )
  }
  // AP's task editor preserves ALAS timestamps as local text, including seconds.
  if (type === 'datetime') {
    return <Input {...accessibility} id={id} disabled={disabled} type="text" autoComplete="off"
      placeholder="YYYY-MM-DD HH:mm:ss" value={String(value ?? '')}
      onChange={event => onChange(event.target.value)}
      onKeyDown={event => {
        if (event.key === 'Enter' && !event.nativeEvent.isComposing) event.currentTarget.blur()
      }} />
  }
  if (isFilter(id, value)) {
    return <Suspense fallback={<AutoTextarea id={id} label={label} value={String(value)} disabled={disabled} onChange={onChange} />}>
      <FilterEditor id={id} value={String(value)} label={label} disabled={disabled} onChange={onChange} />
    </Suspense>
  }
  if (type === 'textarea') {
    return <AutoTextarea id={id} label={label} value={String(value)} disabled={disabled} onChange={onChange} />
  }
  if (type === 'number' || type === 'text' || type === 'input') {
    return <Input {...accessibility} id={id} disabled={disabled} type={type === 'number' ? 'number' : 'text'} step="any"
      value={String(value)} onChange={({target}) => onChange(target.value)} />
  }
  return <output>{String(value)}</output>
}
