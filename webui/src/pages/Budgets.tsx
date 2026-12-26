import { Gauge, ShieldCheck } from 'lucide-react'
import type { Overview } from '../api/types'

export function BudgetList({ data }: { data: Overview }) {
  if (data.native_settings) return <p className="notice">出击、资源使用、购买与停止条件由 ALAS 任务设置决定。Headless 记录操作结果，不另设额度。</p>
  const titles: Record<string, string> = {
    min_farming_ap: '最低行动力',
    hazard_battle_starts: '练级出战',
    beacon_battles: '信标战斗',
    meowfficer_cycles: '指挥喵循环',
    daily_purchases: '购买任务数',
    abyssal_cycles: '深渊海域轮次', abyssal_loggers: '深渊坐标', stronghold_cycles: '塞壬要塞轮次',
    month_boss_cycles: '月度 Boss 轮次', obscure_cycles: '隐秘海域轮次',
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
      {!data.native_settings && <p className="muted">演示运行包中的动作额度。</p>}
      <BudgetList data={data} />
    </section>
  )
}
