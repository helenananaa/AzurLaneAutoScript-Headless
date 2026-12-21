import { Dialog } from './Dialog'
import type { Controls } from './useSchedulerControls'
import { BudgetList } from '../pages/Records'
import type { Mode, Value } from '../api/types'

const display = (v: Value) => (typeof v === 'boolean' ? (v ? '开启' : '关闭') : v)
export function ConfirmOperation({ controls, mode }: { controls: Controls; mode: Mode }) {
  const { busy, intent, stale, confirm, setIntent } = controls
  if (!intent) return null
  const { action, target, changes } = intent
  const label = target.queue
    ? { start: '加入队列', stop: '暂停托管', save: '保存配置' }[action]
    : { start: '启动日用', stop: '请求停止', save: '保存配置' }[action]
  const close = () => setIntent(undefined)
  return (
    <Dialog
      title={label + ' · ' + target.name}
      busy={busy}
      close={close}
      footer={
        <>
          <button className="button" disabled={busy} onClick={close}>
            取消
          </button>
          <button
            className={'button ' + (action === 'stop' ? 'danger' : 'primary')}
            disabled={busy || stale}
            onClick={confirm}
          >
            {busy ? '正在提交…' : '确认' + label}
          </button>
        </>
      }
    >
      {stale && <p className="warning">当前会话或配置已变化，关闭后请重新核对。</p>}
      <p>
        {target.backend} / {target.config} · 日用截止 {target.stop_local || '未设置'}
      </p>
      {mode === 'demo' && <p className="notice">演示操作只影响内存中的模拟实例。</p>}
      {target.queue && action === 'start' && (
        <p>加入 {target.queue.node} 的队列。槽位可用时启动，休眠后会按原生计划自动唤醒。</p>
      )}
      {target.queue && action === 'stop' && <p>暂停后退出队列，取消本次自动唤醒。</p>}
      {action === 'start' && (
        <>
          <p>启动会重启游戏。请确认账号、区服、任务和资源额度正确，设备空闲且没有其他验证进程。</p>
          <h3>启用的任务</h3>
          <p>
            {target.tasks
              .filter((t) => t.enabled)
              .map((t) => t.title + (t.name === 'Hard' ? ' ' + target.stage : ''))
              .join('、')}
          </p>
          <BudgetList data={target} />
        </>
      )}
      {action === 'stop' && <p>当前任务可能继续运行。ALAS 会在任务边界或等待循环中退出，请留意清理回执。</p>}
      {action === 'save' && (
        <>
          <p>将更改写入此实例的持久配置，下次启动生效。</p>
          <dl>
            {changes?.map((c) => (
              <div key={c.path}>
                <dt>{c.path}</dt>
                <dd>
                  {display(intent.before?.[c.path] ?? '—')} → {display(c.value)}
                </dd>
              </div>
            ))}
          </dl>
        </>
      )}
    </Dialog>
  )
}
