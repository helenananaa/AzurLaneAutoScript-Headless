import { Clock3, History, HardDrive } from 'lucide-react'
import type { Overview } from '../api/types'
import { statusLabel } from '../api/session'

function truth(value: boolean | null) {
  return value === null ? '未确认' : value ? '是' : '否'
}

export function InstanceDetails({ data }: { data: Overview }) {
  const r = data.report
  const rows = [
    ['实例', data.name],
    ['后端', data.backend],
    ['持久配置', data.config],
    ['调度状态', statusLabel[r.state]],
    ['最近原生命令', r.last_command],
    ['原生调用', String(r.total)],
    ['未成功', String(r.failed)],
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
      <p className="muted">显示当前或最近一次调度的最后 100 次调用。正常返回也可能表示本轮无需操作。</p>
      <div className="history-list">
        {[...r.history].reverse().map((row, i) => {
          const parts = row.split(' · ')
          const first = parts[0] ?? ''
          const [time, command] = first.includes('  ') ? first.split('  ') : ['', first]
          return (
            <div key={i} className="record">
              <Clock3 size={16} />
              <time>{time || '—'}</time>
              <strong>{command}</strong>
              <span className={'outcome ' + (parts[1] === '未成功' ? 'failed' : '')}>{parts[1]}</span>
              <span>{parts.slice(2).join(' · ')}</span>
            </div>
          )
        })}
      </div>
      {!r.history.length && <div className="empty">暂无调用记录</div>}
    </div>
  )
}
