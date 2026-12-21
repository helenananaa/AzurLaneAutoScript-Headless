/* Adapted wess09/AzurPilot frontend/src/components/ResourceCards.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-20 */
import { Activity, CheckCheck, Clock3, TriangleAlert } from 'lucide-react'
import type { Overview } from '../api/types'
import { statusLabel } from '../api/session'

// Keep the resource-card slots backed by scheduler facts. No rendered game or OCR values.
export function ResourceCards({ data }: { data: Overview }) {
  const r = data.report
  const live = ['starting', 'running', 'stopping'].includes(r.state)
  const name = r.current_task || r.last_command
  const task = data.tasks.find((t) => t.name.toLowerCase() === name.replaceAll('_', '').toLowerCase())
  const current = live && !!r.current_task
  const entries = [
    {
      label: current ? '当前任务' : '最近命令',
      value: task?.title || name || statusLabel[r.state],
      foot: task?.name || r.detail,
      icon: Activity,
    },
    { label: '原生调用', value: String(r.total), foot: live ? '本次运行' : '上次记录', icon: CheckCheck },
    {
      label: '未成功',
      value: String(r.failed),
      foot: r.failed ? '查看运行记录' : '按任务收据统计',
      icon: TriangleAlert,
    },
    {
      label: live && r.stop_at ? '本次截止' : '日用截止',
      value: (live && r.stop_at ? r.stop_at.slice(-5) : data.stop_local) || '—',
      foot: live && r.stop_at ? '日用 ' + (data.stop_local || '未设置') : '主机本地时间',
      icon: Clock3,
    },
  ]
  return (
    <div className="resource-grid">
      {entries.map((entry, index) => (
        <section className={'resource-card resource-' + index} key={entry.label}>
          <div className="resource-card-body">
            <div className="resource-heading">
              <span>{entry.label}</span>
              <div className="resource-image-wrap">
                <entry.icon size={17} />
              </div>
            </div>
            <strong className="resource-value" title={entry.value}>
              {entry.value}
            </strong>
            <div className="resource-foot" title={entry.foot}>
              {entry.foot}
            </div>
          </div>
        </section>
      ))}
    </div>
  )
}
