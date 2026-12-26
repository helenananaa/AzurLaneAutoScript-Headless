import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Box, Cable, ChevronRight, Download, HardDrive, History, Laptop, MonitorSmartphone,
  MoreHorizontal, Package, Pencil, Play, Power, ScanSearch, Settings2, Smartphone, X,
} from 'lucide-react'
import type { Action, Client, Kind, Machine, SetupStore, Source } from '../api/setup'
import { Feedback, RuntimeRow, SourceRow } from '../components/ConnectionFields'
import { ObserverZero } from '../components/Brand'
import { SegmentedControl } from '../components/SegmentedControl'
import { DeviceHeader } from '../components/DeviceHeader'
import { Dialog } from '../components/Dialog'
import { Input } from '../components/ui/input'
import { Select } from '../components/Select'
import { Panel, PanelBody, PanelHeading } from '../components/ui/page'
import { Switch } from '../components/task-ui/switch'

const labels: Record<Kind,string> = {adb:'本机 ADB',mumu:'MuMu',avd:'Windows AVD',redroid:'WSL Redroid',kvm:'WSL KVM',project:'已有 Redroid'}
const platformName=(k:Kind,native?:boolean)=>native?({kvm:'Linux KVM',redroid:'Linux Redroid',adb:'ADB'} as Partial<Record<Kind,string>>)[k] || labels[k]:labels[k]
const status: Record<string,string> = {stopped:'已停止',ready:'状态正常',normal:'普通渲染',login:'等待登录',
  device:'设备已连接',waiting:'等待游戏',error:'需检查',agreement:'等待确认协议',missing:'缺少游戏',incompatible:'暂不兼容'}
const operations: Record<Action,string> = {start:'启动',stop:'关闭模拟器',restart:'重启模拟器',check:'检测连接',
  benchmark:'测试读取速度',launch:'启动游戏',mirror:'打开窗口',login:'临时登录',finishLogin:'结束登录',
  enterGame:'ALAS 继续登录',enable:'启用无渲染',restore:'恢复正常渲染',installGame:'安装或更新游戏',
  importGame:'从其他实例安装',resources:'复用游戏资源',prepare:'一键初始化',copyUpgrade:'复制到 Android 15',forget:'从列表移除'}
const targets = (store:SetupStore) => store.data.active ? '/i/0/settings' : '/setup?page=settings'

const clientLabels = {cn:'国服官服',en:'美服 EN'}
const editions:Client[] = ['cn','en']
const systemAngle = (m:Machine) => m.kind==='mumu' && m.androidVersion?.split('.')[0]==='15'
const withClient = (m:Machine, client:Client):Machine => ({...m,client,...m.clients[client]})
function clientStatus(m: Machine, id: Client) {
  const game=m.clients[id]
  if (m.loginClient===id) return '登录中'
  if (game.installed===false) return '未安装'
  if (game.null) return '无渲染'
  if (game.installed) return '已安装'
  return '待检测'
}

