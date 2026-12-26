/* Adapted wess09/AzurPilot frontend/src/components/SchedulerWidget.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-22 */
import { CalendarClock, Play, Square, LockKeyhole } from 'lucide-react'
import type { Controls } from './useSchedulerControls'
import type { Mode, Overview } from '../api/types'
import { statusLabel } from '../api/session'
import { useDesktop } from '../pages/InstanceSetup'
import { DiagnosticExport } from './DiagnosticExport'

export function SchedulerWidget({
  controls,
  data,
  mode,
  taskCenter,
}: {
  controls: Controls
  data: Overview
  taskCenter?: boolean
  mode: Mode
}) {
  const { disabled, busy, isRunning, running, pending, waiting, toggleScheduler } = controls
  const state = data.report.state
  const desktop=useDesktop()
  const failed=['error','unknown','foreign','failed'].includes(state)
  return (
    <section className="scheduler-widget" data-apu-component="scheduler" data-state={state} aria-label="调度器">
      <div className="scheduler-widget-heading">
        <div>
          <CalendarClock size={18} strokeWidth={1.8} />
          <span>调度器</span>
        </div>
        <span className={'status ' + state}>{controls.settings.offline?'主机离线':statusLabel[state]}</span>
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
                ? '请求停止'
                : taskCenter ? '启动调度' : '启动日用'}
      </button>
      {failed && (
        <div className="warning">{data.report.detail}
          {desktop&&<DiagnosticExport compact host={desktop.hostId} profile={desktop.data.active}/>}
        </div>
      )}
      {!failed&&desktop&&data.report.failed>0&&<div className="warning">
        本次运行有 {data.report.failed} 项未成功。<DiagnosticExport compact host={desktop.hostId} profile={desktop.data.active}/>
      </div>}
      {data.warning && mode !== 'demo' && <div className="warning">{data.warning}</div>}
    </section>
  )
}
