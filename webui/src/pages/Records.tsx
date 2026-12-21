import { Clock3, Gauge, History, HardDrive, ShieldCheck } from 'lucide-react'
import type { Overview } from '../api/types'
import { statusLabel } from '../api/session'

function truth(value: boolean | null) {
  return value === null ? '未确认' : value ? '是' : '否'
}

export function Details({ data }: { data: Overview }) {
  const r = data.report
  const rows = [
    ['实例', data.name],
    ['后端', data.backend],
    ['持久配置', data.config],
    ['调度状态', statusLabel[r.state]],
    ['最近原生命令', r.last_command],
    ['困难关卡', data.stage],
    ['日用截止', data.stop_local],
    ['收据截止', r.stop_at],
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
      <p className="muted">调度收据在任务边界更新。当前页面不读取游戏画面。</p>
    </div>
  )
}
export function Records({ data }: { data: Overview }) {
  const r = data.report
  return (
    <section className="page-card">
      <div className="page-title">
        <History size={21} />
        <h2>运行记录</h2>
        <span className="count">{r.total} 次调用</span>
      </div>
      <p className="muted">
        {r.detail} · 未成功 {r.failed} 次{r.stop_at ? ' · 收据截止 ' + r.stop_at : ''}
      </p>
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
      <p className="muted">显示最近一次运行的最后 100 次调用。正常返回也可能表示本轮无需操作。</p>
    </section>
  )
}
export function BudgetList({ data }: { data: Overview }) {
  const titles: Record<string, string> = {
    min_farming_ap: '最低行动力',
    hazard_battle_starts: '练级出战',
    beacon_battles: '信标战斗',
    meowfficer_cycles: '指挥喵循环',
    daily_purchases: '独立购买任务数',
  }
  return (
    <>
      {Object.keys(data.limits).length > 0 && (
        <>
          <h3>大世界专项限制</h3>
          <dl className="budget">
            {Object.entries(data.limits).map(([name, value]) => (
              <div key={name}>
                <dt>{titles[name] || name}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        </>
      )}
      {!!data.limits.daily_purchases && (
        <p className="warning">
          日用包包含单独的购买授权，请从原日用入口核对。控制台不会启动带购买额度的调度。
        </p>
      )}
      <h3>每个原生任务的动作额度</h3>
      <dl className="budget">
        {data.budgets.map((record) => {
          const [name, value] = record.split('=')
          return (
            <div key={record}>
              <dt>{name?.replace(/^ALAS_SEMANTIC_/, '').replace(/_BUDGET$/, '')}</dt>
              <dd className={value === '0' ? 'muted' : ''}>{value}</dd>
            </div>
          )
        })}
      </dl>
      {!data.budgets.length && <p className="empty">暂无额度记录</p>}
    </>
  )
}
export function Budgets({ data }: { data: Overview }) {
  return (
    <section className="page-card">
      <div className="page-title">
        <Gauge size={21} />
        <h2>运行额度</h2>
        <span className="count">
          <ShieldCheck size={14} />
          只读
        </span>
      </div>
      <p className="muted">来自日用运行包。显示授权上限，实际消耗由原调度器记录。</p>
      <BudgetList data={data} />
    </section>
  )
}