export function DevicePage({store,profile,refreshing}:{store:SetupStore;profile:SetupStore;refreshing:boolean}) {
  const {data,busy,run,clear}=store
  const [modal,setModal]=useState<'new'|'attach'>()
  const [selected,setSelected]=useState<Machine>()
  const [action,setAction]=useState<Action>()
  const [preferred,setPreferred]=useState('')
  const [initialKind,setInitialKind]=useState<Kind>()
  const [origin,setOrigin]=useState<Machine>()
  const [more,setMore]=useState('')
  const [clients,setClients]=useState<Record<string,Client>>({})
  const chooseClient=(id:string,client:Client)=>setClients(old=>({...old,[id]:client}))
  const scanned=useRef(false)
  useEffect(()=>{
    if(data.platforms)scanned.current=false
    if (!scanned.current && !busy && !data.platforms) {
      scanned.current=true
      void run({action:'inventory'})
    }
  },[busy,data.platforms,run])
  function open(mode:'new'|'attach',kind?:Kind) {clear();setMore('');setInitialKind(kind);setModal(mode)}
  function handle(m:Machine,operation:Action) {
    clear()
    setMore('')
    const direct = systemAngle(m) && (operation==='restore' ||
      (operation==='enable' && data.assets.observer && (m.client==='cn'||data.assets.mumuGuest)))
    if (direct || ['start','check','mirror','benchmark','finishLogin'].includes(operation)) {
      void run({action:'manage',target:m.id,operation,client:m.client})
    } else {
      setAction(operation)
      setSelected(m)
    }
  }
  const lock = (m:Machine) => busy || data.running && data.connection?.serial === m.serial
  const seen = new Set(data.machines.map(m=>m.serial))
  const candidates = new Set(data.candidates.map(m=>m.serial))
  const others = data.devices.filter(d=>!seen.has(d.serial)&&!candidates.has(d.serial))
  const pageError = !modal && !selected
  return <>
    <DeviceHeader store={store} open={open} refreshing={refreshing}/>
    {pageError && !refreshing && <Feedback store={store} hideSuccess={data.job?.action==='inventory' || data.job?.action==='manage'}/>}
    {data.job?.busy && data.job.operation==='enterGame' && !selected &&
      <button className="button secondary" onClick={()=>void store.cancelLogin()}>停止登录</button>}
    {data.machines.map(device=>{
      const bound=data.connection?.serial===device.serial
      const active=data.connection?.package==='com.YoStarEN.AzurLane'?'en':'cn'
      const initial=bound ? active : device.clients.en.installed && !device.clients.cn.installed ? 'en' :
        device.clients.cn.installed && !device.clients.en.installed ? 'cn' : device.client
      const m=withClient(device, device.loginClient || clients[device.id] || initial)
      const assigned=profile.hostId===store.hostId && bound && active===m.client
      // A saved check describes the previous session. Only the current inventory
      // or a successful device operation can establish that Android is online.
      const on = m.online === true
      const scanning = data.job?.busy && ['inventory','scan'].includes(data.job.action)
      const system = systemAngle(m)
      const mumu12 = m.kind==='mumu' && m.androidVersion?.split('.')[0]==='12'
      const upgrade = mumu12 && !m.null && !m.login && !m.recover && (!on || m.installed===true)
      const restore = system && (m.recover || m.null) && on && !m.login
      const primary: Action = m.login ? 'finishLogin' : m.pending ? 'start' :
        !on ? (m.canBoot ? 'start' : 'check') :
        restore && !m.null ? 'restore' :
        m.installed===false || m.report?.state==='missing' ? 'installGame' :
        ['login','agreement'].includes(m.report?.state||'')?'login':m.null ? 'launch' : 'enable'
      const extras: Action[] = ['installGame','importGame','resources']
      if(m.null) extras.push('benchmark','restore')
      else if(m.supported && m.installed!==false) extras.push('enable')
      const canReuse = !m.login && !m.pending && on && m.installed!==false && m.report?.state!=='missing'
      const preferCopy = !system && canReuse && !m.null && (!m.supported || m.report?.state==='incompatible' || m.driverRefused)
      const copy = <button className={'button '+(preferCopy&&!upgrade?'primary':'secondary')} disabled={lock(m)}
        onClick={()=>{setOrigin(m);open('new')}}><Box size={14}/>从此设备新建无头实例</button>
      if(assigned && m.supported && m.null) extras.push('enterGame')
      if(mumu12) extras.push('copyUpgrade')
      if(m.canBoot) extras.push('restart','stop')
      if(m.managed) extras.push('forget')
      const report=m.report
      const state=bound && data.running?'调度中':m.login?'临时登录中':m.pending?'待启动':
        scanning?'检测中':m.online===false?(m.canBoot?'已停止':'未连接'):on?'在线':'待检测'
      function tool(op:Action) {
        return <button className="button secondary" key={op} disabled={lock(m) || (m.login && !['finishLogin','check','mirror'].includes(op))}
          onClick={()=>handle(m,op)}>{operations[op]}</button>
      }
      return <Panel className="machine" key={m.id}>
        <div className="machine-main">
          <span className="machine-icon">{m.kind==='redroid'?<Box/>:m.kind==='mumu'?<Smartphone/>:<Laptop/>}</span>
          <div className="machine-info">
            <h2>{m.name}<span className={'machine-state '+(on&&!scanning?'ok':'')}>{state}</span></h2>
            <p>{platformName(m.kind,data.assets.linux)}{m.index!=null?' '+m.index:''}{m.androidVersion?' · Android '+m.androidVersion:''} · {m.serial}{m.project && m.distro!=='Linux' && ' · '+m.distro}</p>
          </div>
          <div className="device-actions">
            {on && !m.login && primary!=='installGame' && !restore && tool('installGame')}
            {restore && primary!=='restore' && tool('restore')}
            {upgrade && !on && tool('start')}
            {upgrade ? <button className="button primary" disabled={lock(m)} onClick={()=>handle(m,'copyUpgrade')}>
              <MonitorSmartphone size={15}/>复制到 Android 15</button> : preferCopy?copy:<button className="button primary" disabled={lock(m)} onClick={()=>handle(m,primary)}>
              {primary==='start'?<Power size={14}/>:primary==='check'?<Cable size={14}/>:<Play size={14}/>}{operations[primary]}</button>}
            {primary!=='start' && primary!=='check' && tool('check')}
            <button className="icon-button" aria-expanded={more===m.id} aria-label={'管理 '+m.name}
              onClick={()=>setMore(more===m.id?'':m.id)}><MoreHorizontal size={18}/></button>
          </div>
        </div>
        <div className="client-strip">
          <SegmentedControl<Client> className="client-tabs" label={m.name+' 的客户端'} value={m.client}
            onChange={key=>{if(!m.login){chooseClient(m.id,key);clear()}}}
            options={(m.login ? [m.client] : editions).map(key=>({
              value:key,label:<>{clientLabels[key]}<small>{clientStatus(m,key)}</small></>
            }))}/>
          <div className="machine-facts">
          {assigned && <span>当前配置已选择</span>}
          {m.installed!==false && <span className={m.driverRefused?'client-warning':''}>
            {m.recover && !m.null?'需要恢复图形设置':m.null?'已设置 ANGLE NULL':system||mumu12?'普通渲染':m.driverRefused?'外部驱动不兼容':!m.supported?'无渲染需转译镜像':m.routingKnown?'普通渲染':'图形设置待检测'}
          </span>}
          {report?.at && <span>上次操作 {new Date(report.at).toLocaleTimeString('zh-CN',{hour12:false})}</span>}
        </div>
        </div>
        {on && !m.login && system && m.installed!==false && <p className="machine-message">
          {restore?'恢复会关闭此游戏。最后一个客户端恢复时，模拟器可能重启以还原只读系统盘。':
            <>启用会关闭游戏，在本实例的独立系统盘安装 ANGLE{m.client==='en'?' 和 ARM64 图形组件':''}，可能重启模拟器。需要 Root，运行时将使用 1280 × 720，恢复后还原原分辨率。{m.client==='cn'?'首次授权请用临时登录。':''}</>}
        </p>}
        {upgrade && <p className="machine-message">
          Android 12 在无渲染下会卡在游戏启动阶段。复制到 Android 15 后，在副本上启用无渲染，再到 ALAS 设置里选择副本。原机和当前配置都会保留。
        </p>}
        {report && !(mumu12 && !m.null && ['incompatible','normal'].includes(report.state)) && !['stop','start','restart','mirror'].includes(report.action) && <p className={'machine-message '+(report.state==='error'?'bad':'')}>
          <strong>{status[report.state]||clientLabels[m.client]}</strong>{report.message}</p>}
        {m.windowError&&<p role="alert" className="machine-message bad">{m.windowError}</p>}
        {more===m.id && <div className="machine-more">
          {!!report?.steps.length && <div className="machine-facts">
            {report.steps.map(step=><span key={step.title}>{step.title} · {step.text}</span>)}</div>}
          {on && <div className="device-command"><span>窗口与登录</span><div className="device-actions">
            {tool('mirror')}{!m.login && primary!=='login' && tool('login')}
            {!m.login && extras.includes('enterGame') && tool('enterGame')}
          </div></div>}
          {on && !m.login && <div className="device-command"><span>游戏与资源</span><div className="device-actions">
            {data.assets.linux && m.supported && !m.null && tool('prepare')}
            {restore && tool('installGame')}
            {extras.filter(x=>['importGame','resources'].includes(x)&&x!==primary).map(tool)}
            {canReuse && (!preferCopy||upgrade) && copy}
          </div></div>}
          {on && !m.login && (m.null || (preferCopy && m.supported && !mumu12)) && <div className="device-command"><span>无渲染</span><div className="device-actions">
            {extras.filter(x=>['enable','restore','benchmark'].includes(x)&&!(x==='restore'&&restore)&&(x!==primary||preferCopy)).map(tool)}
          </div></div>}
          {!m.login && (m.managed || m.canBoot&&on) && <div className="device-command"><span>模拟器</span><div className="device-actions">
            {extras.filter(x=>x==='forget'||x==='copyUpgrade'&&!upgrade||on&&['restart','stop'].includes(x)).map(tool)}
          </div></div>}
        </div>}
      </Panel>
    })}
    {!data.machines.length && (!busy||refreshing) && <Panel className="no-config empty-machines">
      <ObserverZero size={80} />
      <h2>尚未添加模拟器</h2>
      {data.assets.linux ? <>
        <p>{data.platforms?.available.length?'接入现有 Android，或在这台主机上创建无头模拟器。':'可以接入已启用 ADB 的 Android。新建模拟器所需的环境请在软件设置中查看。'}</p>
        <div className="linux-start">
          <button className="button secondary" disabled={busy} onClick={()=>open('attach')}><Cable size={18}/>
            <span>连接 ADB<small>使用已有环境</small></span><ChevronRight size={15}/></button>
          {data.platforms?.available.map(kind=><button key={kind} className="button secondary" disabled={busy} onClick={()=>open('new',kind)}>
            {kind==='kvm'?<Laptop size={18}/>:<Box size={18}/>}
            <span>{platformName(kind,true)}<small>{kind==='kvm'?'Android 12L · 国服':data.assets.enImage?'容器 · 国服与美服':'容器 · 国服'}</small></span>
            <ChevronRight size={15}/></button>)}
        </div>
      </> : <p>已有 MuMu 可以直接连接，也可以创建独立的无头 Android。</p>}
    </Panel>}
    {!!(data.candidates.length || others.length) && <Panel>
      <PanelHeading title="发现的设备" icon={<ScanSearch size={17}/>}/>
      <PanelBody>
        {data.candidates.map(row=><div className="discover-line" key={row.index}>
          <div><strong>MuMu {row.index} · {row.name}</strong><p>Android {row.version} · {row.serial}{row.online?'':' · 未启动'}</p></div>
          <button className="button secondary" disabled={busy} onClick={()=>{setPreferred(row.serial);open('attach')}}>连接<ChevronRight size={14}/></button>
        </div>)}
        {others.map(row=><div key={row.serial} className="discover-line">
          <div><strong>{row.serial}</strong><p>{row.state==='device'?'已连接 ADB':row.state==='unauthorized'?'等待授权':row.state==='published'?'已发现 Redroid 的 ADB 端口':'离线'}</p></div>
          <button className="button secondary" disabled={busy||!['device','published'].includes(row.state)} onClick={()=>{setPreferred(row.serial);open('attach')}}>连接</button>
        </div>)}
      </PanelBody>
    </Panel>}
    <div className="hardware-footer"><Link to={targets(profile)} className="text-button">管理安装包与运行环境<ChevronRight size={15}/></Link>
      {profile.data.active && <Link className="text-button" to="/i/0/task/Alas">前往 ALAS 设置<ChevronRight size={15}/></Link>}</div>
    {modal && <CreateMachine store={store} initialKind={initialKind} attach={modal==='attach'} preferred={preferred} origin={origin}
      close={()=>{setModal(undefined);setPreferred('');setOrigin(undefined)}}/>}
    {selected && action && <DeviceAction store={store} machine={selected} operation={action}
      choose={id=>chooseClient(selected.id,id)} close={()=>setSelected(undefined)}/>}
  </>
}

