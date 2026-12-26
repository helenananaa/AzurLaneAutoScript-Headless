/* Adapted wess09/AzurPilot frontend/src/app/App.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-23 */
import { useState, useEffect, createContext, useContext } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { ArrowLeft, Copy, FilePlus2, FolderOpen, MonitorSmartphone, Plus, Settings2 } from 'lucide-react'
import { bootstrap, hostUrl, localDevices, remoteId } from '../api/client'
import { useSetup, type Setup, type SetupStore } from '../api/setup'
import { InstanceTabs } from '../components/InstanceTabs'
import { atHost, profileKey, routeProfile, type Activation } from '../api/profiles'
import { BrandIcon, ObserverZero } from '../components/Brand'
import { Feedback, SetupPending } from '../components/ConnectionFields'
import { Dialog } from '../components/Dialog'
import { Input } from '../components/ui/input'
import { Select } from '../components/Select'
import { DevicePage, SettingsPage } from './DeviceRoutes'

export const Desktop = createContext<SetupStore | undefined>(undefined)
export function useDesktop() { return useContext(Desktop) }
export function useDesktopStore(session: string, workspace?: string, initial?:Activation): SetupStore | undefined {
  const store = useSetup(session, workspace, remoteId, initial)
  return store.data ? { ...store, data: store.data } : undefined
}

// AP's CreateInstance dialog with ALAS' three initial sources. A local file
// picker supplies a short-lived import ID, never an arbitrary path from HTTP.
export function CreateProfile({store, close}: {store:SetupStore; close:()=>void}) {
  const [target, setTarget] = useState('')
  return <ProfileForm key={target} originStore={store} close={close} target={target} select={setTarget}/>
}

function ProfileForm({originStore,close,target,select}:{
  originStore:SetupStore; close:()=>void; target:string; select:(host:string)=>void
}) {
  const navigate = useNavigate()
  const [session,setSession]=useState('')
  const [failure,setFailure]=useState('')
  const across=target!==originStore.hostId
  useEffect(()=>{
    if(!across)return
    let active=true
    atHost<{session:string}>(target,'bootstrap').then(info=>{if(active)setSession(info.session)})
      .catch(e=>{if(active)setFailure(e.message)})
    return ()=>{active=false}
  },[across,target])
  const other=useSetup(session,undefined,target)
  const store=across&&other.data?{...other,data:other.data,directory:originStore.directory}:originStore
  const loading=across&&!other.data
  const {data, run} = store
  const busy=!loading&&store.busy
  const [name, setName] = useState('')
  const [mode, setMode] = useState<'default' | 'import' | 'copy'>('default')
  const choices=store.directory.profiles
  const [copying,setCopying]=useState(false)
  const [source, setSource] = useState(data.active?store.hostId+'/'+data.active:'')
  const [importFile, setImportFile] = useState('')
  const [importId, setImportId] = useState('')
  const duplicate = choices.some(p => p.name.toLowerCase() === name.trim().toLowerCase())
  const enabled = !loading && !busy && !copying && !data.running && !!name.trim() && !duplicate &&
    (mode === 'default' || (mode === 'import' ? !!importId : !!source))
  const [fileError,setFileError]=useState('')
  async function chooseImport() {
    setFileError('')
    let next
    if(target || data.assets.linux){
      const input=document.createElement('input')
      input.type='file'
      input.accept='.json'
      const file=await new Promise<File|undefined>(resolve=>{
        input.onchange=()=>resolve(input.files?.[0])
        input.oncancel=()=>resolve(undefined)
        input.click()
      })
      if(!file)return
      try{
        if(file.size>1048576)throw Error()
        const config=JSON.parse((await file.text()).replace(/^\uFEFF/, ''))
        const emulator=config.Alas.Emulator
        config.Alas.Emulator={PackageName:emulator.PackageName}
        delete config.Alas.EmulatorInfo
        delete config.Alas.DropRecord
        if(config.Alas.Error)delete config.Alas.Error.OnePushConfig
        next=await run({action:'uploadConfig',name:file.name,data:config})
      }catch{setFileError('请使用不超过 1 MB 的 ALAS 任务 JSON。');return}
    }else next=await run({action:'pick',kind:'config'})
    if (next?.imported.id && next.imported.id !== data.imported.id) {
      setImportFile(next.imported.name)
      setImportId(next.imported.id)
      setName(current => current || next.imported.name.replace(/\.json$/i,'').slice(0,32))
    }
  }
  async function create() {
    if (!enabled) return
    const origin=choices.find(p=>profileKey(p)===source)
    if(mode==='copy' && origin && origin.host!==store.hostId){
      setCopying(true);setFileError('')
      try{
        const from=await atHost<Setup>(origin.host,'setup')
        await routeProfile(store.hostId,origin.host,origin.id,from,data,{copyName:name.trim()})
      }catch(e){setFileError((e as Error).message);setCopying(false)}
      return
    }
    const next = await run({action:'template', name:name.trim(), mode,
      source: mode === 'copy' ? origin?.id : undefined, importId: mode === 'import' ? importId : undefined})
    if (next?.active) {
      if(across)location.assign(hostUrl(target,'/i/0/task/Alas'))
      else { close(); navigate('/i/0/task/Alas', {replace:true}) }
    }
  }
  const title = <>{!data.profiles.length && <ObserverZero size={56} />}新建配置</>
  return <Dialog title={title} close={close} busy={busy||copying} className="profile-create"
    footer={<><button className="button secondary" disabled={busy} onClick={close}>取消</button>
      <button className="button primary" type="submit" form="create-profile" disabled={!enabled}>创建</button></>}>
    <form id="create-profile" className="form-stack" onSubmit={e => {e.preventDefault(); void create()}}>
      {store.directory.hosts.length>1&&<label>调度位置<Select aria-label="调度位置" value={target}
        disabled={copying||(!loading&&busy)} onChange={e=>select(e.target.value)}>
        <option value="">本机调度 · 本地、WSL 或 SSH 实例</option>
        {store.directory.hosts.filter(h=>h.id).map(h=><option key={h.id} value={h.id} disabled={!h.ready}>
          {h.name} · {h.ready?'独立调度':'未连接'}</option>)}
      </Select></label>}
      {loading&&<p role="status">{failure||other.error||'正在读取调度主机…'}</p>}
      <label>配置名称<Input autoFocus required value={name} maxLength={32} placeholder="例如 日常、活动"
        onChange={e => setName(e.target.value)}/></label>
      {duplicate && <span role="alert" className="setup-note bad">配置名称已存在。</span>}
      <fieldset className="profile-modes">
        <legend>创建方式</legend>
        {([['default','使用默认配置',FilePlus2],['import','导入外部配置',FolderOpen],['copy','复制现有配置',Copy]] as const)
          .map(([key,label,Icon]) => <label key={key} data-checked={mode === key}>
            <input type="radio" name="mode" checked={mode===key} onChange={() => {store.clear();setMode(key)}}
              disabled={busy || key==='copy' && !choices.length}/><Icon size={16}/>{label}
          </label>)}
      </fieldset>
      {mode==='copy' && <label>来源配置<Select aria-label="来源配置" value={source} onChange={e=>setSource(e.target.value)}>
        {!source&&<option value="">选择来源配置</option>}
        {choices.map(p=><option key={profileKey(p)} value={profileKey(p)} disabled={!p.online}>{p.name}{store.directory.hosts.length>1?' · '+p.label:''}</option>)}
      </Select></label>}
      {mode==='import' && <button type="button" className="button secondary" disabled={loading||busy}
        onClick={()=>void chooseImport()}><FolderOpen size={16}/>{importFile || '选择 ALAS 配置文件 (.json)'}</button>}
      {mode!=='default'&&fileError&&<p role="alert" className="setup-note bad">{fileError}</p>}
      {mode!=='default' && <p className="muted">复制任务参数与排期。设备、登录和通知另行设置。</p>}
      {!loading&&data.running && <p>请停止当前调度后切换配置。</p>}
      {!loading&&<Feedback store={store}/>}
    </form>
  </Dialog>
}

