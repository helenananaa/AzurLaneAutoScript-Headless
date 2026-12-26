import { lazy, Suspense, useEffect, useLayoutEffect, useState, useContext, createContext, useSyncExternalStore, type MutableRefObject } from 'react'
import { useSetup, type Setup, type SetupStore } from '../api/setup'
import { commitDeviceRoute, deviceHost, request, subscribeDeviceHost } from '../api/client'
import { HostSelector } from '../components/HostSelector'
import { DeviceHeader } from '../components/DeviceHeader'
import { SetupPending } from '../components/ConnectionFields'
import { useSearchParams } from 'react-router-dom'

// Keep host deployment and Android setup out of the initial ALAS task view.
const Devices = lazy(() => import('./InstanceDevice').then(page => ({ default:page.DevicePage })))
const Settings = lazy(() => import('./InstanceDevice').then(page => ({ default:page.SettingsPage })))
const Diagnostics = lazy(() => import('./Diagnostics'))

export type DevicePreview = {host:string;data:Setup}
export const PreviewContext=createContext<MutableRefObject<DevicePreview|undefined>|undefined>(undefined)

function Hardware({profile,host,settings=false,fresh,onBusy,revisit=false,retry}:{
  profile:SetupStore;host:string;settings?:boolean;fresh?:boolean;onBusy?:(busy:boolean)=>void
  revisit?:boolean;retry?:()=>void
}){
  const preview=useContext(PreviewContext)
  const [session,setSession]=useState(()=>fresh?'':profile.directory.hosts.find(h=>h.id===host&&h.ready)?.session??'')
  const [failure,setFailure]=useState('')
  const separate=host!==profile.hostId
  const [checking,setChecking]=useState(()=>!separate&&revisit&&!profile.busy)
  const refresh=profile.refresh
  useEffect(()=>{
    if(!checking)return
    const controller=new AbortController()
    void refresh(undefined,controller.signal)
      .then(()=>{if(!controller.signal.aborted)setChecking(false)})
      .catch(e=>{if(!controller.signal.aborted)setFailure(e.message)})
    return ()=>controller.abort()
  },[checking,refresh])
  const other=useSetup(separate?session:'',undefined,host)
  useEffect(()=>{
    if(!separate||session)return
    const controller=new AbortController()
    request<{session:string}>('bootstrap',AbortSignal.any([controller.signal,AbortSignal.timeout(10000)]),undefined,undefined,host)
      .then(data=>setSession(data.session))
      .catch(e=>{if(!controller.signal.aborted)setFailure(e.message)})
    return ()=>controller.abort()
  },[separate,session,host])
  const busy=separate?!!other.data&&other.busy:profile.busy
  useLayoutEffect(()=>onBusy?.(busy),[onBusy,busy])
  useEffect(()=>{
    // The profile's own store remains mounted. Keep the last separate library
    // for a read-only preview when switching back to it.
    if(preview && other.data)preview.current={host,data:other.data}
  },[preview,host,other.data])
  // During a switch the device list stays in place. Only a fresh, scoped
  // response can enable actions; old closures and command handlers are never reused.
  const last=preview?.current
  const previous=!fresh&&!failure&&!other.error&&last?.host===host&&!last.data.job?.busy?last.data:undefined
  const current=separate?(other.data?{...other,data:other.data}:undefined):checking&&!profile.busy?undefined:profile
  const cached=separate?previous:profile.data
  const store=current??(!failure&&cached?{...other,data:cached,busy:true,message:'正在刷新设备信息…'}:undefined)
  if(!store){
    const error=failure||other.error
    const message=<p role="status">{error||'正在读取所选主机的设备…'}
      {error&&retry&&<button className="text-button" onClick={retry}>重试</button>}</p>
    return settings?<div className="instance-page hardware"><HostSelector busy={false} viewHost={host}/>{message}</div>
      :<><DeviceHeader refreshing={!error}/>{message}</>
  }
  return <Suspense fallback={<SetupPending error=""/>}>
    {settings?<Settings store={store} profile={profile}/>:<Devices store={store} profile={profile} refreshing={!current}/>}
  </Suspense>
}

function useDeviceHost(){
  return useSyncExternalStore(subscribeDeviceHost,()=>deviceHost)
}

export function DevicePage({store}: {store: SetupStore}) {
  const host=useDeviceHost()
  const [busy,setBusy]=useState(false)
  const [connection,setConnection]=useState({version:0,fresh:false})
  function select(id:string,reconnected:boolean){
    setConnection(old=>({version:old.version+1,fresh:reconnected}))
    commitDeviceRoute(id)
  }
  return <div className="instance-page hardware">
    <HostSelector busy={busy} viewHost={host} onView={select}/>
    <Hardware key={host+':'+connection.version} host={host} fresh={connection.fresh} profile={store}
      revisit={connection.version>0} retry={()=>select(host,true)} onBusy={setBusy}/>
  </div>
}
export function SettingsPage({store}: {store: SetupStore}) {
  const host=useDeviceHost()
  const [params]=useSearchParams()
  if(params.get('tab')==='diagnostics')return <Suspense fallback={<p role="status">正在读取日志…</p>}>
    <Diagnostics profile={store} initial={host}/>
  </Suspense>
  return <Hardware key={host} host={host} profile={store} settings/>
}