function CreateMachine({store,attach,initialKind,preferred,origin,close}:{
  store:SetupStore; attach:boolean; initialKind?:Kind; preferred:string; origin?:Machine; close:()=>void
}) {
  const {data,busy,run}=store
  const {platforms:host,assets}=data
  const mumu=data.candidates
  const known=attach ? mumu.find(d=>d.serial===preferred) || (!preferred && mumu[0]) || undefined : undefined
  const projects=host?.projects.filter(p=>!data.machines.some(m=>m.project===p.name && m.distro===host.distro)) || []
  const kinds:Kind[]=attach ? [...(mumu.length?['mumu' as const]:[]),'adb',...(projects.length?['project' as const]:[])] : (host?.available||[]).filter(k=>origin?.client!=='en'||k==='redroid')
  const [choice,setKind]=useState<Kind>(known?'mumu':attach?'adb':(initialKind??kinds[0]??'avd'))
  const kind=kinds.includes(choice)?choice:kinds[0]
  const [serial,setSerial]=useState(preferred || known?.serial || '')
  const [project,setProject]=useState(projects[0]?.name || '')
  const candidate=mumu.find(d=>d.serial===serial)
  const existing=projects.find(p=>p.name===project)
  const reuseImage=kind==='project' && host?.native && !!existing?.dockerDigest
  const [name,setName]=useState(origin ? origin.name.slice(0,27)+' · 无头' : known?.name||'')
  const [client,setClient]=useState<Client>(origin?.client ?? 'cn')
  const [translated,setTranslated]=useState(origin?.client==='en' || (!assets.image && assets.enImage))
  const [folder,setFolder]=useState('')
  const [game,setGame]=useState(!!origin)
  const [enable,setEnable]=useState(!!origin && assets.observer)
  const [reuse,setReuse]=useState(false)
  const avd=kind==='kvm'||kind==='avd'
  const distro=kind==='kvm'||kind==='redroid'||kind==='project'
  const region=avd || !game ? 'cn':client
  const en=region==='en'
  const gameFile=!!origin||(en?assets.enGame:assets.game)
  const downloadSdk=!!(kind==='avd'&&host?.sdkDownload||kind==='kvm'&&host?.kvmImageDownload)
  const title=name.trim() || (kind==='adb'?serial.trim():'')
  const canCreate=kind && !!title && !busy &&
    (!(kind==='redroid'||kind==='project')||reuseImage||(translated?assets.enImage:assets.image)) &&
    (kind!=='project'||existing) && (kind!=='mumu'||candidate) && (kind!=='adb'||!!serial.trim()) &&
    (!enable||assets.observer)
  const count=useRef(data.machines.length)
  useEffect(()=>{if(!busy&&data.machines.length>count.current)close()},[busy,data.machines,close])
  function choose(address:string) {
    const row=mumu.find(d=>d.serial===address)
    setSerial(address)
    if(row)setName(row.name)
  }
  async function submit() {
    if(!canCreate)return
    await run({action:'machine',kind,name:title,client:region,image:reuseImage?'auto':translated?'translated':'standard',
      ...(kind==='adb'||kind==='mumu'?{serial:serial.trim(), index:kind==='mumu'?candidate?.index:undefined}:{}),
      ...(kind==='project'?{project,port:existing?.port}:{}),
      ...(distro?{distro:host?.distro}:{}),
      ...(!attach?{game,null:enable,folder,source:origin?.id,reuse,downloadSdk}:{}),
    })
  }
  return <Dialog title={origin?'从此设备新建无头实例':attach?'连接已有模拟器':'新建模拟器'} close={close} busy={busy} className="machine-create"
    footer={<><button className="button secondary" onClick={close} disabled={busy&&data.job?.action!=='machine'}>
        {busy&&data.job?.action==='machine'?'在后台继续':'取消'}</button>
      <button type="submit" className="button primary" form="create-machine" disabled={!canCreate}>{attach?(kind==='mumu'&&candidate&&!candidate.online?'连接并启动':'连接'):'创建并启动'}</button></>}>
    <form className="form-stack" id="create-machine" onSubmit={event=>{event.preventDefault();void submit()}}>
      {origin&&<div className="action-target"><Smartphone size={16}/><strong>{origin.name}</strong><span>{origin.serial} · {origin.client==='en'?'美服':'国服'}</span></div>}
      {!attach&&!!host?.distros.length&&host.distros.length>1&&<label>WSL 发行版
        <Select value={host.distro} disabled={busy} onChange={event=>{
          setFolder('');void run({action:'inventory',distro:event.target.value})
        }}>{host.distros.map(d=><option key={d} value={d}>{d}</option>)}</Select></label>}
      {kind ? <>
        <label>模拟器类型<Select aria-label="模拟器类型" value={kind} disabled={busy} onChange={event=>{
          const next=event.target.value as Kind
          setKind(next); setFolder(''); if(!origin){setEnable(false);setGame(false);setClient('cn')}
          if(next==='mumu')choose(mumu[0]?.serial || '')
          if(next==='adb'){setSerial('');setName('')}
          if(next==='project'){setClient('cn');setName(existing?.name || '')}
        }}>{kinds.map(k=><option value={k} key={k}>{platformName(k,data.assets.linux)}</option>)}</Select></label>
        {kind==='mumu'&&<label>MuMu 多开实例<Select aria-label="MuMu 多开实例" disabled={busy} value={serial}
          onChange={event=>choose(event.target.value)}>
          {mumu.map(m=><option value={m.serial} key={m.index}>{m.name} · {m.serial}{!m.online?' · 未启动':''}</option>)}
        </Select></label>}
        {kind==='adb'&&<label>{data.assets.linux?'运行主机上的 ADB 地址':'ADB 地址'}<Input required value={serial} onChange={event=>setSerial(event.target.value)}
          placeholder={data.assets.linux?'127.0.0.1:5555':'127.0.0.1:16384'} disabled={busy}/></label>}
        {kind==='project'&&<label>Redroid 项目<Select value={project} onChange={event=>{
          setProject(event.target.value);setName(event.target.value)
        }}>{projects.map(p=><option key={p.name} value={p.name}>{p.name} · {p.port}</option>)}</Select></label>}
        <label>模拟器名称<Input disabled={busy} autoFocus placeholder={kind==='adb'?'留空使用 ADB 地址':'例如 国服日常'} required={kind!=='adb'} maxLength={32}
          value={name} onChange={event=>setName(event.target.value)}/></label>
        {attach&&kind!=='project'&&<p className="muted">连接后会检测国服和美服，无需绑定游戏客户端。</p>}
        {avd&&<p className="muted">默认 AVD 镜像支持国服。美服需要 ARM64 转译。</p>}
        {reuseImage&&<p className="muted">直接使用 Docker 中已有的镜像和数据盘。连接时会核对项目，不重新安装游戏。</p>}
        {!reuseImage&&(kind==='redroid'||kind==='project')&&<>
          <label>Android 系统镜像<Select aria-label="Android 系统镜像" disabled={busy||!!origin&&en}
            value={translated?'translated':'standard'} onChange={e=>{
              const useTranslation=e.target.value==='translated'
              setTranslated(useTranslation)
              if(!useTranslation)setClient('cn')
            }}>
            <option value="standard">标准 x86_64</option>
            <option value="translated">x86_64 + ARM64 转译</option>
          </Select></label>
          {!(translated?assets.enImage:assets.image)&&<SourceRow kind={translated?'enImage':'image'} store={store}/>}
        </>}
        {!attach&&<>
          {host?.native ? <label>数据磁盘位置<Select aria-label="数据磁盘位置" value={folder} disabled={busy} onChange={e=>setFolder(e.target.value)}>
            <option value="">默认 · Linux 用户数据目录</option>
            {host.locations?.map(row=><option value={row.id} key={row.id}>{row.label}</option>)}
          </Select></label> : <div className="storage-line">
            <div><strong>数据磁盘位置</strong><span className="muted">{folder?data.storage.name:kind==='avd'?'默认 · 本机应用数据目录':'默认 · '+host?.distro+' 数据目录'}</span></div>
            {folder&&<button type="button" className="icon-button" disabled={busy} onClick={()=>setFolder('')} aria-label="恢复默认目录"><X size={15}/></button>}
            <button type="button" className="button secondary" disabled={busy}
              onClick={async()=>{const state=await run({action:'pick',kind:'folder'});if(state?.storage.id)setFolder(state.storage.id)}}>
              <HardDrive size={15}/>选择目录</button>
          </div>}
          {kind==='redroid'&&<p className="muted">请使用运行主机上的 Linux 数据目录，Android 需要原生文件权限。</p>}
          {(downloadSdk||kind==='kvm'&&host?.kvmDownload)&&<p className="muted">
            {downloadSdk?'首次创建将从 Google 下载独立 Android SDK 与系统镜像，约 1.1 GB。':'首次创建将从 Google 下载 Linux 模拟器工具并复用本机系统镜像。'}
            <a target="_blank" rel="noreferrer" href="https://developer.android.com/studio/terms">查看 Android SDK 使用条款</a>
          </p>}
          {origin ? <>
            <p className="muted">复制已安装的游戏和扩展包。原设备保持不变，新实例需自行登录。</p>
            <div className="option-line"><div>同时复用公共资源<small>仅限相同版本。需要数十 GB 临时空间，可能耗时较长。</small></div>
              <Switch aria-label="同时复用公共资源" checked={reuse} disabled={busy} onCheckedChange={setReuse}/></div>
          </> : <div className="option-line"><div>安装碧蓝航线<small>{gameFile?'使用软件设置中的安装包':en?'从 APKPure 下载美服 9.4.3，约 1.97 GB':'从哔哩哔哩官方下载'}</small></div>
            <Switch aria-label="安装碧蓝航线" checked={game} disabled={busy}
              onCheckedChange={value=>{setGame(value);if(!value)setEnable(false)}}/></div>}
          {game&&!origin&&<label>安装的游戏客户端<Select aria-label="安装的游戏客户端" disabled={busy}
            value={region} onChange={event=>{
              const next=event.target.value as Client
              setClient(next)
              if(next==='en')setTranslated(true)
            }}>
            <option value="cn">国服官服</option>
            {!avd&&<option value="en">美服 EN</option>}
          </Select></label>}
          {game&&en&&!gameFile&&<p className="muted">会核对 APK 和 OBB 文件。也可在软件设置中指定本地安装包。</p>}
          {game&&<div className="option-line"><div>安装后启用无渲染<small>加载 ANGLE NULL 并验证游戏状态</small></div>
            <Switch aria-label="安装后启用无渲染" checked={enable} disabled={busy} onCheckedChange={setEnable}/></div>}
          {enable&&!assets.observer&&<SourceRow kind="observer" store={store}/>}
        </>}
        {!assets.adb&&!downloadSdk&&!assets.linux&&<p className="muted">首次连接会自动准备 ADB。也可在软件设置中指定已有的 adb.exe。</p>}
      </> : <p>{origin?.client==='en'?'美服需要 Redroid 和 ARM64 转译镜像。请在软件设置中检查镜像与运行环境。':'当前没有可创建的模拟器。请在软件设置中检查运行环境。'}</p>}
      {!attach&&host&&!!Object.keys(host.reasons).length&&<details className="platform-help">
        <summary>查看环境检测结果</summary>
        {Object.entries(host.reasons).map(([k,reason])=><p key={k}>{platformName(k as Kind,data.assets.linux)} · {reason}</p>)}
      </details>}
      <Feedback store={store}/>
    </form>
  </Dialog>
}

