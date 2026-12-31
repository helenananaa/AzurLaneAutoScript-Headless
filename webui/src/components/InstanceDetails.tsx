import { Clock3, History, HardDrive } from 'lucide-react'
import type { Overview } from '../api/types'
import { commandTitle, outcomeCounts, statusLabel } from '../api/session'

function truth(value: boolean | null) {
  return value === null ? '未确认' : value ? '是' : '否'
}

export function InstanceDetails({ data }: { data: Overview }) {
  const r = data.report
  const counts = outcomeCounts(r)
  const rows = [
    ['实例', data.name],
    ['后端', data.backend],
    ['持久配置', data.config],
    ['调度状态', statusLabel[r.state]],
    ['最近原生命令', r.last_command],
    ['原生调用', String(r.total)],
    ['已延后', r.deferred == null ? '—' : String(counts.deferred)],
    ['未成功', String(counts.failed)],
    ['困难关卡', data.stage],
    ['停止原因', r.stop_reason],
    ['通过检查', truth(r.passed)],
    ['清理完成', truth(r.cleanup)],
  ]
  return (
    <div className="details">
      <h3>
        <HardDrive size={18} />
        实例信息
      </h3>
      <dl>
        {rows.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value || '—'}</dd>
          </div>
        ))}
      </dl>
      <h3><History size={18} />最近调用</h3>
      <p className="muted">显示最近 100 次调用。正常返回可能表示本轮无需操作。延后时间取自当次排期，最新排期请看任务列表。</p>
      <div className="history-list">
        {[...r.history].reverse().map((row, i) => {
          const parts = row.split(' · ')
          const first = parts[0] ?? ''
          const [time, command] = first.includes('  ') ? first.split('  ') : ['', first]
          // Optional recovery notes precede the duration and the recorded schedule.
          const notes = parts.slice(2)
          const deferred = parts[1] === '未成功' && /延后至 \d{2}-\d{2} \d{2}:\d{2}$/.test(notes.at(-1) ?? '')
          const schedule = deferred ? notes.pop() : ''
          const duration = /^\d+(?:\.\d+)?s$/.test(notes.at(-1) ?? '') ? notes.pop() : ''
          const detail = [schedule, ...notes].filter(Boolean).join(' · ')
          const outcome = deferred ? '已延后' : parts[1]
          const tone = deferred || outcome === '未结束' || outcome === '等待授权' ? 'pending'
            : outcome === '未成功' || outcome?.startsWith('报错') ? 'failed'
            : outcome === '已返回' ? 'returned' : ''
          return (
            <div key={i} className="record">
              <Clock3 size={16} />
              <time>{time || '—'}</time>
              <strong title={command}>{commandTitle(data, command || '')}{detail && <small>{detail}</small>}</strong>
              <span className={'outcome ' + tone}>{outcome}</span>
              <span>{duration}</span>
            </div>
          )
        })}
      </div>
      {!r.history.length && <div className="empty">暂无调用记录</div>}
    </div>
  )
}
