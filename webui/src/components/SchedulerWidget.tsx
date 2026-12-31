/* Adapted wess09/AzurPilot frontend/src/components/SchedulerWidget.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-22 */
import { CalendarClock, Play, Square, LockKeyhole } from 'lucide-react'
import { Link } from 'react-router-dom'
import type { Controls } from './useSchedulerControls'
import type { Mode, Overview } from '../api/types'
import { commandTitle, outcomeCounts, statusLabel } from '../api/session'
import { useDesktop } from '../pages/InstanceSetup'
import { DiagnosticExport } from './DiagnosticExport'

export function SchedulerWidget({
  controls,
  data,
  mode,
}: {
  controls: Controls
  data: Overview
  mode: Mode
}) {
  const { disabled, busy, isRunning, running, pending, waiting, toggleScheduler } = controls
  const state = data.report.state
  const counts = outcomeCounts(data.report)
  const recovery = [
    data.report.worker_resumed && '进程已自动接续',
    data.report.observation_retries && `重读页面 ${data.report.observation_retries} 次`,
    data.report.recovery_deferrals && `核实页面后延后 ${data.report.recovery_deferrals} 次`,
    data.report.recovery_restarts && `已请求重启游戏 ${data.report.recovery_restarts} 次`,
    data.report.isolated_tasks?.length && `已隔离 ${data.report.isolated_tasks.length} 项任务`,
  ].filter(Boolean).join(' · ')
  const desktop=useDesktop()
  const failed=['error','unknown','foreign','failed'].includes(state)
  return (
    <section className="scheduler-widget" data-apu-component="scheduler" data-state={state} aria-label="调度器">
      <div className="scheduler-widget-heading">
        <div>
          <CalendarClock size={18} strokeWidth={1.8} />
          <span>调度器</span>
        </div>
        <span className={'status ' + state}>{controls.settings.offline?'主机离线':data.report.recovery_pending?'等待接续':statusLabel[state]}</span>
      </div>
      <div className="scheduler-stats" data-apu-part="counts">
        <div className="running">
          <strong>{running}</strong>
          <span>运行中</span>
        </div>
        <div className="pending">
          <strong>{pending}</strong>
          <span>已到期</span>
        </div>
        <div className="waiting">
          <strong>{waiting}</strong>
          <span>已排期</span>
        </div>
      </div>
      <button
        type="button"
        className={'button scheduler-toggle ' + (isRunning ? 'danger' : 'primary')}
        onClick={toggleScheduler}
        disabled={disabled}
        title={mode === 'readonly' ? '服务为只读，启停操作不可用' : data.warning || data.report.detail}
      >
        {mode === 'readonly' ? (
          <LockKeyhole size={14} />
        ) : isRunning ? (
          <Square size={11} fill="currentColor" strokeWidth={0} />
        ) : (
          <Play size={14} />
        )}
        {busy
          ? '正在提交…'
          : data.hosted
            ? isRunning ? '暂停托管' : '恢复托管'
          : state === 'starting'
            ? '正在启动'
            : state === 'stopping'
              ? '等待退出'
              : isRunning
                ? '停止'
                : '启动'}
      </button>
      {recovery && <div className="scheduler-recovery" role="status">{recovery}</div>}
      {failed && (
        <div className="warning">
          {state === 'failed' && data.report.last_command && data.report.failed > 0 &&
            <strong>最后调用 {commandTitle(data, data.report.last_command)} · </strong>}
          {data.report.detail}
          {state === 'failed' && data.report.history.length > 0 &&
            <Link to={`/i/${data.id}/overview?tab=details`}>查看详情</Link>}
          {desktop&&<DiagnosticExport compact host={desktop.hostId} profile={desktop.data.active}/>}
        </div>
      )}
      {!failed && data.report.failed > 0 && <div className={counts.failed ? 'warning' : 'scheduler-deferred'}>
        {state === 'stopped' ? '上次调度' : '本次调度'}
        {counts.deferred > 0 && `有 ${counts.deferred} 次任务已延后`}
        {counts.failed > 0 && `${counts.deferred ? '，另有' : '有'} ${counts.failed} 次任务未成功`}。
        <Link to={`/i/${data.id}/overview?tab=details`}>查看详情</Link>
        {desktop && <DiagnosticExport compact host={desktop.hostId} profile={desktop.data.active}/>}
      </div>}
      {data.warning && mode !== 'demo' && <div className="warning">{data.warning}</div>}
    </section>
  )
}