const hints:Partial<Record<Action,string>>={
  copyUpgrade:'请先退出游戏并回到桌面。MuMu 会关闭并保留原实例，在本机创建 Android 15 副本。所有应用和本地数据都将复制，可能包含登录凭据，部分游戏仍需重新登录。请预留足够磁盘空间，避免同时登录同一角色。ALAS 配置继续使用原设备。',
  enable:'将关闭当前游戏、安装组件并验证无渲染启动。若系统拒绝加载，将恢复原图形设置。',
  restore:'关闭游戏并恢复原图形设置。下次可从模拟器正常打开游戏。',
  login:'会临时以正常渲染模式重启游戏。请在官方窗口自行登录或确认协议，关闭窗口后自动恢复原先的渲染模式。ALAS 不接收密码或验证码。',
  enterGame:'使用当前 ALAS 配置继续进入游戏。若需要账号授权或确认协议，请先使用临时登录。',
  launch:'使用无渲染模式启动并检查游戏状态。画面黑屏属于正常现象。',
  importGame:'从同一客户端的其他模拟器读取原版安装包和扩展包。不会转移账号或登录凭据。',
  resources:'仅复用相同版本的公共游戏资源，原资源将备份在目标设备上。请先退出游戏，并为临时文件预留空间。',
  stop:'请先保存并退出模拟器内的其他应用。关闭后会保留磁盘数据。',
  restart:'重启该模拟器。请先保存并退出模拟器内的其他应用。',
  forget:'只移除列表中的记录。数据磁盘与已安装的应用将保留。',
  installGame:'使用原版安装包安装或更新，不清除游戏数据。请先关闭游戏。',
  prepare:'保留已安装的游戏，缺少时自动安装。启用无渲染后会重启游戏并检查状态。',
}