export function SetupPage() {
  const [session,setSession]=useState('')
  const [problem,setProblem]=useState('')
  const [params,setParams]=useSearchParams()
  const [show,setShow]=useState(!params.has('page'))
  const store = useSetup(session)
  const page = params.get('page')
  useEffect(()=>{
    bootstrap().then(info => {
      if (info.standalone) setSession(info.session)
      else setProblem('请通过独立版 ALAS 打开配置管理。')
    }).catch(e=>setProblem(e.message))
  },[])
  if (!store.data) return <SetupPending error={problem || store.error}/>
  const desktop={...store,data:store.data}
  return <Desktop.Provider value={desktop}><div className="desktop-empty">
    <header className="topbar">
      <Link className="brand-title" to={store.data.active ? '/i/0/overview' : '/setup?page=home'}>
        <BrandIcon size={28} />ALAS Headless</Link>
      {remoteId&&<a href={localDevices} className="remote-home" title="返回本机，远端调度继续运行">
        <ArrowLeft size={14}/><span>{store.data.remoteName || '远程主机'} · 返回本机</span></a>}
      <div className="top-actions">
        <button className="button subtle" onClick={()=>{store.clear();setShow(true)}}><Plus size={16}/>新建配置</button>
        <button className="button subtle" onClick={()=>{store.clear();setParams({page:'devices'})}}>
          <MonitorSmartphone size={16}/>实例管理</button>
        <button className="button subtle" onClick={()=>{store.clear();setParams({page:'settings'})}}>
          <Settings2 size={16}/>软件设置</button>
      </div>
    </header>
    {!!store.directory.profiles.length&&<InstanceTabs standalone instances={[]} hideCreate/>}
    <main>{page==='devices' ? <DevicePage/> : page==='settings' ? <SettingsPage store={desktop}/> :
      <section className="no-config">
        <ObserverZero size={104} />
        <h1>ALAS 配置</h1>
        {store.data.active ? <Link className="button primary" to="/i/0/tasks">返回任务管理</Link> : <>
          <p>可以先配置任务，稍后再连接模拟器。</p>
          <button className="button primary" onClick={()=>{store.clear();setShow(true)}}><Plus size={16}/>新建配置</button>
          <button className="text-button" onClick={()=>setParams({page:'devices'})}>管理模拟器</button></>}
      </section>}
    </main>
    {show && <CreateProfile store={desktop} close={()=>{setShow(false); store.clear()}}/>}
  </div></Desktop.Provider>
}
