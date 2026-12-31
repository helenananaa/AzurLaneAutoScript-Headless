import { useState } from 'react'
import { Activity, ChartNoAxesColumn, CircleDot, Radio, Timer } from 'lucide-react'
import type { GameState, Overview } from '../api/types'
import { resourceKeys, resourceLabels, useCards, type ResourceKey } from '../app/monitorPreferences'
import { commandTitle, outcomeCounts, statusLabel } from '../api/session'

export const pages: Record<string, string> = {
  loading: '载入中', login: '游戏登录', dialog: '提示窗口', result: '战斗结算', combat: '战斗中',
  formation: '舰队选择', prepare: '出击准备', dock: '船坞', research: '科研', commission: '委托',
  shipyard: '开发船坞', research_menu: '科研菜单', meta_sync: 'META 同步', return_summary: '回归手册',
  build: '建造', shop: '商店', dorm: '后宅', guild: '大舰队', academy: '学院', tactical: '战术课堂',
  missions: '任务', battle_pass: '世界巡游', game_room: '游戏屋', exercise: '演习', storage: '仓库', opsi: '大世界', map: '关卡地图', campaign: '出击',
  home: '游戏主页', daily: '每日挑战', event: '活动', mail: '邮件', meta: 'META', cat: '指挥喵',
}
const number = new Intl.NumberFormat('zh-CN')
export function moment(at: number) {
  return new Date(at * 1000).toLocaleTimeString('zh-CN', { hour12: false })
}

export function resource(game: GameState | undefined | null, key: ResourceKey) {
  const value = game?.values[key]
  const max = game?.values[key + 'Max']
  const current = value?.current && game?.live
  return {
    value: value ? number.format(value.value) + (key === 'dock' && max && value.at === max.at ? ' / ' + number.format(max.value) : '') : '暂无数据',
    detail: value ? (current ? '当前' : '上次') + ' · ' + moment(value.at) : '等待游戏状态',
    time: value ? new Date(value.at * 1000).toLocaleString('zh-CN') : undefined,
    current,
  }
}

function countdown(game: GameState | null | undefined, name: string, now: string) {
  const point = game?.values[name]
  if (!point) return null
  const remaining = Math.max(0, point.value - Math.max(0, Math.floor(+new Date(now) / 1000 - point.at)))
  if (!remaining) return '倒计时已到，等待复查'
  return [Math.floor(remaining/3600), Math.floor(remaining%3600/60), remaining%60].map(n => String(n).padStart(2,'0')).join(':')
}