function DeviceAction({store,machine,operation,close,choose}:{
  store:SetupStore;machine:Machine;operation:Action;close:()=>void;choose:(client:Client)=>void
}){
  const {busy,run,data:{assets,machines}}=store
  const [client,setClient]=useState(machine.client)
  const en=client==='en'
  const others=machines.filter(m=>m.id!==machine.id && m.clients[client].installed!==false)
    .sort((a,b)=>Number(!!b.online)-Number(!!a.online))
  const [picked,setSource]=useState('')
  const source=others.find(m=>m.id===picked)?.id || others[0]?.id || ''
  const transfer=operation==='resources'||operation==='importGame'
  const install=operation==='installGame'||operation==='prepare'
  const observer=operation==='enable'||operation==='prepare'
  const guest=observer && en && systemAngle(machine)
  const canSubmit=!busy&&(!transfer||!!source)&&(!observer||assets.observer&&machine.clients[client].supported)&&(!guest||assets.mumuGuest)
  async function submit(){
    if(!canSubmit)return
    choose(client)
    if(await run({action:'manage',target:machine.id,operation,client,source:transfer?source:undefined}))close()
  }
  return <Dialog title={operations[operation]} close={close} busy={busy} className="machine-confirm"
    footer={<>
      {busy&&operation==='enterGame'&&<button className="button secondary" onClick={()=>void store.cancelLogin()}>停止登录</button>}
      <button className="button secondary" onClick={close} disabled={busy&&store.data.job?.action!=='manage'}>
        {busy&&store.data.job?.action==='manage'?'在后台继续':'取消'}</button>
      <button className="button primary" disabled={!canSubmit} onClick={()=>void submit()}>{operations[operation]}</button>
    </>}>
    <div className="form-stack">
      <div className="action-target"><Smartphone size={16}/><strong>{machine.name}</strong><span>{machine.serial}</span></div>
      {install || transfer ? <label>游戏客户端<Select aria-label="游戏客户端" value={client} disabled={busy}
        onChange={e=>{setClient(e.target.value as Client);setSource('');store.clear()}}>
        {editions.map(key=><option key={key} value={key}>{clientLabels[key]} · {clientStatus(machine,key)}</option>)}
      </Select></label> : !['forget','restart','stop','copyUpgrade'].includes(operation) &&
        <div className="action-client">游戏客户端<strong>{clientLabels[client]}</strong></div>}
      <p>{hints[operation]}</p>
      {(install||transfer)&&en&&!machine.clients.en.supported&&<p className="muted">美服安装需要 ARM64 支持。美服无渲染另需匹配的转译镜像。</p>}
      {busy && store.data.job?.action==='manage' && <p className="muted">可返回实例列表查看进度。操作完成前请保持本机 Web 服务运行。</p>}
      {transfer&&(others.length?<label>从哪台设备读取<Select aria-label="来源模拟器" value={source} disabled={busy}
        onChange={event=>setSource(event.target.value)}>{others.map(m=><option key={m.id} value={m.id}>{m.name} · {m.serial}{!m.online?' · 未启动':''}</option>)}</Select></label>:
        <p className="muted">请在当前主机连接另一台已安装{en?'美服':'国服'}游戏的设备。</p>)}
      {install&&(operation!=='prepare' || machine.clients[client].installed!==true)&&<>
        {(en?assets.enGame:assets.game)?<SourceRow kind={en?'enGame':'game'} store={store}/>:
          <p className="muted">{en?'将从 APKPure 下载美服 9.4.3 的 XAPK（约 1.97 GB），安装前分别核对 APK 和 OBB。':'将从哔哩哔哩官方下载国服安装包。'}</p>}
        {en&&assets.enGame&&assets.files.enGame?.toLowerCase().endsWith('.apk')&&<SourceRow kind="obb" store={store} optional/>}
      </>}
      {observer&&(!machine.clients[client].supported?<p className="setup-note bad">此美服客户端需要 ARM64 转译和对应组件。可新建美服 Redroid 并从该设备安装游戏。</p>:
        <SourceRow kind="observer" store={store}/>)}
      {guest && <SourceRow kind="mumuGuest" store={store}/>}
      {operation==='login'&&!assets.mirror&&!store.hostId&&<p className="muted">首次使用将下载官方 scrcpy 窗口工具。</p>}
      <Feedback store={store}/>
    </div>
  </Dialog>
}

