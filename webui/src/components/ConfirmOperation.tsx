import { Dialog } from './Dialog'
import { useDesktop } from '../pages/InstanceSetup'
import type { Controls } from './useSchedulerControls'
import { BudgetList } from '../pages/Budgets'
import type { Mode } from '../api/types'

export function ConfirmOperation({ controls, mode }: { controls: Controls; mode: Mode }) {
  const { busy, intent, stale, confirm, setIntent } = controls
  const desktop = useDesktop()?.data
  const connection = desktop?.connection
  const machine = desktop?.machines.find(item=>item.id===connection?.device)
  const game = connection?.package==='com.YoStarEN.AzurLane' ? '美服 EN' : '国服官服'
  if (!intent) return null
  const { action, target } = intent
  const label = target.hosted
    ? { start: '恢复托管', stop: '暂停托管' }[action]
    : { start: '启动日用', stop: '请求停止' }[action]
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
      {connection?.serial ? <p className="operation-device">
        <strong>{desktop?.remoteName || '本机'} · {machine?.name || connection.serial}</strong>
        <span>{[game,connection.loginServer,connection.serial!==machine?.name && connection.serial].filter(Boolean).join(' · ')}</span>
      </p> : <p>{target.backend} / {target.config}</p>}
      {mode === 'demo' && <p className="notice">演示操作只影响内存中的模拟实例。</p>}
      {target.hosted && action === 'start' && (
        <p>将恢复请求交给 AutoScriptCore，实际启动时间由宿主决定。</p>
      )}
      {target.hosted && action === 'stop' && <p>由 AutoScriptCore 暂停托管，等待当前任务安全退出。</p>}
      {action === 'start' && (
        <>
          <p>启动时会重启游戏。请核对所选设备和游戏账号。</p>
          {target.native_settings && <p className="notice">已启用的任务会按 ALAS 设置自动购买，商品、数量和货币以任务配置为准。</p>}
          <h3>启用的任务</h3>
          <p>
            {target.tasks
              .filter((t) => t.enabled)
              .map((t) => t.title + (t.name === 'Hard' ? ' ' + target.stage : ''))
              .join('、')}
          </p>
          {!target.native_settings && <BudgetList data={target} />}
        </>
      )}
      {action === 'stop' && <p>当前任务可能继续运行。ALAS 会在任务边界或等待循环中退出，请留意清理回执。</p>}
    </Dialog>
  )
}
