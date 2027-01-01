import { useCallback, useEffect, useRef, useState } from 'react'
import { request, remoteId } from './client'
import { useProfileDirectory, type Activation } from './profiles'

export type Source = 'image' | 'observer' | 'game' | 'adb' | 'mirror' | 'sdk' | 'kvm' | 'mumu' | 'mumuGuest' | 'enImage' | 'enGame' | 'obb'
export type Client = 'cn' | 'en'
export type Kind = 'avd' | 'redroid' | 'kvm' | 'adb' | 'mumu' | 'project'
export type Action = 'start' | 'stop' | 'restart' | 'check' | 'benchmark' | 'launch' | 'mirror' | 'login'
  | 'finishLogin' | 'enterGame' | 'enable' | 'restore' | 'installGame' | 'importGame' | 'resources' | 'prepare' | 'forget' | 'copyUpgrade'
export type Host = {
  native?: boolean
  locations?: {id:string;label:string}[]
  distros: string[]
  distro: string
  projects: { name: string; port: number; state: string; dockerDigest?: string }[]
  port?: number
  available: Kind[]
  reasons: Partial<Record<Kind, string>>
  kvmDownload?: boolean
  sdkDownload?: boolean
  kvmImageDownload?: boolean
}
export type ClientState = {
  installed: boolean | null; null: boolean; driverRefused: boolean; routingKnown: boolean
  supported: boolean; recover?: boolean; report: Setup['report']
}
export type Machine = ClientState & {
  occupiedBy?: string
  sshPort?: number
  sshStatus?: string
  windowError?: string; androidVersion?: string; clients: Record<Client, ClientState>; loginClient: Client | null
  id: string; name: string; kind: Kind; serial: string; client: Client; project: string; distro: string
  pending: boolean; canBoot: boolean; online: boolean | null; index: number | null; login: boolean; managed: boolean
}
export type Connection = {
  device: string
  autoStart: boolean
  backend: string
  package: string
  serial: string
  project: string
  distro: string
  loginServer: string
  server: string
  local: boolean
  pending: boolean
  cleanup: boolean
  notification: boolean
}
export type Setup = {
  remoteName?: string
  profileVersion?: string
  profileView?: number
  active: string
  profiles: { id: string; name: string }[]
  profileStates?: import('./types').ProfileStates
  anyRunning?: boolean
  revision: string
  connection: Connection | null
  devices: { serial: string; state: 'device' | 'offline' | 'unauthorized' | 'published' }[]
  problem: string
  imported: { id: string; name: string }
  platforms: Host | null
  candidates: {name: string; online: boolean; index: number; serial: string; version: string}[]
  machines: Machine[]
  storage: {id:string; name:string}
  running: boolean
  job: { id: string; action: string; operation?:Action; target?:string; busy: boolean; success: boolean; message: string } | null
  report: {
    ready: boolean
    at?: string
    action: string
    state: string
    message: string
    steps: { title: string; text: string }[]
  } | null
  assets: Record<Source, boolean> & {
    desktopVersion?: string
    linux?: boolean
    alas: boolean
    python: boolean
    powershell: boolean
    files: Partial<Record<Source, string>>
    enServers: {id:string;label:string}[]
    servers: { id: string; label: string }[]
  }
}
export type Operation =
  | { action: 'uploadConfig'; name:string; data:object }
  | { action: 'incoming'; kind:string; token:string }
  | { action: 'pick'; kind: Source | 'config' | 'folder' }
  | { action: 'import'; name: string }
  | { action: 'switch' | 'deleteProfile'; id: string }
  | { action: 'inventory'; distro?: string }
  | { action: 'template'; name: string; mode: 'default' | 'import' | 'copy'; importId?: string; source?: string }
  | { action: 'edit'; name: string }
  | { action: 'bind'; device?: string; serial?: string; server: string; client: Client | 'auto'; cleanup: boolean; autoStart: boolean }
  | { action: 'notify'; value: string }
  | { action: 'machine'; kind: Kind; name:string; client:Client|'auto'; image?:'auto'|'standard'|'translated'; serial?:string; index?:number;
      port?:number; project?:string; folder?:string; distro?:string; game?:boolean; null?:boolean; source?:string; reuse?:boolean; downloadSdk?:boolean }
  | { action:'manage'; operation:Action; target:string; client:Client; source?:string }
  | { action:'download'; kind:'game' | 'enGame' | 'mirror' | 'sdk' }
  | { action:'scan' | 'prepare' }

