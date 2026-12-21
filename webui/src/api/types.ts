export type Mode = 'readonly' | 'control' | 'demo'
export type Status =
  | 'queued'
  | 'sleeping'
  | 'paused'
  | 'idle'
  | 'starting'
  | 'running'
  | 'stopping'
  | 'stopped'
  | 'failed'
  | 'error'
  | 'unknown'
  | 'foreign'
export type TaskState = 'running' | 'pending' | 'waiting' | 'disabled'
export type Action = 'start' | 'stop' | 'save'
export type Value = boolean | string
export type Change = { path: string; value: Value }
export type Instance = { id: number; name: string; status: Status; currentTask: string }
export type Task = { name: string; title: string; state: TaskState; enabled: boolean; nextRun: string }
export type Report = {
  state: Status
  detail: string
  last_command: string
  current_task: string
  total: number
  failed: number
  passed: boolean | null
  cleanup: boolean | null
  stop_at: string
  stop_reason: string
  history: string[]
}
export type LogEntry = { id: number; text: string; level: string }
export type Logs = { cursor: number; entries: LogEntry[]; reset: boolean; error: string }
export type Catalog = {
  menu: Record<string, { title: string; tasks: string[] }>
  titles: Record<string, string>
}
export type Overview = {
  queue?: {
    node: string
    game: string
    slots: number
    used: number
    mode: 'resident' | 'elastic' | 'queued'
    phase: string
    position: number | null
    priority: number
    wake_at: number | null
    next_run: number | null
    successor: string
  }
  id: number
  name: string
  backend: string | null
  config: string | null
  stop_local: string | null
  report: Report
  warning: string
  revision: string
  can_start: boolean
  can_stop: boolean
  can_edit: boolean
  tasks: Task[]
  catalog: Catalog
  budgets: string[]
  limits: Record<string, number>
  stage: string
  logs: Logs
  read_at: string
}
export type Packet = { view: Overview; mode: Mode; instances: Instance[] }
export type Field = {
  path: string
  arg: string
  title: string
  help: string
  native: boolean
  evidence: string
  type: string
  value: Value
  editable: boolean
  options: [string, string][]
}
export type Group = { group_name: string; group_title: string; items: Field[] }
export type Panel = { name: string; title: string; groups: Group[] }
export type Settings = { revision: string; writable: boolean; panels: Panel[] }
export type Bootstrap = { session: string; mode: Mode; labels: string[]; version: number }