export function SettingsPage({store,profile}:{store:SetupStore;profile:SetupStore}){
  const {data,busy,run}=store
  const [editing,setEditing]=useState<'import'|'edit'>()
  const [name,setName]=useState('')
  const current=profile.data.profiles.find(p=>p.id===profile.data.active)
  async function save(){
    if(editing&&name.trim()&&await profile.run({action:editing,name:name.trim()}))setEditing(undefined)
  }
  function open(action:'edit'|'import'){
    profile.clear()
    setName(action==='edit'?current?.name||'':'')
    setEditing(action)
  }
  function rows(kinds:Source[]){
    return kinds.map(kind=><SourceRow key={kind} store={store} kind={kind}/>)
  }
  function download(kind:'game'|'enGame'|'mirror'){
    return <button className="button secondary" disabled={busy} onClick={()=>void run({action:'download',kind})}>
      <Download size={15}/>{kind==='game'?'下载国服安装包':kind==='enGame'?'从 APKPure 下载美服':'下载登录窗口'}</button>
  }
  return <div className="instance-page hardware settings-assets">
    <div className="instance-header"><div><h1>软件设置</h1><p className="muted">{data.remoteName||'本机'} · 同一主机的配置和模拟器共用运行环境与安装来源。</p></div>
      <div className="device-actions">
        <Link className="button secondary" to={profile.data.active?'/i/0/settings?tab=diagnostics':'/setup?page=settings&tab=diagnostics'}><History size={16}/>日志与诊断</Link>
        <Link className="button secondary" to={profile.data.active?'/i/0/device':'/setup?page=devices'}><MonitorSmartphone size={16}/>实例管理</Link>
      </div></div>
    {!editing&&<Feedback store={store}/>}
    <div className="device-grid">
      <div className="device-stack">
        <Panel>
          <PanelHeading title="运行环境" icon={<Settings2 size={17}/>}/>
          <PanelBody>
            <RuntimeRow store={store}/>{rows(data.assets.linux?['adb','observer']:['adb','observer','mirror'])}
            {!data.assets.linux&&<div className="device-actions">{download('mirror')}</div>}
          </PanelBody>
        </Panel>
        <Panel>
          <PanelHeading title="模拟器" icon={<Laptop size={17}/>}/>
          <PanelBody>{rows(data.assets.linux?['kvm','image','enImage']:['mumu','mumuGuest','sdk','kvm','image','enImage'])}
            <div className="device-actions"><button className="button secondary" disabled={busy}
              onClick={()=>void run({action:'download',kind:'sdk'})}><Download size={15}/>{data.assets.linux?'准备 Linux KVM':'下载独立 Android SDK'}</button>
              <a className="text-button" target="_blank" rel="noreferrer" href="https://developer.android.com/studio/terms">使用条款</a></div>
          </PanelBody>
        </Panel>
      </div>
      <div className="device-stack">
        <Panel>
          <PanelHeading title="游戏安装包" icon={<Package size={17}/>}/>
          <PanelBody>
            {rows(['game'])}
            <div className="device-actions">{download('game')}</div>
            {rows(['enGame','obb'])}
            <div className="device-actions">{download('enGame')}</div>
            <p className="muted">美服可从已有模拟器导入，也可以选择 APK、XAPK 或 APKS 文件。使用单独的 APK 时可同时指定 OBB。</p>
            <a className="text-button" href="https://play.google.com/store/apps/details?id=com.YoStarEN.AzurLane" target="_blank" rel="noreferrer">Google Play<ChevronRight size={14}/></a>
          </PanelBody>
        </Panel>
        <Panel>
          <PanelHeading title="ALAS 配置" icon={<Pencil size={17}/>}/>
          <PanelBody>
            {current&&<div className="discover-line">
              <strong>{current.name}</strong>
              <button className="text-button" disabled={profile.busy||profile.data.running} onClick={()=>open('edit')}>重命名<ChevronRight size={14}/></button>
            </div>}
            <p className="muted">普通 ALAS 的 JSON 文件可以在新建配置中导入。已有无渲染运行包可直接连接使用。</p>
            {!profile.hostId&&<div className="device-actions"><button className="button secondary" disabled={profile.busy||profile.data.running}
              onClick={()=>open('import')}>连接已有运行包</button></div>}
          </PanelBody>
        </Panel>
      </div>
    </div>
    {editing&&<Dialog close={()=>setEditing(undefined)} busy={profile.busy} title={editing==='edit'?'重命名配置':'连接已有运行包'}
      footer={<><button className="button secondary" disabled={busy} onClick={()=>setEditing(undefined)}>取消</button>
        <button className="button primary" disabled={profile.busy||!name.trim()} onClick={()=>void save()}>{editing==='edit'?'保存':'选择目录'}</button></>}>
      <div className="form-stack">
        <label>配置名称<Input value={name} maxLength={32} onChange={event=>setName(event.target.value)} autoFocus/></label>
        <Feedback store={profile}/>
      </div>
    </Dialog>}
  </div>
}
