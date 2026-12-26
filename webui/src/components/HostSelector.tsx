import { useCallback, useEffect, useRef, useState } from 'react'
import { Check, ChevronRight, CircleAlert, KeyRound, Laptop, LoaderCircle, Plus, Server, Unplug } from 'lucide-react'
import { hostUrl, remoteId, request } from '../api/client'
import type { Bootstrap } from '../api/types'
import type { Setup } from '../api/setup'
import { Dialog } from './Dialog'
import { Input } from './ui/input'
import { Select } from './Select'
import { Switch } from './task-ui/switch'
import { DiagnosticExport } from './DiagnosticExport'

type Spec = {
  name:string; kind:'wsl'|'ssh'; address:string; user:string; port:number; service:number
  auth:'agent'|'key'|'password'; fingerprint:string
}
type Info = {
  managed?:boolean; controlPort?:number; arch:string; memory:number; free:number; cpus:number; containers:number
  canKvm?:boolean; canRedroid?:boolean; kvmDevice?:boolean; binderPackage?:string; kvm:boolean; binder:boolean; engine:boolean; mounted:boolean; installed:boolean
  python3:boolean; adb:boolean; alas:boolean; admin:boolean; apt:boolean; observer:boolean; image:boolean; translated:boolean
}
type Host = Spec & {id:string; ready?:boolean; connected:boolean; info?:Info; adbPort?:number;serial?:string;status?:string;maintaining?:boolean}
type Job = {
  id:string; action:string; target:string; started?:number; success:boolean; busy:boolean; message:string
  keyId?:string; filename?:string; fingerprint?:string
}
type Book = {
  hosts:Host[]; tunnels?:Host[]; distros:string[]; windows:boolean; job?:Job
  media:{observer:boolean;image:boolean;enImage:boolean}
}
const blank:Spec = {kind:'ssh',address:'',port:22,user:'',name:'',auth:'agent',service:25557,fingerprint:''}
const gb=(mb:number)=>(mb/1024).toFixed(1)+' GB'
const local=<T,>(path:string,session?:string,body?:object)=>request<T>(path,undefined,session,body,true)

