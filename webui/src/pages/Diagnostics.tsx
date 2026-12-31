import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowLeft, FolderOpen, HardDrive, History, RefreshCw, Trash2 } from 'lucide-react'
import type { SetupStore } from '../api/setup'
import { diagnostics, DiagnosticExport } from '../components/DiagnosticExport'
import { RecoveryReplay, type ReplayRun } from '../components/RecoveryReplay'
import { Dialog } from '../components/Dialog'
import { Select } from '../components/Select'
import { Input } from '../components/ui/input'
import { Panel, PanelBody, PanelHeading } from '../components/ui/page'
import '../styles/diagnostics.css'

type Status={
  policy:{days:number;mb:number};bytes:number;count:number;cleanBytes:number;cleanCount:number
  profiles:{id:string;name:string}[];active:string;days:Record<string,string[]>;unavailable:string[]
  revision:string;canOpen:boolean;removed?:number
}

function size(bytes:number){
  if(bytes<1024)return bytes+' B'
  const scale=bytes>=2**30?3:bytes>=2**20?2:1
  return (bytes/1024**scale).toFixed(1)+' '+['B','KB','MB','GB'][scale]
}

export default function Diagnostics({profile,initial}:{profile:SetupStore;initial:string}){
  const [host,setHost]=useState(initial)
  const hosts=profile.directory.hosts
  return <div className="instance-page hardware diagnostics">
    <div className="instance-header">
      <div><h1>日志与诊断</h1><p className="muted">选择要排查的主机。这里的选择不会切换任务或设备。</p></div>
      <Link className="button secondary" to={profile.data.active?'/i/0/settings':'/setup?page=settings'}>
        <ArrowLeft size={16}/>软件设置
      </Link>
    </div>
    <label className="diagnostic-host">运行主机
      <Select aria-label="日志主机" value={host} onChange={e=>setHost(e.target.value)}>
        {hosts.map(h=><option value={h.id} key={h.id} disabled={!h.ready}>{h.name+(h.ready?'':' · 离线')}</option>)}
      </Select>
    </label>
    <HostHistory key={host} host={host}/>
  </div>
}

