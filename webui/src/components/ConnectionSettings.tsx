import { lazy, Suspense, useState } from 'react'
import { hostUrl } from '../api/client'
import { atHost, routeProfile } from '../api/profiles'
import { Bell, ChevronRight, MonitorSmartphone, RefreshCw } from 'lucide-react'
import { useDesktop } from '../pages/InstanceSetup'
import { type Client, type Connection, type Setup, type SetupStore } from '../api/setup'
import { Dialog } from './Dialog'
import { Feedback } from './ConnectionFields'
import { Select } from './Select'
import { Input } from './ui/input'
import { Switch } from './task-ui/switch'
import { Panel, PanelHeading } from './ui/page'

const DeviceAction=lazy(()=>import('../pages/InstanceDevice').then(page=>({default:page.DeviceAction})))

export function ConnectionSettings({pending}:{pending:boolean}) {
  const store=useDesktop()
  const current=store?.data.connection
  if (store?.offline) return <p id="group-Emulator" className="muted">运行主机 · {store.data.remoteName}。连接后可查看或更改设备绑定。</p>
  if (!current || !store) return <p className="muted">正在读取模拟器设置…</p>
  return <Form key={[current.device,current.serial,current.server,current.package,current.autoStart,current.cleanup].join('-')} store={store} conn={current} pending={pending}/>
}

