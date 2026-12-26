import { ContextMenu } from '../components/ContextMenu'
import { useTaskActions } from '../components/RunNowMenu'
import { TaskTools } from '../components/TaskTools'
import { Select } from '../components/Select'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Play, Anchor, CalendarCheck, ChevronRight, Compass, Gift, LockKeyhole,
  Search, Settings2, ShoppingBag, Sparkles, Swords, type LucideIcon,
} from 'lucide-react'
import { SaveStatus } from '../components/useTaskSettings'
import type { Overview, Task } from '../api/types'
import { statusLabel } from '../api/session'
import { Switch } from '../components/task-ui/switch'
import type { Controls } from '../components/useSchedulerControls'

const icons: Record<string, LucideIcon> = {
  Alas: Settings2, Farm: Swords, Event: Sparkles, EventDaily: CalendarCheck,
  Reward: Gift, DailyMission: CalendarCheck, Opsi: Compass,
}
const purchases = new Set(['ShopFrequent','ShopOnce','Shipyard','OpsiShop','OpsiVoucher','OpsiArchive'])
const labels = { running: '执行中', pending: '已到期', waiting: '已排期', disabled: '未启用' }
const filters = ['全部', '已启用', '已到期', '未启用'] as const

function schedule(task: Task, today: string) {
  if (!task.enabled || task.state === 'running' || task.state === 'disabled') return '—'
  const [date, time] = task.nextRun.split(' ')
  if (date === '2020-01-01') return '首次执行'
  return (date === today ? '今天' : date) + '  ' + time?.slice(0, 5)
}

export function TaskCenter({data, controls}: {data: Overview; controls: Controls}) {
  const { settings } = controls
  const { menuItems, canRun, run } = useTaskActions(data, controls)
  const { doc, edits, change } = settings
  const [filter, setFilter] = useState<typeof filters[number]>('全部')
  const [query, setQuery] = useState('')
  const [group, setGroup] = useState('')
  const menu = Object.entries(data.catalog.menu)
  const tasks = data.tasks.map(task => {
    const [key, category] = menu.find(([, entry]) => entry.tasks.includes(task.name)) || ['Other', undefined]
    const fields = doc?.panels.find(p => p.name === task.name)?.groups.flatMap(g => g.items) || []
    const toggle = fields.find(f => f.path === task.name + '.Scheduler.Enable')
    const enabled = toggle ? Boolean(edits[toggle.path] ?? toggle.value) : task.enabled
    return {...task, enabled, key, category: category?.title || '其他', toggle, count: fields.filter(f => f.editable).length}
  })
  const enabled = tasks.filter(t => t.enabled).length
  const counts = [tasks.length, enabled, controls.pending, tasks.length - enabled]
  const visible = tasks.filter(t => (!group || group === t.key) &&
    (filter === '全部' || (filter === '已到期' ? t.state === 'pending' : t.enabled === (filter === '已启用'))) &&
    (t.title + ' ' + t.name).toLowerCase().includes(query.trim().toLowerCase()))
  const available = settings.writable && !controls.busy
  const stop = controls.isRunning
  const isolation=doc?.failureIsolation
  const handle=doc?.panels.find(p=>p.name==='Alas')?.groups.flatMap(g=>g.items)
    .find(field=>field.path==='Alas.Error.HandleError')
  const handling=handle && (edits[handle.path] ?? handle.value)

  return <section className="task-center">
    <header className="task-summary">
      <strong>{settings.offline?'离线模板':statusLabel[data.report.state]}</strong>
      <span>已启用 {enabled} 项任务</span>
      {data.native_settings && <span>按任务配置自动购买</span>}
      {isolation && <span title={isolation.help}>
        <Switch aria-label={isolation.title} checked={!!(edits[isolation.path] ?? isolation.value)}
          disabled={!available || !isolation.editable} onCheckedChange={value=>change(isolation,value)}/>
        {isolation.title}
      </span>}
      {!settings.problem && <SaveStatus settings={settings} />}
      <TaskTools data={data} controls={controls}/>
    </header>
    {settings.problem && <SaveStatus settings={settings} />}
    {isolation && !!(edits[isolation.path] ?? isolation.value) && <div className="warning plan-alert">
      {handling===false?'请在 ALAS 设置中开启错误处理，任务隔离才会生效。':isolation.help}
    </div>}
    {!settings.offline && (data.warning || !data.config || !data.can_edit) &&
      <div className="warning plan-alert">{data.warning || (!data.config ? data.report.detail :
        stop ? '当前进程未提供配置同步，暂时只读。' : '只读模式，可查看任务和排期。')}
      </div>}
    <div className="panel task-deck">
      <div className="task-tools">
        <div className="task-filters">{filters.map((label, idx) =>
          <button key={label} aria-pressed={filter === label} onClick={() => setFilter(label)}>
            {label}<span>{counts[idx]}</span>
          </button>)}</div>
        <Select aria-label="任务分类" value={group} onChange={e => setGroup(e.target.value)}>
          <option value="">全部分类</option>
          {menu.filter(([key]) => tasks.some(t => t.key === key)).map(([key,entry]) =>
            <option key={key} value={key}>{entry.title}</option>)}
        </Select>
        <label className="plan-search"><Search size={15}/>
          <input type="search" aria-label="筛选任务" value={query} placeholder="名称或命令" onChange={e => setQuery(e.target.value)}/>
        </label>
      </div>
      <div className="task-scroll">
        <div className="task-line task-head"><span>任务名称</span><span>分类</span><span>状态</span>
          <span>下次运行</span><span>启用</span><span>配置</span></div>
        {visible.map(t => {
          const Icon = purchases.has(t.name) ? ShoppingBag : icons[t.key] || Anchor
          const to = '/i/'+data.id+'/task/'+t.name
          const field = t.toggle
          const locked = field?.native
          return <ContextMenu key={t.name} items={menuItems(t)}><div className="task-line" data-command={t.name}>
            <Link className="task-name" to={to}>
              <span className={'task-icon group-' + t.key}><Icon size={18} strokeWidth={1.8}/></span>
              <span><strong>{t.title}</strong><small>{t.name}</small></span>
            </Link>
            <span className="task-category">{t.category}</span>
            <span className={'task-phase ' + t.state}>
              {data.report.isolated_tasks?.includes(t.name) && (stop || !t.enabled)
                ? (t.enabled?'本轮暂停':'报错关闭') : labels[t.state]}
            </span>
            <time>{schedule(t, data.read_at.slice(0,10))}
              {t.state === 'waiting' && canRun(t) && <button className="icon-button row-now" title="立刻运行"
                aria-label={'立刻运行' + t.title} onClick={() => run([t.name])}><Play size={13}/></button>}
            </time>
            <div className="task-switch">
              {locked ? <span className="task-lock" title="由 ALAS 保持启用"><LockKeyhole size={13}/>固定</span> :
                field?.editable || !available ? <Switch aria-label={t.title+'开关'} checked={t.enabled}
                  disabled={!available || !field?.editable} onCheckedChange={value => field && change(field, value)}/> : <span className="task-lock">只读</span>}
            </div>
            <Link className="task-open" aria-label={'配置'+t.title} to={to}>{t.count ? '设置' : '查看'}<ChevronRight size={14}/></Link>
          </div></ContextMenu>
        })}
        {!visible.length && <div className="empty">没有匹配的调度任务</div>}
      </div>
      <footer>显示 {visible.length} / {tasks.length} 项 <span>任务开关和执行顺序遵循 ALAS 原生配置。</span></footer>
    </div>
  </section>
}
