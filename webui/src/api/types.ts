export type Mode = 'readonly' | 'control' | 'demo'
export type Status =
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
export type Metric = { value: number; at: number; current: boolean }
export type GameState = {
  source?: 'check'
  live: boolean
  generation: number
  at: number
  page: string | null
  values: Partial<Record<string, Metric>>
  stage: string | null
  fleet: number | null
  formation: number[]
  sorties: number | null
  combatTransitions: number | null
}
export type TaskStat = { command: string; returned: number; failed: number; deferred?: number; timed: number; duration: number }
export type Report = {
  isolated_tasks?: string[]
  observation_retries?: number
  recovery_deferrals?: number
  recovery_restarts?: number
  recovery_pending?: boolean
  worker_resumed?: boolean
  statistics?: TaskStat[]
  state: Status
  detail: string
  last_command: string
  current_task: string
  total: number
  failed: number
  deferred?: number
  passed: boolean | null
  cleanup: boolean | null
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
  game?: GameState | null
  native_settings?: boolean
  hosted: boolean
  id: number
  name: string
  backend: string | null
  config: string | null
  report: Report
  warning: string
  revision: string
  stop_revision?: string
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
export type ProfileStates = Record<string, Pick<Instance,'status'|'currentTask'>>
export type Packet = { view: Overview; mode: Mode; instances: Instance[]; profileStates?: ProfileStates }
export type Field = {
  defaultValue?: Value
  stored?: Value | number | null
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
export type Settings = { priority?: Field | null; failureIsolation?: Field | null; revision: string; live_run?: string; writable: boolean; panels: Panel[] }
export type Bootstrap = { profileView?:number; profileStates?:ProfileStates; revision?:string; profiles?:{id:string;name:string}[]; standalone?: boolean; active?: string; session: string; mode: Mode; labels: string[]; version: number }
