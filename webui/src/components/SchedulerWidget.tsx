/* Adapted wess09/AzurPilot frontend/src/components/SchedulerWidget.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-20 */
import { CalendarClock, Play, Square, LockKeyhole } from 'lucide-react'
import type { Controls } from './useSchedulerControls'
import type { Mode, Overview } from '../api/types'
import { statusLabel } from '../api/session'

const modeNames = { resident: '常驻', elastic: '弹性', queued: '轮换' }

function Capacity({ queue }: { queue: NonNullable<Overview['queue']> }) {
  const time = queue.wake_at && new Date(queue.wake_at * 1000).toLocaleString('zh-CN', {
    month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
  })
  const hint = queue.position ? '排队第 ' + queue.position + ' 位'
    : time ? time + ' 唤醒'
    : queue.successor ? '交接给 ' + queue.successor
    : queue.phase === 'idle' ? '等待原生任务'
    : '优先级 ' + queue.priority
  return (
    <div className="node-capacity" aria-label="节点容量">
      <div><strong>{queue.node}</strong><span>槽位 {queue.used}/{queue.slots}</span></div>
      <div><span>{modeNames[queue.mode]}</span><span>{hint}</span></div>
    </div>
  )
}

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
  return (
    <section className="scheduler-widget" data-state={state} aria-label="调度器">
      <div className="scheduler-widget-heading">
        <div>
          <CalendarClock size={18} strokeWidth={1.8} />
          <span>调度器</span>
        </div>
        <span className={'status ' + state}>{statusLabel[state]}</span>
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
      {data.queue && <Capacity queue={data.queue} />}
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
          : data.queue
            ? state === 'stopping' ? '等待交接' : isRunning ? '暂停托管' : '加入队列'
          : state === 'starting'
            ? '正在启动'
            : state === 'stopping'
              ? '等待退出'
              : isRunning
                ? '请求停止'
                : '启动日用'}
      </button>
      {['error', 'unknown', 'foreign', 'failed'].includes(state) && (
        <div className="warning">{data.report.detail}</div>
      )}
      {data.warning && mode !== 'demo' && <div className="warning">{data.warning}</div>}
    </section>
  )
}
