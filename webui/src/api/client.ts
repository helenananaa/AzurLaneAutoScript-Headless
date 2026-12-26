import type { Action, Change, Settings, Bootstrap } from './types'

function hostRoute(){
  const params=new URLSearchParams(location.search)
  const selected=params.get('host')
  const devices=params.get('devices')
  const profile=!location.pathname.startsWith('/alas/') && selected && /^[a-f0-9]{16}$/.test(selected)?selected:''
  return {profile,hardware:devices==='local'?'':devices && /^[a-f0-9]{16}$/.test(devices)?devices:profile}
}
export let remoteId = hostRoute().profile
const endpoint = (id:string) => id ? './api/remote/' + id + '/' : './api/'
export let apiBase = endpoint(remoteId)
// The profile owns the API session. Browsing another device library never replaces it.
export let deviceHost = hostRoute().hardware
const deviceListeners=new Set<()=>void>()
export function subscribeDeviceHost(listener:()=>void){
  deviceListeners.add(listener)
  return ()=>{deviceListeners.delete(listener)}
}
function setDeviceHost(host:string){
  deviceHost=host
  deviceListeners.forEach(listener=>listener())
}
export function commitDeviceRoute(host:string){
  const url=new URL(location.href)
  if(host===remoteId)url.searchParams.delete('devices')
  else url.searchParams.set('devices',host||'local')
  history.replaceState(history.state,'',url)
  setDeviceHost(host)
}
window.addEventListener('popstate',()=>{
  // A history entry predating an in-page switch may belong to a different
  // backend. Re-establish that entry's session before offering any controls.
  const {profile,hardware}=hostRoute()
  if(profile!==remoteId)location.reload()
  else if(hardware!==deviceHost)setDeviceHost(hardware)
})
export function hostUrl(profileHost:string, path:string, hardware=profileHost) {
  const params = new URLSearchParams()
  if (profileHost) params.set('host',profileHost)
  if (hardware!==profileHost) params.set('devices',hardware||'local')
  return './'+(params.size?'?'+params:'')+'#'+path
}
// Commit the route only after the matching host, profile and snapshot are ready.
// Hash-router navigation keeps the document alive, including its loaded chunks.
export function commitProfileRoute(target:string,path:string) {
  const hardware=path.endsWith('/device')||path.endsWith('/settings')?deviceHost:target
  if(target!==remoteId || hardware!==deviceHost){
    history.replaceState(history.state,'',hostUrl(target,path,hardware))
    remoteId=target
    apiBase=endpoint(target)
    deviceHost=hardware
  }
}
export const localDevices = './#/i/0/device'
export async function request<T>(path: string, signal?: AbortSignal, session?: string, body?: object, desktop: boolean | string = false): Promise<T> {
  const headers = new Headers({ 'X-ALAS-Client': '1' })
  if (session) {
    headers.set('X-ALAS-Session', session)
    headers.set('Content-Type', 'application/json')
    if (body && 'action' in body && (body.action === 'save' || body.action === 'uploadConfig')) headers.set('X-ALAS-Bulk', '1')
  }
  const res = await fetch((typeof desktop==='string' ? endpoint(desktop) : desktop ? './api/' : apiBase) + path, {
    method: body ? 'POST' : 'GET',
    mode: 'same-origin',
    cache: 'no-store',
    headers,
    signal: signal ?? AbortSignal.timeout(body ? 30000 : 8000),
    body: body ? JSON.stringify(body) : undefined,
  })
  const result = await res.json()
  if (!res.ok) throw new Error(result.message || '服务未能完成请求')
  return result
}
export const bootstrap = () => request<Bootstrap>('bootstrap')
export const readSettings = (id: number, rev: string, signal: AbortSignal) =>
  request<Settings>('settings/' + id + '?revision=' + encodeURIComponent(rev), signal)
export const execute = (session: string, id: number, revision: string, action: Action, changes: Change[]) =>
  request<{ message: string; revision?: string }>('action/' + id, undefined, session, {
    revision,
    action,
    confirmed: true,
    changes,
  })
