import { lazy, Suspense, useRef, useState, type ChangeEvent } from 'react'
import { ArrowDownToLine, ArrowUpFromLine, ListOrdered, RotateCcw } from 'lucide-react'
import { Dialog } from './Dialog'
import { SaveStatus } from './useTaskSettings'
import type { Controls } from './useSchedulerControls'
import type { Field, Overview, Settings, Value } from '../api/types'

const TaskPriorityEditor = lazy(() => import('./TaskPriorityEditor').then(m => ({ default: m.TaskPriorityEditor })))
type Edit = [Field, Value]
type Values = Record<string, Record<string, Record<string, unknown>>>

export function defaultEdits(fields: Field[], edits: Record<string, Value>) {
  const changes: Edit[] = []
  for (const field of fields) {
    if (!field.editable || field.defaultValue === undefined || field.path.includes('.Scheduler.')) continue
    // ALAS exposes some live progress counters as inputs for manual corrections.
    if (/\.(?:Emotion\.Fleet[12](?:Record|Value)|EventDaily\.LastStage|OpsiExplore\.LastZone|Exercise\.OpponentRefresh(?:Record|Value)|(?:ShipyardDr|Shipyard|BuyFurniture)\.LastRun)$/.test(field.path)) continue
    if (field.defaultValue !== (edits[field.path] ?? field.value)) changes.push([field, field.defaultValue])
  }
  return changes
}

export function ResetTask({ fields, title, controls }: { fields: Field[]; title: string; controls: Controls }) {
  const [open, setOpen] = useState(false)
  const { settings } = controls
  const changes = defaultEdits(fields, settings.edits)
  return <>
    <button className="button subtle" disabled={!changes.length || !settings.writable || controls.busy}
      title="恢复本任务的可编辑参数，保留开关、排期和任务进度" onClick={() => setOpen(true)}>
      <RotateCcw size={14}/>恢复默认
    </button>
    {open && <Dialog title={'恢复默认 · ' + title} close={() => setOpen(false)}
      footer={<><button className="button secondary" onClick={() => setOpen(false)}>取消</button>
        <button className="button primary" disabled={!settings.writable || !changes.length}
          onClick={() => { settings.batch(changes); setOpen(false) }}>恢复 {changes.length} 项</button></>}>
      <p>使用本机 ALAS 的默认参数，保留任务开关、下一次运行时间和进度。</p>
      <ul className="change-preview">{changes.map(([f, value]) =>
        <li key={f.path}>{f.title}<span>{value === true ? '开启' : value === false ? '关闭' : f.options.find(([v]) => v === value)?.[1] || value || '默认'}</span></li>)}</ul>
    </Dialog>}
  </>
}

function fieldsOf(doc: Settings) {
  return doc.panels.flatMap(p => p.groups.flatMap(g => g.items)).filter(field => field.editable)
}