export function GameStatePanel({ data }: { data: Overview }) {
  const { game, report } = data
  const selected = useCards()
  const extra = resourceKeys.filter(key => !selected.includes(key))
  const live = game?.live
  const formed = game?.formation?.length === 3 ? game.formation.slice(0,2).filter(Boolean).map(v => v + ' 队').join('、') : ''
  const submarine = game?.formation?.[2]
  const values = game?.values
  const rows = [
    ['游戏页面', game?.page && pages[game.page]],
    ['关卡', game?.stage],
    ['地图舰队', game?.fleet ? '第 ' + game.fleet + ' 舰队' : null],
    ['出击编队', formed + (submarine ? ' · 潜艇 ' + submarine + ' 队' : '') || null],
    ['已确认出击', game?.sorties != null ? game.sorties + ' 次' : null],
    ['进入战斗', game?.combatTransitions != null ? game.combatTransitions + ' 次' : null],
    ['状态序号', game?.generation?.toLocaleString('zh-CN')],
    ['运行模式', 'ANGLE NULL'],
  ]
  const progress = [
    { title: '委托', name: 'commissionTime', count: values?.commissions, helper: '最早到期' },
    { title: '科研', name: 'researchTime', count: values?.researchSlots, helper: '队首剩余' },
  ]
  return <div className="game-facts">
    <header><h3><Activity size={17}/>游戏状态</h3>
      <span className={'feed-badge' + (live ? ' active' : '')}><CircleDot size={13}/>
        {live ? '持续更新' : game?.source === 'check' ? '上次检测' : game ? '上次观测' : '等待数据'}
      </span>
    </header>
    {!game ? <div className="observation-empty">
      <Radio size={36} strokeWidth={1.5} />
      <strong>暂无数据</strong>
      <p>{['starting', 'running', 'stopping'].includes(report.state)
        ? '正在等待 ALAS 读到游戏页面。进入游戏后，资源和进度会自动更新。'
        : '启动调度器后，ALAS 会在这里显示游戏页面、资源和任务进度。'}</p>
      <span>调度器 · {statusLabel[report.state]}</span>
    </div> : <>
    <p className="muted">{(live ? '最近更新 ' : '以下为历史数据 · ') + new Date(game.at * 1000).toLocaleString('zh-CN')}</p>
    <dl>{rows.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value ?? '—'}</dd></div>)}</dl>
    <h4>委托与科研</h4>
    <div className="progress-list">{progress.map(({title, count, helper, name}) =>
      <div key={name} className={count && live ? 'has-reading' : undefined}><Timer size={17}/><div><strong>{title}</strong>
        <small>{count ? '观测到 ' + count.value + ' 项 · ' + moment(count.at) : '等待对应页面'}</small></div>
        <div><strong>{live ? countdown(game, name, data.read_at) ?? '—' : '—'}</strong>
          <small>{helper}</small></div></div>)}
    </div>
    {extra.length > 0 && <>
    <h4>其他资源与容量</h4>
    <div className="balance-list">{extra.map(key => {
      const metric = resource(game, key)
      return <div key={key}><span>{resourceLabels[key]}</span><strong>{metric.time ? metric.value : '—'}</strong>
        <small title={metric.time}>{metric.time ? metric.detail : '等待对应页面'}</small></div>
    })}</div>
    </>}
    <p className="muted">{game.source === 'check'
      ? '来自最近一次连接检测。启动调度后将跟随 ALAS 更新。'
      : '仅统计本次调度观测到的出击和战斗切换。倒计时按客户端最近显示的剩余时间估算。'}</p>
    <p className="muted">调度器 · {statusLabel[report.state]}{report.current_task && ' · ' + commandTitle(data, report.current_task)}</p>
    </>}
  </div>
}

export function RunStatistics({ data }: { data: Overview }) {
  const [sort, setSort] = useState<'returned' | 'deferred' | 'failed' | 'duration'>('duration')
  const r = data.report
  const counts = outcomeCounts(r)
  const rows = (r.statistics ?? []).map(row => ({...row, ...outcomeCounts(row)})).sort((a,b) => b[sort]-a[sort])
  const total = rows.reduce((n, item) => n + item.duration, 0)
  return <div className="game-facts run-statistics">
    <header><h3><ChartNoAxesColumn size={17}/>运行统计</h3><span className="muted">{statusLabel[r.state]}</span></header>
    <p className="muted">按当前或最近一次调度的已结束调用汇总。正常返回包括无需执行的情况。</p>
    <dl><div><dt>原生调用</dt><dd>{r.total}</dd></div>
      <div><dt>已延后</dt><dd>{r.deferred == null ? '—' : counts.deferred}</dd></div>
      <div><dt>未成功</dt><dd>{counts.failed}</dd></div>
      <div><dt>已记录耗时</dt><dd>{total ? total.toFixed(1) + ' 秒' : '暂无数据'}</dd></div>
      <div><dt>命令种类</dt><dd>{rows.length || '暂无数据'}</dd></div></dl>
    {rows.length ? <div className="stats-list">
      <div><span>命令</span>{(['returned','deferred','failed','duration'] as const).map((key,i) =>
        <button type="button" key={key} aria-pressed={sort === key} onClick={() => setSort(key)}>
          {['已返回','已延后','未成功','耗时'][i]}{sort === key && ' ↓'}</button>)}</div>
      {rows.map(row => <div key={row.command}>
        <span title={row.command}>{commandTitle(data, row.command)}<i style={{width: total ? row.duration * 100 / total + '%' : 0}}/></span>
        <span>{row.returned}</span><span>{r.deferred == null ? '—' : row.deferred}</span>
        <span>{row.failed}</span><span>{row.timed ? row.duration.toFixed(1) + 's' : '—'}</span>
      </div>)}
    </div> : <p className="empty">暂无已结束的原生调用</p>}
  </div>
}
