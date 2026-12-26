/* Adapted wess09/AzurPilot frontend/src/pages/FleetSwitch.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-22 */
import { useState } from 'react'
import { ChevronRight, Search, Ship } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import type { Field, Overview, Panel as TaskPanel } from '../api/types'
import type { Controls } from '../components/useSchedulerControls'
import { FieldInput } from '../components/FieldInput'
import { SaveStatus } from '../components/useTaskSettings'
import { SegmentedControl } from '../components/SegmentedControl'
import { Panel, PanelHeading } from '../components/ui/page'
import { Input } from '../components/ui/input'

const tabs = [
  { value: 'info', label: '出击编队' },
  { value: 'tactics', label: '阵型与自律' },
  { value: 'submarine', label: '潜艇' },
  { value: 'opsi', label: '大世界' },
] as const
type Tab = (typeof tabs)[number]['value']

// Read only native ALAS fields. No fleet scanner, game-side roster or separate storage.
function section(field: Field): Tab | undefined {
  const [, group, key] = field.path.split('.')
  if (group === 'OpsiFleet' || group === 'OpsiFleetFilter') return 'opsi'
  if (group === 'Hard' && key === 'HardFleet') return 'info'
  if (group === 'Submarine') return 'submarine'
  if (group === 'Campaign' && key === 'UseFleetLock') return 'tactics'
  if (group === 'Fleet') return ['Fleet1', 'Fleet2', 'FleetOrder'].includes(key!) ? 'info' : 'tactics'
}

export function hasFleetConfig(panels?: TaskPanel[]) {
  return panels?.some(panel => panel.groups.some(group => group.items.some(section)))
}

function FleetField({ task, field, controls }: { task: string; field: Field; controls: Controls }) {
  const { settings } = controls
  const value = settings.edits[field.path] ?? field.value
  return <div className={'fleet-field field-' + field.arg}>
    <label htmlFor={field.path} title={field.help || field.title}>{field.title}</label>
    {field.editable ? <FieldInput
      id={field.path} type={field.type} value={value}
      disabled={!settings.writable || controls.busy}
      label={task + ' · ' + field.title}
      options={field.options.map(([key]) => key)}
      translateOption={value => field.options.find(([key]) => value === key)?.[1] || String(value)}
      onChange={next => settings.change(field, next)}
    /> : <output id={field.path}>{value}</output>}
  </div>
}

export function FleetSwitch({ data, controls }: { data: Overview; controls: Controls }) {
  const { settings } = controls
  const { doc, flush, setComposing } = settings
  const [params, setParams] = useSearchParams()
  const [enabledOnly, setEnabledOnly] = useState(false)
  const [query, setQuery] = useState('')
  if (!doc) return <div className="page-card empty">
    {settings.problem ? <SaveStatus settings={settings}/> : '正在读取舰队配置…'}
  </div>
  const tasks = doc.panels.map(panel => {
    const all = panel.groups.flatMap(group => group.items)
    const schedule = data.tasks.find(t => t.name === panel.name)
    const stage = all.find(f => f.path.endsWith('.Campaign.Name') || f.arg === 'HardStage')
    return { ...panel, schedule, stage, fields: all.filter(section) }
  }).filter(task => task.fields.length)
  const options = tabs.filter(option => tasks.some(task => task.fields.some(f => section(f) === option.value)))
  const tab = options.find(item => item.value === params.get('tab'))?.value ?? options[0]?.value
  if (!tab) return <div className="page-card empty">当前 ALAS 没有提供舰队参数。</div>
  const selected = tasks.map(t => ({ ...t, fields: t.fields.filter(f => section(f) === tab) }))
    .filter(t => t.fields.length && (!enabledOnly || t.schedule?.enabled) &&
      [t.name, t.title, t.stage?.value].join(' ').toLowerCase().includes(query.trim().toLowerCase()))
  const game = data.game
  const formation = game?.formation ?? []
  return <section className="fleet-switch">
    <div className="fleet-toolbar">
      <SegmentedControl label="舰队配置" options={options} value={tab}
        onChange={next => setParams({tab: next}, {replace: true})}/>
      <label className="plan-search"><Search size={15}/>
        <Input type="search" aria-label="搜索舰队任务" placeholder="任务或关卡" value={query}
          onChange={event => setQuery(event.target.value)} />
      </label>
      <button className="button subtle" aria-pressed={enabledOnly}
        onClick={() => setEnabledOnly(value => !value)}>仅已启用</button>
      {!settings.problem && <SaveStatus settings={settings}/>}
    </div>
    {settings.problem && <SaveStatus settings={settings}/>}
    <div className="fleet-caption">
      <span>按任务保存 ALAS 参数。开关和下一次运行时间保持不变。</span>
      {game?.live && formation.length === 3 && <strong>
        <Ship size={15}/>本次出击 {game.stage} · {formation.slice(0,2).filter(Boolean).join('、')} 队
        {!!formation[2] && ' · 潜艇 ' + formation[2] + ' 队'}
      </strong>}
    </div>
    <div className="fleet-list scroll" key={data.id + ':' + tab} role="tabpanel" aria-label="任务舰队参数"
      onBlur={flush} onCompositionStart={() => setComposing(true)} onCompositionEnd={() => setComposing(false)}>
      {selected.map(panel => <Panel key={panel.name} className={'fleet-row fleet-' + tab}>
        <PanelHeading icon={<Ship size={16}/>} title={<Link to={'/i/' + data.id + '/task/' + panel.name}>
          {panel.title}<ChevronRight size={14}/></Link>}/>
        <div className="fleet-tag">
          {panel.schedule && <span data-enabled={panel.schedule.enabled}>
            {panel.schedule.enabled ? '已启用' : '未启用'}
          </span>}
          <span>{panel.stage?.value || panel.name}</span>
        </div>
        <div className="fleet-fields">
          {panel.fields.map(field => <FleetField key={field.path} field={field} controls={controls} task={panel.title}/>)}
        </div>
      </Panel>)}
      {!selected.length && <div className="page-card empty">没有匹配的舰队配置</div>}
    </div>
  </section>
}