function Form({store,conn,pending}:{store:SetupStore;conn:Connection;pending:boolean}) {
  const {data:source,run,busy} = store
  const [target,setTarget]=useState(store.hostId)
  const [other,setOther]=useState<Setup>()
  const [snapshot,setSnapshot]=useState<Setup>()
  const [working,setWorking]=useState(false)
  const [failure,setFailure]=useState('')
  const across=target!==store.hostId
  const data=across&&other ? other : source
  const hardwareUrl=hostUrl(store.hostId,'/i/0/device')
  const [device,setDevice]=useState(conn.device || (conn.serial ? 'manual' : ''))
  const [serial,setSerial]=useState(conn.serial)
  const [client,setClient]=useState<Client>(conn.package==='com.YoStarEN.AzurLane' ? 'en' : 'cn')
  const [server,setServer]=useState(conn.server)
  const [autoStart,setStart]=useState(conn.autoStart)
  const [cleanup,setStop]=useState(conn.cleanup)
  const [notify,setNotify]=useState(false)
  const [login,setLogin]=useState(false)
  const machine=data.machines.find(m=>m.id===device)
  const selected=machine?.clients[client]
  const available = data.assets[client==='en' ? 'enServers':'servers']
  const locked = busy || pending || working || source.running || (across && (!other || data.running || !!data.job?.busy))
  async function chooseHost(id:string){
    setFailure('')
    if(id===store.hostId){
      setTarget(id);setOther(undefined);setSnapshot(undefined)
      setDevice(conn.device || (conn.serial?'manual':''));setSerial(conn.serial);setServer(conn.server)
      setClient(conn.package==='com.YoStarEN.AzurLane'?'en':'cn');setStart(conn.autoStart);setStop(conn.cleanup)
      return
    }
    setWorking(true)
    try{
      const [from,to]=await Promise.all([atHost<Setup>(store.hostId,'setup'),atHost<Setup>(id,'setup')])
      if(from.active!==source.active || from.revision!==source.revision)throw Error('配置已变化，请刷新。')
      setTarget(id);setOther(to);setSnapshot(from)
      setDevice('');setSerial('');setStart(true);setStop(false);setServer('disabled')
    }catch(e){setFailure((e as Error).message)}
    finally{setWorking(false)}
  }
  async function scan(){
    if(!across){await run({action:'scan'});return}
    setFailure('');setWorking(true)
    try{
      const boot=await atHost<{session:string}>(target,'bootstrap')
      const fresh=await atHost<Setup>(target,'setup')
      const receipt=await atHost<{id:string}>(target,'setup',boot.session,{action:'scan',revision:fresh.revision})
      for(;;){
        const next=await atHost<Setup>(target,'setup')
        if(next.job?.id!==receipt.id)throw Error('设备列表已变化，请重新选择运行主机。')
        if(!next.job.busy){
          setOther(next)
          if(!next.job.success)throw Error(next.job.message)
          return
        }
        await new Promise(resolve=>setTimeout(resolve,400))
      }
    }catch(e){setFailure((e as Error).message)}
    finally{setWorking(false)}
  }
  const unlisted = data.devices.filter(d=>!data.machines.some(m=>m.serial===d.serial))
  const changed = across || (device==='manual' ? serial.trim()!==conn.serial || conn.device!=='' : device!==conn.device || !device && !!conn.serial) ||
    (client==='en')!==(conn.package==='com.YoStarEN.AzurLane') || server!==conn.server ||
    autoStart!==conn.autoStart || cleanup!==conn.cleanup
  async function save() {
    const request = {action:'bind' as const,device:machine?.id,serial:device==='manual'?serial.trim():undefined,
      client,server,autoStart,cleanup}
    if(across){
      if(!snapshot||!other)return
      setFailure('');setWorking(true)
      try{await routeProfile(target,store.hostId,source.active,snapshot,other,{binding:request})}
      catch(e){setFailure((e as Error).message);setWorking(false)}
    }else if (await run(request)) store.clear()
  }
  return <div className="config-groups binding-config" id="group-Emulator">
    <Panel compact>
      <PanelHeading title="模拟器设置" icon={<MonitorSmartphone size={16}/>}
        actions={<a className="text-button" href={hardwareUrl}>实例管理<ChevronRight size={14}/></a>}/>
      {store.directory.hosts.length>1&&<div className="field-row">
        <div className="field-label"><label className="field-name" htmlFor="profile-host">运行主机</label>
          <p>{target?'在所选主机上独立调度。':'本机保存配置和日志，支持本地、WSL 和 SSH 实例。'}</p></div>
        <div className="field-control"><Select id="profile-host" aria-label="运行主机" value={target}
          disabled={busy||pending||working||source.running} onChange={e=>void chooseHost(e.target.value)}>
          {store.directory.hosts.map(host=><option key={host.id} value={host.id} disabled={!host.ready}>
            {host.ready?host.name:host.name+' · 请先在实例管理连接'}</option>)}
        </Select></div>
      </div>}
      {across&&<div className="binding-hint">保存后，任务配置和排期将随模板转到所选主机。原机文件保留，登录和通知需在目标主机单独设置。</div>}
      {failure&&<p role="alert" className="setup-note bad">{failure}</p>}
      <div className="field-row">
        <div className="field-label"><label className="field-name" htmlFor="device-target">模拟器地址</label>
          <p>{machine?.sshPort?'本机调度 · SSH 转发至远端 ADB '+machine.sshPort:machine ? machine.serial : "同一模拟器可以用于多份配置。"}</p></div>
        <div className="field-control">
          <Select id="device-target" aria-label="模拟器地址" disabled={locked} value={device}
            onChange={e=>{
              const id=e.target.value
              const target=data.machines.find(m=>m.id===id)
              setDevice(id.startsWith('addr:')?'manual':id)
              setSerial(target?.serial ?? (id.startsWith('addr:')?id.slice(5):''))
              setStart(true);setStop(false)
            }}>
            <option value="">暂不连接</option>
            {data.machines.map(m=><option key={m.id} value={m.id}>{m.name}{m.name===m.serial?'':' · '+m.serial}</option>)}
            {unlisted.map(d=><option key={d.serial} value={'addr:'+d.serial}>{d.serial}</option>)}
            <option value="manual">手动输入地址</option>
          </Select>
          <button className="icon-button" disabled={working||busy||pending||source.running} aria-label="刷新设备" title="刷新设备"
            onClick={()=>void scan()}><RefreshCw size={15}/></button>
        </div>
      </div>
      {device==='manual' && <div className="field-row">
        <label htmlFor="manual-adb">ADB 地址和端口</label>
        <div className="field-control"><Input id="manual-adb" placeholder="127.0.0.1:16384" disabled={locked}
          value={serial} onChange={e=>setSerial(e.target.value)}/></div>
      </div>}
      <div className="field-row">
        <label htmlFor="game-client">游戏客户端</label>
        <div className="field-control"><Select id="game-client" aria-label="游戏客户端" disabled={locked}
          value={client} onChange={e=>{setClient(e.target.value as Client);setServer('disabled')}}>
          <option value="cn">国服官服</option><option value="en">美服 EN</option>
        </Select></div>
      </div>
      <div className="field-row">
        <label htmlFor="game-region">游戏服务器</label>
        <div className="field-control"><Select id="game-region" aria-label="游戏服务器" disabled={locked}
          value={server} onChange={e=>setServer(e.target.value)}>
          {available.map(s=><option key={s.id} value={s.id}>{s.label}</option>)}
        </Select></div>
      </div>
      {machine?.canBoot && <>
        <div className="field-row"><label htmlFor="auto-start">自动启动模拟器</label>
          <Switch id="auto-start" disabled={locked} checked={autoStart} onCheckedChange={setStart}/></div>
        <div className="field-row"><div className="field-label"><label htmlFor="auto-stop">退出时关闭模拟器</label>
          <p>只关闭本次由 ALAS 启动的设备。</p></div>
          <Switch id="auto-stop" disabled={locked} checked={cleanup} onCheckedChange={setStop}/></div>
      </>}
      {selected&&(selected.installed===false||!selected.supported||selected.driverRefused)&&<div className="binding-hint">
        {selected.installed===false?'此模拟器尚未安装所选客户端。':machine?.kind==='mumu'&&machine.androidVersion?.startsWith('12')?'本机 MuMu Android 12 无法持续读取游戏状态。':selected.driverRefused?'该系统拒绝加载外部 ANGLE。':'美服需要支持 ARM64 转译的无渲染组件。'}
        <a href={hardwareUrl}>去实例管理<ChevronRight size={13}/></a>
      </div>}
      {across&&data.job?.busy&&<div className="binding-hint">目标主机正在处理设备操作，完成后请刷新设备。</div>}
      {data.running&&<div className="binding-hint">调度期间可继续修改任务。切换模拟器或服务器前，请先停止调度。</div>}
      <div className="field-row binding-actions">
        <div className="field-label"><strong>{data.running?'正在调度':changed?'尚未保存连接':selected?.report?.ready?'最近检测正常':conn.serial?'已选择模拟器':'尚未连接'}</strong></div>
        <div className="device-actions">
          {!across && machine && selected?.supported && selected.null && !machine.login && !changed &&
            <button className="button secondary" disabled={locked} onClick={()=>setLogin(true)}>ALAS 继续登录</button>}
          {store.data.job?.busy && store.data.job.operation==='enterGame' && !login &&
            <button className="button secondary" onClick={()=>void store.cancelLogin()}>停止登录</button>}
          <button className="button secondary" disabled={locked || !machine || changed}
            onClick={()=>machine && void run({action:'manage',target:machine.id,operation:'check',client})}>测试连接</button>
          <button className="button primary" disabled={locked || !changed || (device==='manual'&&!serial.trim())}
            onClick={()=>void save()}>{working?'正在同步…':'保存连接'}</button>
        </div>
      </div>
      {!notify && <Feedback store={store}/>}
    </Panel>
    {!across&&<Panel compact><PanelHeading title="消息推送" icon={<Bell size={16}/>}/>
      <div className="field-row"><span>OnePush · {conn.notification?'已配置':'未配置'}</span>
        <button className="button secondary" disabled={busy || pending} onClick={()=>{store.clear();setNotify(true)}}>设置 OnePush</button></div>
    </Panel>}
    {notify && <Notification store={store} close={()=>setNotify(false)}/>}
    {login && !across && machine && selected && !changed && <Suspense fallback={null}>
      <DeviceAction store={store} machine={{...machine,client,...selected}} operation="enterGame"
        close={()=>setLogin(false)} choose={()=>{}}/>
    </Suspense>}
  </div>
}

function Notification({ store, close }: { store: SetupStore; close: () => void }) {
  const [value, setValue] = useState('')
  const { busy, run } = store
  async function save(text: string) {
    if (await run({ action: 'notify', value: text })) close()
  }
  return <Dialog title="OnePush 通知" close={close} busy={busy} footer={<>
    {store.data.connection?.notification && <button className="button secondary" disabled={busy} onClick={() => void save('')}>关闭通知</button>}
    <button className="button secondary" disabled={busy} onClick={close}>取消</button>
    <button className="button primary" disabled={busy || !value.trim()} onClick={() => void save(value)}>保存通知</button>
  </>}>
    <div className="form-stack">
      <p>按 ALAS 的 OnePush 格式填写。已保存的密钥不会回显，保存将替换当前配置的通知设置。</p>
      <label>通知配置<textarea rows={7} spellCheck={false} value={value} placeholder="provider: null"
        autoComplete="off" onChange={e => setValue(e.target.value)}/></label>
      <Feedback store={store}/>
    </div>
  </Dialog>
}
