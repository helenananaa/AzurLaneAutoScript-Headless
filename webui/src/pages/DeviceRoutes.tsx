import { lazy, Suspense, useEffect, useLayoutEffect, useState, useContext, createContext, useSyncExternalStore } from 'react'
import { useSetup, type Setup, type SetupStore } from '../api/setup'
import { commitDeviceRoute, deviceHost, request, subscribeDeviceHost } from '../api/client'
import { HostSelector } from '../components/HostSelector'
import { DeviceHeader } from '../components/DeviceHeader'
import { SetupPending } from '../components/ConnectionFields'
import { useLocation, useSearchParams } from 'react-router-dom'

// Keep host deployment and Android setup out of the initial ALAS task view.
const Devices = lazy(() => import('./InstanceDevice').then(page => ({ default:page.DevicePage })))
const Settings = lazy(() => import('./InstanceDevice').then(page => ({ default:page.SettingsPage })))
const Diagnostics = lazy(() => import('./Diagnostics'))

export type DevicePreview = Map<string,Setup>
export const PreviewContext=createContext<DevicePreview|undefined>(undefined)

function Hardware({settingsProfile,host,fresh,onBusy,retry}:{
  settingsProfile?:SetupStore;host:string;fresh?:boolean;onBusy?:(busy:boolean)=>void
  retry?:()=>void
}){
  const preview=useContext(PreviewContext)
  const setup=useLocation().pathname==='/setup'
  const [session,setSession]=useState('')
  const [failure,setFailure]=useState('')
  // Always open the selected hardware library with its own host session.
  // A profile-view can be unavailable, stale or belong to a different host.
  const other=useSetup(session,undefined,host,undefined,true)
  useEffect(()=>{
    const controller=new AbortController()
    request<{session:string}>('bootstrap',AbortSignal.any([controller.signal,AbortSignal.timeout(10000)]),undefined,undefined,host)
      .then(data=>setSession(data.session))
      .catch(e=>{if(!controller.signal.aborted)setFailure(e.message)})
    return ()=>controller.abort()
  },[host])
  const busy=!!other.data&&other.busy
  useLayoutEffect(()=>onBusy?.(busy),[onBusy,busy])
  useEffect(()=>{
    if(other.data)preview?.set(host,other.data)
  },[preview,host,other.data])
  // During a switch the device list stays in place. Only a fresh, scoped
  // response can enable actions; old closures and command handlers are never reused.
  const last=preview?.get(host)
  const previous=!settingsProfile&&!fresh&&!failure&&!other.error&&!last?.job?.busy?last:undefined
  const current=other.data?{...other,data:other.data}:undefined
  const store=current??(previous?{...other,data:previous,busy:true,message:'正在刷新设备信息…'}:undefined)
  if(!store){
    const error=failure||other.error
    const message=<p role="status">{error||'正在读取所选主机的设备…'}
      {error&&retry&&<button className="text-button" onClick={retry}>重试</button>}</p>
    return settingsProfile?<div className="instance-page hardware"><HostSelector busy={false} viewHost={host}/>{message}</div>
      :<><DeviceHeader refreshing={!error}/>{message}</>
  }
  return <Suspense fallback={<SetupPending error=""/>}>
    {settingsProfile?<Settings store={store} profile={settingsProfile}/>:<Devices store={store} setup={setup} refreshing={!current}/>}
  </Suspense>
}

function useDeviceHost(){
  return useSyncExternalStore(subscribeDeviceHost,()=>deviceHost)
}

export function DevicePage() {
  const host=useDeviceHost()
  const [busy,setBusy]=useState(false)
  const [connection,setConnection]=useState({version:0,fresh:false})
  function select(id:string,reconnected:boolean){
    setConnection(old=>({version:old.version+1,fresh:reconnected}))
    commitDeviceRoute(id)
  }
  return <div className="instance-page hardware">
    <HostSelector busy={busy} viewHost={host} onView={select}/>
    <Hardware key={host+':'+connection.version} host={host} fresh={connection.fresh}
      retry={()=>select(host,true)} onBusy={setBusy}/>
  </div>
}
export function SettingsPage({store}: {store: SetupStore}) {
  const host=useDeviceHost()
  const [params]=useSearchParams()
  if(params.get('tab')==='diagnostics')return <Suspense fallback={<p role="status">正在读取日志…</p>}>
    <Diagnostics profile={store} initial={host}/>
  </Suspense>
  return <Hardware key={host} host={host} settingsProfile={store}/>
}
