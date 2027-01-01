import { useEffect, useRef, useState } from 'react'
import { History, LoaderCircle } from 'lucide-react'
import { diagnostics } from './DiagnosticExport'
import { pages } from './GameStatePanel'
import { Select } from './Select'

export type ReplayRun = {id:string; time:string}
type ReplayEvent = {
  task:number; title?:string; page:string; decision:string; action?:string; detail?:string
  storage?:{storage_scrolls?:number; unverified_storage_scrolls?:number; box_units?:number; gear_units?:number}
  port?:{port_shop_confirmed?:number; port_shop_not_submitted?:number; port_shop_unconfirmed?:number}
  timeline?:{label:string; generation:number; pages:string[]}[]
}
type Replay = {counts:Record<string,number>; events:ReplayEvent[]}
const reasons:Record<string,string> = {
  'defer-local':'已重新核实页面，交给 ALAS 延后',
  'defer-transient':'观测已恢复，交给 ALAS 延后',
  'action-deferred':'当前操作已延后',
  'input-unavailable':'控件当前不可操作',
  'observation-not-ready':'页面尚未就绪',
  'navigation-pending':'页面切换未完成',
  'prerequisite-pending':'前置条件未满足',
  'capability-unavailable':'所需功能暂不可用',
  'result-unproven':'操作结果待核实',
  'native-failure':'ALAS 原生任务失败',
  'effect-unverified':'存在资源操作或结果不明，无法判断能否重试',
  'insufficient-evidence':'缺少证据，无法判断能否恢复',
  'in-flight':'未记录任务结束',
  'unclassified':'未识别的异常，保留原错误',
  'unsafe-frame':'语义帧不完整或设备身份变化',
  'unsafe-surface':'页面或遮挡状态未核实',
  'probe-failed':'未取得完整的恢复观测',
  'generation-regressed':'语义帧序号倒退',
  'waiting':'尚未连续确认页面',
  'stopping':'已收到停止请求',
  'startup-stopped':'游戏启动期间已按请求停止',
  'reward-stopped':'等待奖励页面时已按请求停止，任务未完成',
  'exercise-stopped':'已在演习列表停止，未开启下一场',
  'login-required':'等待官方授权，请在实例管理中使用临时登录',
  'disabled':'自动恢复未启用',
  'mismatch':'恢复决定与记录不一致',
}
const actions:Record<string,string> = {
  disabled:'报错自动关闭', suspended:'本轮自动暂停', stop_all:'停止当前模板',
  'restart-requested':'已请求 ALAS 重启游戏',
}