export function HostSelector({busy,recover,viewHost=remoteId,onView}:{
  busy:boolean;recover?:()=>void;viewHost?:string;onView?:(id:string,reconnected:boolean)=>void
}) {
  function go(id:string,reconnected=false) {
    if(onView){close();onView(id,reconnected);return}
    // Recovery dialogs outside the device page have no device store to switch.
    location.assign(hostUrl(remoteId,location.hash.startsWith('#/setup')?'/setup?page=devices':'/i/0/device',id))
  }
  const [book,setBook]=useState<Book>()
  const [selected,setSelected]=useState<string>()
  const [spec,setSpec]=useState<Spec>(blank)
  const [localRun,setLocalRun]=useState(true)
  const [adbPort,setAdbPort]=useState(5555)
  const [password,setPassword]=useState('')
  const [file,setFile]=useState<{id:string;name:string}>()
  const [error,setError]=useState('')
  const [job,setJob]=useState<Job>()
  const background=useRef(false)
  const [working,setWorking]=useState(false)
  const [kvm,setKvm]=useState(false)
  const [image,setImage]=useState(false)
  const [translated,setTranslated]=useState(false)
  const [observer,setObserver]=useState(true)
  const [forget,setForget]=useState(false)
  const current=book?.hosts.find(h=>h.id===viewHost)
  const entries=[...(book?.tunnels??[]),...(book?.hosts??[])]
  const host=entries.find(h=>h.id===selected)
  const info=host?.info
  const windows=book?.windows
  const refresh=useCallback(async()=>{
    const data=await local<Book>('hosts')
    setBook(data)
    return data
  },[])
  const recovering=!!recover
  useEffect(()=>{
    let closed=false
    let timer:number|undefined
    async function scan(){
      try {
        const state=await refresh()
        if(closed)return
        setJob(state.job)
        if(state.job?.busy || state.tunnels?.length)timer=window.setTimeout(scan,state.job?.busy?800:5000)
      }catch(e){
        if(closed)return
        // The desktop may still be restarting when the live channel closes.
        // Only retry the local read. Credentials and commands always require a new click.
        if(recovering && (e instanceof TypeError || e instanceof DOMException)){
          timer=window.setTimeout(scan,1800)
        }else setError((e as Error).message)
      }
    }
    void scan()
    return ()=>{closed=true;window.clearTimeout(timer)}
  },[refresh,recovering,book?.tunnels?.length])
  const locked=working || !!job?.busy
  const inProgress=locked && job?.action==='deploy'
  const localWsl=localRun&&spec.kind==='wsl'
  const port=localRun?adbPort:spec.service
  const invalid=!spec.address.trim() || (!localWsl&&(!spec.name.trim() || !Number.isInteger(port) ||
    port>65535 || port<1024 || port===5037)) || (spec.kind==='ssh'&&(!spec.user.trim() || !spec.port || spec.port>65535))
  const credentials=spec.kind==='ssh' && !!spec.fingerprint
  const readyToConnect=!invalid && (!credentials || ((spec.auth!=='key'||!!file) && (spec.auth!=='password'||!!password)))
  const update=(data:Partial<Spec>)=>setSpec(old=>({...old,...data}))
  const close=()=>{background.current=true;setSelected(undefined);setPassword('');setError('');setForget(false);setFile(undefined)}
  async function run(action:string,id?:string){
    if(locked) return
    background.current=false
    setWorking(true);setError('');setJob(undefined)
    try{
      const boot=await local<Bootstrap>('bootstrap')
      let command:object={action,id}
      if(action==='inventory'){
        const setup=await local<Setup>('setup')
        const receipt=await local<Job>('setup',boot.session,{action:'inventory',distro:spec.address,revision:setup.revision})
        for(;;){
          const state=await local<Setup>('setup')
          if(state.job?.id!==receipt.id)throw Error('设备信息已变化，请重试。')
          if(!state.job.busy){
            if(!state.job.success)throw Error(state.job.message)
            if(!background.current)go('',true)
            return
          }
          await new Promise(r=>setTimeout(r,450))
        }
      }
      if(action==='connect'||action==='tunnel') {
        command={action,id,target:id?undefined:spec,keyId:file?.id,password:password||undefined,
          adbPort:action==='tunnel'&&!id?adbPort:undefined}
        setPassword('')
      }
      if(action==='fingerprint')command={action,target:spec}
      if(action==='deploy')command={action,id,kvm,image,translated,observer:observer && !!book?.media.observer}
      const receipt=await local<Job>('hosts',boot.session,command)
      for(;;) {
        const next=await refresh()
        const result=next.job
        if(!result||result.id!==receipt.id)throw Error('主机状态已由其他页面更新，请重试。')
        setJob(result)
        if(!result.busy){
          if(!result.success)throw Error(result.message)
          if(['connect','start','deploy','update','forget','disconnect'].includes(action))
            window.dispatchEvent(new Event('alas-hosts-changed'))
          if(background.current)break
          if(result.fingerprint)update({fingerprint:result.fingerprint})
          if(result.keyId)setFile({id:result.keyId,name:result.filename||'SSH 私钥'})
          if(action==='tunnel'||action==='detachTunnel'){
            setFile(undefined)
            go('',true)
          }else if(action==='forget'||action==='disconnect'){
            close()
            if(viewHost===id)go('')
          }else if(action==='update'){
            if(remoteId===id)location.reload()
            else if(id)go(id,true)
          }else if(['connect','start','deploy'].includes(action)){
            setFile(undefined)
            setSelected(result.target)
            const target=next.hosts.find(h=>h.id===result.target)
            if(target?.ready){
              if(recover && target.id===viewHost){close();recover()}
              else go(target.id,true)
            }
          }
          break
        }
        await new Promise(r=>setTimeout(r,700))
      }
    }catch(e){
      setError((e as Error).message)
      if(action==='connect'||action==='tunnel')setFile(undefined)
      setJob(undefined)
    }finally{setWorking(false)}
  }
  function open(id=''){
    const saved=entries.find(h=>h.id===id)
    setSpec(saved||blank)
    setLocalRun(!saved||!!saved.adbPort)
    setAdbPort(saved?.adbPort??5555)
    setSelected(id);setPassword('');setFile(undefined);setForget(false);setError('')
    setKvm(false);setImage(false);setTranslated(false);setObserver(true)
    if(!id && windows && !book?.distros.length)void run('detect')
  }
  function change(id:string) {
    if(!id || book?.hosts.find(h=>h.id===id)?.ready)go(id)
    else open(id)
  }
  const hostLabel=windows?'本机 · Windows':'本机 · Linux'
  const description=info?.arch?[info.arch,info.cpus+' 核',gb(info.memory)+' 内存',gb(info.free)+' 可用'].join(' · '):''
  const progress=job?.busy && job.message.match(/(\d+) \/ (\d+) MB/)
  const elapsed=job?.started?Math.max(0,Math.floor(Date.now()/1000-job.started)):0
  const status=locked?<div role="status" className="host-progress"><LoaderCircle className="spin" size={15}/>
    <span>{job?.message || '正在连接…'}{elapsed>=3&&<small className="muted"> · {Math.floor(elapsed/60)} 分 {elapsed%60} 秒</small>}{progress&&<progress value={Number(progress[1])} max={Number(progress[2])}/>}</span></div>:null
  const preparing=!localRun&&host?.connected && !host.ready
  const canKvm=info?.canKvm ?? info?.kvm
  const canRedroid=info?.canRedroid ?? info?.binder
  const cannotDeploy=!info||info.arch!=='x86_64'
  const passwordField=spec.auth==='password'||spec.auth==='key'
  const submit=()=>void run(localWsl?'inventory':spec.kind==='ssh'&&!credentials?'fingerprint':localRun?'tunnel':'connect',host?.id)
  // A browser retry cannot recreate a transport lost when the desktop restarted.
  // Use the saved target only. Never upload, start a service or replay an ALAS action here.
  const detached=recover && current && !current.ready
  function retryHost(){
    if(!detached || !current){recover?.();return}
    if(current.connected || (current.kind==='ssh' && current.auth!=='agent'))open(current.id)
    else void run('connect',current.id)
  }
  if(!book&&!error&&!recover)return null
  return <>
    {recover?(!book&&!error?<span role="status">等待本机 Web 服务…</span>:
      <button className="button secondary" type="button" disabled={locked}
        onClick={retryHost}>{detached?'重新连接主机':'重试连接'}</button>):
    <div className="host-bar panel">
      <div className="host-target">{viewHost?<Server size={18}/>:<Laptop size={18}/>}
        <strong>运行主机</strong>
        <Select value={viewHost} aria-label="运行主机" disabled={locked||busy} onChange={e=>change(e.target.value)}>
          <option value="">{hostLabel}</option>
          {book?.hosts.map(h=><option key={h.id} value={h.id}>{h.name}{h.ready?'':h.connected?' · 待部署':' · 未连接'}</option>)}
        </Select>
      </div>
      <div className="host-tools">
        {current && <span className="host-note">{current.kind==='wsl'?'本机 WSL':current.address} · 独立运行</span>}
        {!current&&<span className="host-note">本机调度 · 本地、WSL 和 SSH 实例</span>}
        {entries.length>0&&<button className="button secondary" disabled={busy||locked}
          onClick={()=>open(current?.id || entries[0]?.id)}>管理主机</button>}
        <button className="button secondary" disabled={locked||busy} onClick={()=>open()}><Plus size={15}/>添加主机</button>
      </div>
    </div>}
    {selected===undefined && (status || (error&&<p role="alert" className="setup-note bad">{error}</p>))}
    {selected!==undefined&&<Dialog title={host?'管理运行主机':'添加运行主机'} close={close} busy={locked&&!inProgress}
      className="host-dialog" footer={<>
        {host&&!localRun&&!locked&&<button className="text-button host-forget" onClick={()=>forget?void run('forget',host.id):setForget(true)}>
          {forget?'确认从列表移除':'移除记录'}</button>}
        {(host?.connected||host?.maintaining)&&!locked&&<button className="button secondary"
          onClick={()=>void run(localRun?'detachTunnel':'disconnect',host?.id)}><Unplug size={14}/>断开</button>}
        {!host?.connected&&<button className="button secondary" disabled={locked} onClick={close}>取消</button>}
        {preparing&&info?.installed&&!locked&&<button className="button secondary" onClick={()=>void run('deploy',host.id)}>更新并连接</button>}
        {inProgress?<button className="button secondary" onClick={close}>后台继续</button>:
          localRun&&host?.connected?<button className="button primary" onClick={close}>完成</button>:
          host?.ready?<button className="button primary" disabled={locked} onClick={()=>host.id===viewHost?close():go(host.id)}>
            {host.id===viewHost?'完成':'进入主机'}</button>:
          preparing?<button className="button primary" disabled={locked || cannotDeploy} onClick={()=>void run(info?.installed?'start':'deploy',host.id)}>
            {info?.installed?'启动并连接':'一键部署并连接'}</button>:
          <button className="button primary" type="submit" form="host-connect" disabled={locked||!readyToConnect}>
            {localWsl?'查看本机实例':credentials&&localRun?'建立 SSH 隧道':credentials||spec.kind==='wsl'?'连接并检测':'读取主机指纹'}<ChevronRight size={14}/></button>}
      </>}>
      <form className="form-stack" id="host-connect" autoComplete="off" onSubmit={e=>{e.preventDefault();if(!host?.connected&&readyToConnect)submit()}}>
        {host&&<label>运行主机<Select aria-label="管理的主机" value={host.id} disabled={locked} onChange={e=>open(e.target.value)}>
          {entries.map(h=><option key={h.id} value={h.id}>{h.name} · {h.adbPort?'本机调度':'独立调度'} · {h.address}</option>)}
        </Select></label>}
        {host?.adbPort&&<div className="host-stats"><strong>{host.status}</strong>
          <span>{host.serial} → {host.address} · ADB {host.adbPort}</span>
          <span>在本机实例列表中移除此设备可同时删除隧道记录。</span>
        </div>}
        {!host&&<>
          <label>调度位置<Select aria-label="调度位置" value={localRun?'local':'peer'} disabled={locked}
            onChange={e=>setLocalRun(e.target.value==='local')}>
            <option value="local">本机调度 · 仅连接实例</option>
            <option value="peer">主机独立调度 · 远端运行 ALAS</option>
          </Select></label>
          {windows&&<label>连接方式<Select aria-label="连接方式" value={spec.kind} disabled={locked}
            onChange={e=>{
              setPassword('');setFile(undefined);setError('')
              const distro=book?.distros[0]||''
              setSpec(e.target.value==='wsl'?{...blank,kind:'wsl',address:distro,name:distro}:blank)
            }}>
              <option value="ssh">远程服务器 · SSH</option>
              {!!book?.distros.length&&<option value="wsl">本机 Linux · WSL</option>}
          </Select></label>}
          {spec.kind==='wsl'?<label>Linux 发行版<Select aria-label="Linux 发行版" value={spec.address} disabled={locked}
            onChange={e=>update({address:e.target.value,name:e.target.value})}>
            {book?.distros.map(name=><option key={name} value={name}>{name}</option>)}
          </Select></label>:<div className="host-fields">
            <label>服务器地址<Input required value={spec.address} placeholder="IP 地址或域名" disabled={locked}
              onChange={e=>update({address:e.target.value.trim(),fingerprint:''})}/></label>
            <label>SSH 端口<Input type="number" min={1} max={65535} value={spec.port||''} disabled={locked}
              onChange={e=>update({port:Number(e.target.value),fingerprint:''})}/></label>
          </div>}
          {!localWsl&&<div className="host-fields">
            <label>{localRun?'实例名称':'主机名称'}<Input required value={spec.name} placeholder={localRun?'例如 Ubuntu 国服':'例如 家里的服务器'} maxLength={32} disabled={locked}
              onChange={e=>update({name:e.target.value})}/></label>
            {localRun?<label>远程 ADB 端口<Input type="number" min={1024} max={65535} value={adbPort||''} disabled={locked}
              onChange={e=>setAdbPort(Number(e.target.value))}/></label>:
              <label>ALAS 端口<Input type="number" min={1024} max={65535} value={spec.service||''} disabled={locked}
                onChange={e=>update({service:Number(e.target.value)})}/></label>}
          </div>}
          {spec.kind==='ssh'&&<label>SSH 用户名<Input required value={spec.user} placeholder="例如 ubuntu" disabled={locked}
            onChange={e=>update({user:e.target.value.trim()})}/></label>}
        </>}
        {credentials&&!host?.connected&&<>
          <div className="host-key"><strong>{host?'已保存的 SSH 主机指纹':'请与服务器的 SSH 主机指纹核对'}</strong>
            <code>{spec.fingerprint}</code></div>
          {!host&&<label>认证方式<Select aria-label="认证方式" value={spec.auth} disabled={locked}
            onChange={e=>{update({auth:e.target.value as Spec['auth']});setPassword('')}}>
            <option value="agent">SSH 代理或默认密钥</option><option value="key">选择私钥文件</option><option value="password">密码</option>
          </Select></label>}
          {spec.auth==='key'&&<button type="button" className="button secondary" disabled={locked} onClick={()=>void run('key')}>
            <KeyRound size={15}/>{file?.name || '选择本机私钥'}</button>}
          {passwordField&&<label>{spec.auth==='key'?'密钥口令（可选）':'SSH 密码'}
            <Input type="password" autoComplete="off" disabled={locked} value={password} onChange={e=>setPassword(e.target.value)}/></label>}
        </>}
        {!host?.connected&&<p className="muted">{localWsl?'在本机设备库管理 WSL 实例。可直接选择已有设备，或通过「连接已有模拟器」添加 Redroid，无需部署 Linux 执行端。':
          localRun?'仅转发服务器回环地址上的实例 ADB 端口。断线自动重连。密码和手选私钥仅在本次服务会话内使用。':
          spec.kind==='wsl'?'利用本机 WSL 运行独立 Linux 服务，Windows 关机后会停止。':
          'SSH 密码和私钥不保存在主机列表。自动识别本工具启动的 Linux 控制台。接入旧版独立 Web 时，端口通常为 25551。'}</p>}
        {info&&<div className="host-stats">
          <strong><span className="dot live"/>{host?.ready?'独立控制台已连接':info.installed?'检测到已安装的执行端':'已连接 Linux'}</strong>
          {host?.ready&&<span>ALAS 端口 {info.controlPort || host.service} · {host.kind==='wsl'?'WSL':'SSH'} 连接</span>}
          {description&&<><span>{description}</span><div className="host-facts">
            {['KVM','Binder','Docker','ADB','ALAS'].map((key,n)=>{
              const ok=[info.kvm,info.binder,info.engine,info.adb,info.alas][n]
              return <span key={key} className={ok?'available':''}>{ok?<Check size={13}/>:'– '}{key}</span>
            })}</div></>}
        </div>}
        {host?.ready&&info?.managed&&<div className="option-line">
          <div>执行端程序<small>空闲时更新并重连，保留 ALAS 配置和模拟器数据</small></div>
          <button className="button secondary" type="button" disabled={busy||locked}
            onClick={()=>void run('update',host.id)}>更新执行端</button>
        </div>}
        {preparing&&info&&!info.installed&&<>
          <p className="muted">将准备 Python、ALAS、ADB 和独立控制台。保留已有环境与数据，完成后可直接连接设备。</p>
          {canKvm&&<div className="option-line"><div>同时准备 Linux KVM<small>{info.kvm?'下载 Google 模拟器与 Android 12L 镜像':'为执行端启用 KVM 访问，下载模拟器和 Android 12L'}</small></div>
            <Switch aria-label="准备 Linux KVM" checked={kvm} disabled={locked} onCheckedChange={setKvm}/></div>}
          {book?.media.observer&&!info.observer&&<div className="option-line"><div>上传无渲染组件<small>使用本机已配置的 ANGLE NULL</small></div>
            <Switch aria-label="上传无渲染组件" checked={observer} disabled={locked} onCheckedChange={setObserver}/></div>}
          {canRedroid&&book?.media.image&&!info.image&&<div className="option-line"><div>上传国服 Redroid 镜像</div>
            <Switch aria-label="上传国服镜像" checked={image} disabled={locked} onCheckedChange={setImage}/></div>}
          {canRedroid&&book?.media.enImage&&!info.translated&&<div className="option-line"><div>上传美服转译镜像</div>
            <Switch aria-label="上传美服镜像" checked={translated} disabled={locked} onCheckedChange={setTranslated}/></div>}
          {!info.binder&&canRedroid&&<p className="muted">选择 Redroid 镜像时，{info.binderPackage?'将安装当前内核对应的扩展模块并加载 Binder。':'将加载主机已有的 Binder 模块。'}</p>}
          {(kvm||image||translated||!info.python3)&&<p className="muted">所选环境缺少系统依赖时将用 root 或免密 sudo 安装。{(image||translated)&&'Redroid 会启用 Docker 和特权容器。'}额外设备权限仅用于执行端。</p>}
          {info.kvmDevice&&!canKvm&&<div className="setup-note bad">主机有 KVM，当前用户无权访问。请检查 kvm 组或免密 sudo。</div>}
          {(!canKvm&&!canRedroid||cannotDeploy)&&<div className="setup-note bad">{cannotDeploy?'新部署暂需 x86_64 Linux。':
            info.kvmDevice?'可先连接已有 Android。':'未检测到 KVM 或 Binder。可以连接已有 Android，当前环境无法新建模拟器。'}</div>}
        </>}
        {host?.connected&&!localRun&&<p className="muted">断开或移除记录会保留服务器上的环境、配置和运行中的任务。</p>}
        {status}
        {error&&<div role="alert" className="setup-note bad"><CircleAlert size={16}/>{error}
          <DiagnosticExport compact host="" profile="system"/>
          {host?.ready&&remoteId===host.id&&<button type="button" className="button secondary"
            onClick={()=>location.reload()}>重新加载</button>}
        </div>}
      </form>
    </Dialog>}
  </>
}
