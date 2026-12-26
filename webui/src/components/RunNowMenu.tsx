/* Adapted wess09/AzurPilot frontend/src/components/RunNowMenu.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-22 */
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Play } from 'lucide-react'
import type { Catalog, Field, Overview, Task, Value } from '../api/types'
import type { Controls } from './useSchedulerControls'
import type { ContextMenuItem } from './ContextMenu'
import { Dialog } from './Dialog'

/** AP leaves Restart to the individual command. */
export function waitingTasks(tasks: Task[]) {
  return tasks.filter(task => task.state === 'waiting' && task.name !== 'Restart').map(task => task.name)
}

export function groupWaiting(waiting: string[], menu: Catalog['menu']) {
  return Object.entries(menu)
    .map(([key, group]) => ({ key, title: group.title, tasks: waiting.filter(task => group.tasks.includes(task)) }))
    .filter(group => group.tasks.length > 0)
}

export function useTaskActions(data: Overview, controls: Controls) {
  const navigate = useNavigate()
  const { settings } = controls
  const fields = new Map(settings.doc?.panels.map(p => [p.name, p.groups.flatMap(g => g.items)]))
  const lookup = (name: string, arg: string) => fields.get(name)?.find(f => f.path === name + '.Scheduler.' + arg)
  const writable = settings.writable && !controls.busy
  function canRun(task: Task) {
    return writable && !settings.offline && task.enabled && task.state !== 'running' &&
      task.state !== 'disabled' && !!lookup(task.name, 'NextRun')?.editable
  }
  function run(names: string[]) {
    const changes: [Field, Value][] = []
    for (const name of names) {
      const field = lookup(name, 'NextRun')
      if (!field?.editable) return
      changes.push([field, ''])
    }
    settings.batch(changes)
  }
  function menuItems(task: Task): ContextMenuItem[] {
    const enabled = lookup(task.name, 'Enable')
    const value = enabled ? settings.edits[enabled.path] ?? enabled.value : false
    return [
      { label: '打开配置', run: () => navigate('/i/' + data.id + '/task/' + task.name) },
      { label: '立刻运行', disabled: !canRun(task), run: () => run([task.name]) },
      ...(enabled?.editable ? [{ label: value ? '停用任务' : '启用任务', disabled: !writable, run: () => settings.change(enabled, !value) }] : []),
    ]
  }
  return { run, canRun, menuItems }
}

export function RunNowMenu({ data, controls }: { data: Overview; controls: Controls }) {
  const [open, setOpen] = useState(false)
  const { run, canRun } = useTaskActions(data, controls)
  const waiting = waitingTasks(data.tasks.filter(canRun))
  const groups = groupWaiting(waiting, data.catalog.menu)
  if (!waiting.length && !open) return null
  function submit(tasks: string[]) {
    run(tasks)
    setOpen(false)
  }
  return <>
    <button type="button" className="button subtle icon-only rail-run-now" aria-label="批量立刻运行" title="批量立刻运行"
      disabled={!waiting.length} onClick={() => setOpen(true)}><Play size={14}/></button>
    {open && <Dialog title="批量立刻运行" close={() => setOpen(false)} className="run-now-modal">
      <div className="form-stack">
        <p>把已排期任务的下次运行时间改为立即到期。ALAS 在下一轮按优先级选择任务。重启任务可单独操作。</p>
        <button type="button" className="button primary" disabled={!waiting.length} onClick={() => submit(waiting)}>
          <Play size={15}/>全部立刻运行（{waiting.length}）
        </button>
        <div className="run-now-groups">
          {groups.map(group => <button type="button" className="button secondary" key={group.key}
            title={group.tasks.map(task => data.catalog.titles[task]).join('、')}
            onClick={() => submit(group.tasks)}>
            <Play size={14}/>{group.title} ({group.tasks.length})
          </button>)}
        </div>
      </div>
    </Dialog>}
  </>
}