export function RecoveryReplay({host, profile, day, runs}:{
  host:string; profile:string; day:string; runs:ReplayRun[]
}) {
  const [run,setRun] = useState(runs[0]?.id || '')
  const [result,setResult] = useState<Replay>()
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState('')
  const pending = useRef<AbortController|null>(null)
  useEffect(()=>()=>pending.current?.abort(),[])
  async function replay() {
    if (pending.current) return
    const controller = new AbortController()
    pending.current = controller
    setBusy(true)
    setResult(undefined)
    setError('')
    try {
      const signal = AbortSignal.any([controller.signal,AbortSignal.timeout(30000)])
      const response = await diagnostics<Replay>(host,{action:'replay',profile,day:day||undefined,run},signal)
      if (!controller.signal.aborted) setResult(response)
    } catch (exc) {
      if (!controller.signal.aborted) setError((exc as Error).message)
    } finally {
      pending.current = null
      if (!controller.signal.aborted) setBusy(false)
    }
  }
  const c = result?.counts
  return <section className="recovery-replay" aria-label="离线回放">
    <div className="recovery-choice">
      <label>运行记录
        <Select aria-label="选择运行记录" value={run} disabled={busy} onChange={e=>{
          setRun(e.target.value);setResult(undefined);setError('')
        }}>
          {runs.map((row,i)=><option key={row.id} value={row.id}>{row.time}{!i?' · 最近':''}</option>)}
        </Select>
      </label>
      <button className="button secondary" disabled={busy} onClick={replay}>
        {busy?<LoaderCircle size={15} className="spin"/>:<History size={15}/>}
        {busy?'回放中…':'离线回放'}
      </button>
    </div>
    <p className="muted">按最后写入时间列出最近 30 份记录。回放只读取最近 100 次任务，不连接游戏或重做操作。</p>
    {error && <p role="alert">{error}</p>}
    {result && c && <>
      <div className="recovery-summary" role="status">
        <span>回放 {c.tasks || 0} / {c.total_tasks || 0} 次任务</span>
        <span>解析 {c.parsed_frames || 0} 份语义帧</span>
        <span>复核 {c.replayed_decisions || 0} 次恢复决定</span>
      </div>
      {!!(c.port_shop_scrolls || c.port_shop_confirmed) && <p>
        港口商店
        {!!c.port_shop_scrolls && <> · 滚动后核实商品位置 {c.port_shop_scrolls} 次</>}
        {!!c.port_shop_confirmed && <> · 已核实兑换 {c.port_shop_confirmed} 笔</>}
      </p>}
      {!!c.unverified_port_shop_scrolls && <p role="alert">
        有 {c.unverified_port_shop_scrolls} 次港口商店滚动后未核实商品位置。
      </p>}
      {!!c.port_shop_unconfirmed && <p role="alert">
        有 {c.port_shop_unconfirmed} 笔港口兑换在当时未核实，请核对库存和余额。
      </p>}
      {!!c.errors && <p role="alert">有 {c.errors} 项记录不完整或校验失败，无法完整回放。</p>}
      {!!c.unverified_storage_scrolls && <p role="alert">有 {c.unverified_storage_scrolls} 次仓库滑动结果未核实。</p>}
      {!!c.exceptional_exits && <p role="alert">
        {c.before_task?'调度在进入任务前异常退出。':'本次调度异常退出。'}
        {!!c.exceptional_with_stop && '本次也记录了停止请求，未正常停止。'}
      </p>}
      {!!c.cleanup_failures && <p role="alert">退出时清理失败，请检查日志。</p>}
      {!!c.worker_recoveries && <p role="status">上次在母港待机时中断，本次已核对游戏状态并自动接续。</p>}
      {!!c.without_exit && <p className="muted">
        {c.open_idle?'这份记录停在母港待机。':''}尚无退出记录，当前运行状态请看运行总览。
      </p>}
      {result.events.length>0 ? <ol className="recovery-events" aria-label="异常、延后和中断记录">
        {[...result.events].reverse().map(event=><li key={event.task}>
          <span>#{event.task}</span>
          <div><strong>{event.title || '任务'}</strong>
            {pages[event.page] && <span> · {pages[event.page]}</span>}
            <p>{event.detail || reasons[event.decision] || '未确认恢复条件'}
              {event.action && <b> · {actions[event.action]}</b>}
            </p>
            {!!event.port?.port_shop_not_submitted && <p>港口兑换未提交 {event.port.port_shop_not_submitted} 笔</p>}
            {!!event.port?.port_shop_unconfirmed && <p>本次有 {event.port.port_shop_unconfirmed} 笔兑换结果未核实</p>}
            {!!event.storage?.storage_scrolls && <p>仓库滑动回执 {event.storage.storage_scrolls} 次</p>}
            {!!(event.storage?.box_units || event.storage?.gear_units) && <p>
              仓库操作记录
              {!!event.storage.box_units && <> · 用箱 {event.storage.box_units} 个</>}
              {!!event.storage.gear_units && <> · 拆解 {event.storage.gear_units} 件</>}
              。实际结算请核对游戏。
            </p>}
            {!!event.timeline?.length && <details>
              <summary>查看 {event.timeline.length} 次观测</summary>
              {event.timeline.map((frame,i)=><p key={i}>
                {frame.label} · 第 {frame.generation} 帧 · {frame.pages.map(page=>pages[page]).join(' + ') || '未识别页面'}
              </p>)}
            </details>}
          </div>
        </li>)}
      </ol> : !c.errors && !c.exceptional_exits && !c.cleanup_failures && !c.without_exit &&
        !c.unverified_storage_scrolls && !c.unverified_port_shop_scrolls && !c.port_shop_unconfirmed && <p className="muted">
        {c.tasks?'所选范围内没有异常或延后记录。':'这份记录里还没有任务。'}</p>}
    </>}
  </section>
}