export function useSetup(session: string, workspace?: string, hostId = remoteId, initial?:Activation, library=false) {
  const [data, setData] = useState<Setup|undefined>(initial?.setup)
  const prepared=useRef(!!initial && !initial.setup.job?.busy)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const lock = useRef(false)
  const life = useRef<AbortController | undefined>(undefined)
  const previousWorkspace = useRef(workspace)

  const refresh = useCallback(async (jobId?: string, view?:AbortSignal) => {
    const controller = life.current
    if (!controller || controller.signal.aborted) return
    const signal=view?AbortSignal.any([controller.signal,view]):controller.signal
    for (;;) {
      const state = await request<Setup>('setup', AbortSignal.any([signal, AbortSignal.timeout(15000)]), undefined, undefined, hostId)
      if (signal.aborted) return
      setData(state)
      if(library && !state.job?.busy){
        window.dispatchEvent(new CustomEvent('alas-inventory',{detail:{hostId,state}}))
      }
      const job = state.job
      if (jobId && job?.id !== jobId) throw Error('另一个页面已更新实例，请检查最新状态。')
      if (!job?.busy) {
        if (jobId && job) {
          if (!job.success) throw Error(job.message)
          setMessage(job.message)
        }
        return state
      }
      await new Promise((resolve) => window.setTimeout(resolve, 500))
      if (signal.aborted) return
    }
  }, [hostId,library])

  useEffect(()=>{
    if(library||!session||initial?.offline)return
    function updated(event:Event){
      const {hostId:owner,state}=(event as CustomEvent<{hostId:string;state:Setup}>).detail
      if(owner===hostId&&!lock.current)setData(old=>old?.active===state.active?state:old)
    }
    window.addEventListener('alas-inventory',updated)
    return ()=>window.removeEventListener('alas-inventory',updated)
  },[library,hostId,session])

  useEffect(() => {
    if(initial?.offline)return
    const controller = (life.current = new AbortController())
    if (prepared.current)prepared.current=false
    else if (session) void refresh().catch(e => {
      if (!controller.signal.aborted) setError((e as Error).message)
    })
    return () => controller.abort()
  }, [refresh, session])

  useEffect(() => {
    if (previousWorkspace.current === workspace) return
    previousWorkspace.current = workspace
    // The initiating tab already fetches the final state in run(). Other
    // windows must fetch it when their live channel changes under them.
    if (session && workspace && data && data.active !== workspace && !lock.current) {
      const controller = life.current
      void refresh().catch(e => {
        if (!controller?.signal.aborted) setError((e as Error).message)
      })
    }
  }, [workspace, session, data?.active, refresh])

  useEffect(()=>{
    if(!session || !data || busy || data.job?.busy)return
    if(!library&&!data.machines.some(m=>m.login) && data.job?.operation!=='mirror')return
    const timer=window.setTimeout(()=>{if(!lock.current)void refresh().catch(()=>undefined)},library&&!data.anyRunning?5000:2000)
    return ()=>window.clearTimeout(timer)
  },[session,data,busy,refresh,library])
  async function run(action: Operation) {
    if (!session || !data || data.job?.busy || lock.current) return
    lock.current = true
    setBusy(true)
    setError('')
    setMessage('')
    try {
      if (hostId && action.action==='pick' && ['observer','image','enImage','game','enGame','obb'].includes(action.kind)) {
        const boot=await request<{session:string}>('bootstrap',undefined,undefined,undefined,true)
        const receipt=await request<{id:string}>('hosts',undefined,boot.session,{action:'transfer',id:hostId,media:action.kind},true)
        while (!life.current?.signal.aborted) {
          const {job}=await request<{job?:{id:string;busy:boolean;success:boolean;message:string;token?:string}}>('hosts',undefined,undefined,undefined,true)
          if(!job||job.id!==receipt.id)throw Error('传输任务已变化，请刷新。')
          setMessage(job.message)
          if(!job.busy){
            if(!job.success)throw Error(job.message)
            if(!job.token)return
            action={action:'incoming',kind:action.kind,token:job.token}
            break
          }
          await new Promise(resolve=>window.setTimeout(resolve,700))
        }
        if(action.action==='pick')return
      }
      const job = await request<{ id: string }>('setup', undefined, session, { ...action, revision: data.revision }, hostId)
      return await refresh(job.id)
    } catch (e) {
      if (life.current?.signal.aborted) return
      setError((e as Error).message)
      await refresh().catch(() => undefined)
    } finally {
      lock.current = false
      setBusy(false)
    }
  }
  async function cancelLogin() {
    if (!data?.job?.busy || (data.job.operation || data.job.action) !== 'enterGame' || !session) return
    try {
      await request('setup', undefined, session, { action: 'cancelLogin', id: data.job.id, revision: data.revision }, hostId)
    } catch (e) {
      setError((e as Error).message)
    }
  }
  return {
    hostId, directory:useProfileDirectory(library?undefined:data,hostId,session,initial?.groups), data, run, error, refresh, cancelLogin, clear: () => { setMessage(''); setError('') },
    message: data?.job?.busy ? data.job.message : message,
    offline: !!initial?.offline || (!!hostId && !!data && !session),
    busy: !session || busy || !!data?.job?.busy,
  }
}

export type SetupStore = ReturnType<typeof useSetup> & { data: Setup }