function HostHistory({host}:{host:string}){
  const [status,setStatus]=useState<Status>()
  const [profile,setProfile]=useState('')
  const [day,setDay]=useState('')
  const [days,setDays]=useState('')
  const [mb,setMb]=useState('')
  const [text,setText]=useState('')
  const [runs,setRuns]=useState<ReplayRun[]>([])
  const [refresh,setRefresh]=useState(0)
  const [error,setError]=useState('')
  const [notice,setNotice]=useState('')
  const [confirm,setConfirm]=useState(false)
  const [pending,setPending]=useState(false)
  useEffect(()=>{
    const controller=new AbortController()
    setError('')
    diagnostics<Status>(host,{action:'status'},AbortSignal.any([controller.signal,AbortSignal.timeout(15000)]))
      .then(data=>{
        setStatus(data)
        setProfile(previous=>data.days[previous]?previous:data.active||'system')
        setDay(previous=>data.days[profile]?.includes(previous)?previous:'')
        setDays(String(data.policy.days))
        setMb(String(data.policy.mb))
      }).catch(e=>{if(!controller.signal.aborted)setError(e.message)})
    return ()=>controller.abort()
  },[host,refresh])
  useEffect(()=>{
    if(!profile)return
    const controller=new AbortController()
    setText('')
    setRuns([])
    diagnostics<{text:string;runs?:ReplayRun[]}>(host,{action:'read',profile,day:day||undefined},AbortSignal.any([controller.signal,AbortSignal.timeout(20000)]))
      .then(data=>{if(!controller.signal.aborted){setText(data.text);setRuns(data.runs||[])}})
      .catch(e=>{if(!controller.signal.aborted)setText(e.message)})
    return ()=>controller.abort()
  },[host,profile,day,status])
  async function run(action:'save'|'open'|'clean'){
    if(!status)return
    setPending(true)
    setNotice('')
    setError('')
    try{
      const result=await diagnostics<Status>(host,{action,
        policy:action==='save'?{days:Number(days),mb:Number(mb)}:undefined,
        revision:action==='clean'?status.revision:undefined})
      if(action==='open')return
      if(!result.days[profile]?.includes(day))setDay('')
      setStatus(result)
      setNotice(action==='clean'?'已清理 '+result.removed+' 份历史文件。':'已保存，下次自动清理时生效。')
    }catch(e){setError((e as Error).message)}
    finally{setPending(false);setConfirm(false)}
  }
  const reload=<button className="icon-button" title="刷新日志" aria-label="刷新日志" disabled={pending}
    onClick={()=>{setNotice('');setRefresh(n=>n+1)}}><RefreshCw size={16}/></button>
  if(!status)return <div className="setup-note" role="status">{error||'正在读取日志目录…'}{error&&reload}</div>
  const valid=Number.isInteger(Number(days))&&Number(days)>=1&&Number(days)<=3650&&
    Number.isInteger(Number(mb))&&Number(mb)>=1&&Number(mb)<=1048576
  const changed=Number(days)!==status.policy.days||Number(mb)!==status.policy.mb
  return <>
    {error&&<div className="setup-note bad" role="alert">{error}</div>}
    {notice&&<div className="setup-note" role="status">{notice}</div>}
    <div className="diagnostic-grid">
      <Panel className="diagnostic-history">
        <PanelHeading title="历史日志" icon={<History size={17}/>} actions={reload}/>
        <PanelBody>
          <div className="diagnostic-fields">
            <label>日志来源<Select aria-label="日志模板" value={profile} onChange={e=>{setProfile(e.target.value);setDay('')}}>
              {status.profiles.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}
              <option value="system">主机与设备</option>
            </Select></label>
            <label>日期<Select aria-label="日志日期" value={day} onChange={e=>setDay(e.target.value)}>
              <option value="">最近记录</option>
              {status.days[profile]?.map(d=><option key={d} value={d}>{d}</option>)}
            </Select></label>
          </div>
          {status.unavailable.includes(profile)&&<p role="alert">已跳过部分记录，可能位于外部运行包目录之外，或文件不完整。</p>}
          {profile!=='system'&&runs.length>0&&<RecoveryReplay key={profile+day+refresh}
            host={host} profile={profile} day={day} runs={runs}/>}
          <pre tabIndex={0} aria-label="日志预览">{text||'正在读取…'}</pre>
          {profile!=='system'&&!status.days[profile]?.length&&<p className="muted">当前模板还没有日志。排查连接和安装问题时，请将日志来源切换到「主机与设备」。</p>}
          <div className="device-actions">
            <DiagnosticExport key={profile+day} host={host} profile={profile} day={day}/>
            {status.canOpen&&<button className="button secondary" disabled={pending} onClick={()=>run('open')}>
              <FolderOpen size={15}/>打开日志目录</button>}
          </div>
          <p className="muted">显示脱敏摘要，每次最多读取 12 份文件的末尾。ZIP 另含主机事件、设备检测结果和版本信息。只下载到本机，分享前请检查内容。</p>
        </PanelBody>
      </Panel>
      <Panel>
        <PanelHeading title="日志保留" icon={<HardDrive size={17}/>}/>
        <PanelBody>
          <div className="diagnostic-size"><strong>{size(status.bytes)}</strong><span> / {size(status.policy.mb*2**20)} · {status.count} 份文件</span></div>
          <progress aria-label="日志空间占用" value={Math.min(status.bytes,status.policy.mb*2**20)} max={status.policy.mb*2**20}/>
          <div className="diagnostic-fields">
            <label>保留天数<Input type="number" min={1} max={3650} value={days} onChange={e=>setDays(e.target.value)}/></label>
            <label>容量上限 (MB)<Input type="number" min={1} max={1048576} value={mb} onChange={e=>setMb(e.target.value)}/></label>
          </div>
          {!valid&&<p role="alert">请填写 1–3650 天和 1–1048576 MB 的整数。</p>}
          <p className="muted">按主机管理，每小时清理过期记录。超出上限时优先删除最旧的文件。当天日志、当前运行记录和外部运行包受保护，实际占用可能超过上限。</p>
          <button className="button secondary" disabled={!valid||!changed||pending} onClick={()=>run('save')}>保存保留设置</button>
          <div className="diagnostic-clean">
            <p>可清理 {size(status.cleanBytes)} · {status.cleanCount} 份历史文件</p>
            <button className="button secondary" disabled={pending||!status.cleanCount} onClick={()=>setConfirm(true)}>
              <Trash2 size={15}/>清理历史日志</button>
          </div>
        </PanelBody>
      </Panel>
    </div>
    {confirm&&<Dialog title="清理历史日志" close={()=>setConfirm(false)} busy={pending} footer={<>
      <button className="button secondary" disabled={pending} onClick={()=>setConfirm(false)}>取消</button>
      <button className="button danger" disabled={pending} onClick={()=>run('clean')}>确认清理</button>
    </>}>
      <p>将永久删除这台主机上所有模板和设备的 {status.cleanCount} 份可清理历史文件，共 {size(status.cleanBytes)}。此操作不受上方筛选条件影响。</p>
      <p className="muted">保留今天的日志、当前运行记录、模板配置和游戏数据。</p>
    </Dialog>}
  </>
}