/** Use only schema-exposed task values. Never serialize a bundle, device identity or credentials. */
function download(doc: Settings, name: string) {
  const value: Values = { Alas: { Emulator: {} } }
  for (const field of fieldsOf(doc)) {
    const [task, group, key] = field.path.split('.')
    if (!task || !group || !key) continue
    const groupData = ((value[task] ??= {})[group] ??= {})
    groupData[key] = field.stored === undefined ? field.value : field.stored
  }
  if (doc.priority) {
    const order = doc.priority.value === doc.priority.defaultValue ? [] : String(doc.priority.value).split(/\s*>\s*/)
    value.Alas!.Storage = { Storage: { HeadlessTaskPriority: order } }
  }
  const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' }))
  const link = document.createElement('a')
  link.download = name.replace(/[^\w\u4e00-\u9fff-]/g, '_') + '.json'
  link.href = url
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function parseImport(text: string, doc: Settings) {
  let data
  try { data = JSON.parse(text.replace(/^\uFEFF/, '')) }
  catch { throw Error('文件内容不是有效的 JSON。') }
  if (!data || Array.isArray(data) || typeof data !== 'object' || !data.Alas) throw Error('请选择 ALAS 任务配置。')
  const changes: Edit[] = []
  let matched = 0
  for (const field of fieldsOf(doc)) {
    const [panel, group, key] = field.path.split('.')
    if (!panel || !group || !key) continue
    const input: unknown = data[panel]?.[group]?.[key]
    if (input === undefined) continue
    matched++
    if (input === field.stored) continue
    if (input !== null && !['number', 'string', 'boolean'].includes(typeof input)) throw Error(field.title + ' 的类型无效。')
    const value = input === null ? field.defaultValue ?? '' : typeof input === 'boolean' ? input : String(input)
    if (typeof value !== typeof field.value) throw Error(field.title + ' 的类型不匹配。')
    if (value !== field.value) changes.push([field, value])
  }
  if (!matched) throw Error('没有找到与当前实例匹配的任务参数。')
  const priority: unknown = data.Alas?.Storage?.Storage?.HeadlessTaskPriority
  if (doc.priority?.editable && Array.isArray(priority) && priority.every(p => typeof p === 'string')) {
    const value = priority.length ? priority.join('\n> ') : String(doc.priority.defaultValue ?? '')
    if (value !== doc.priority.value) changes.push([doc.priority, value])
  }
  return changes
}

export function TaskTools({ data, controls }: { data: Overview; controls: Controls }) {
  const { settings } = controls
  const { doc, edits, writable, pending } = settings
  const priority = doc?.priority
  const [sorting, setSorting] = useState(false)
  const [file, setFile] = useState<{ name: string; changes: Edit[]; revision: string }>()
  const input = useRef<HTMLInputElement>(null)
  const idle = writable && !pending && !controls.busy && !!doc
  async function upload(event: ChangeEvent<HTMLInputElement>) {
    const selected = event.target.files?.[0]
    event.target.value = ''
    if (!selected || !doc) return
    try {
      if (selected.size > 4 << 20) throw Error('配置超过 4 MB。')
      setFile({ name: selected.name, changes: parseImport(await selected.text(), doc), revision: doc.revision })
    } catch (e) {
      controls.setResult({ error: true, message: (e as Error).message })
    }
  }
  return <div className="task-extras">
    {priority && <button className="button subtle" disabled={!writable || controls.busy}
      onClick={() => setSorting(true)}><ListOrdered size={16}/>优先级</button>}
    <input type="file" hidden ref={input} aria-label="选择任务配置" accept=".json,application/json" onChange={upload}/>
    <button title="导入任务配置" aria-label="导入任务配置" className="icon-button" disabled={!idle}
      onClick={() => input.current?.click()}><ArrowUpFromLine size={16}/></button>
    <button title="导出任务配置" aria-label="导出任务配置" className="icon-button" disabled={!idle}
      onClick={() => doc && download(doc, data.name)}><ArrowDownToLine size={16}/></button>
    {sorting && priority && <Dialog title="任务优先级" close={() => setSorting(false)} className="priority-modal">
      <p className="muted">拖动任务或输入序号。多个任务同时到期时，ALAS 会按此顺序选择任务。</p>
      <Suspense fallback={<p>正在读取优先级…</p>}>
        <TaskPriorityEditor id={priority.path} catalog={data.catalog} schedulerTasks={data.tasks.map(t => t.name)}
          label="任务优先级" value={String(edits[priority.path] ?? priority.value)}
          defaultValue={String(priority.defaultValue)} disabled={!writable} onChange={next => settings.change(priority, next)}/>
      </Suspense>
      <SaveStatus settings={settings}/>
    </Dialog>}
    {file && <Dialog title="导入任务配置" close={() => setFile(undefined)} footer={<>
      <button className="button secondary" onClick={() => setFile(undefined)}>取消</button>
      <button className="button primary" disabled={!idle || !file.changes.length || file.revision !== data.revision}
        onClick={() => { settings.batch(file.changes); setFile(undefined) }}>导入 {file.changes.length} 项</button>
    </>}>
      <p>{file.name} · 仅导入当前可编辑的任务参数、开关和排期，保留设备、密钥及内部进度。</p>
      {file.revision !== data.revision ? <p role="alert">实例配置已更新，请重新选择文件。</p> :
        !file.changes.length ? <p>与当前配置相同。</p> :
          <ul className="change-preview">{file.changes.map(([f]) =>
            <li key={f.path}>{data.catalog.titles[f.path.split('.')[0]!] || 'ALAS'}<span>{f.title}</span></li>)}</ul>}
    </Dialog>}
  </div>
}
