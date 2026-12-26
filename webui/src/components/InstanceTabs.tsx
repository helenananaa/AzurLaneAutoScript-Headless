/* Adapted wess09/AzurPilot frontend/src/components/InstanceTabs.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-20 */
import { useContext, useRef, useLayoutEffect, useState, type ComponentType } from 'react'
import { CreateProfile, useDesktop } from '../pages/InstanceSetup'
import { useNavigate, NavLink, useLocation, matchPath, useParams } from 'react-router-dom'
import { LoaderCircle, AlertTriangle, Plus, X } from 'lucide-react'
import { Dialog } from './Dialog'
import type { Status, Instance } from '../api/types'
import { statusLabel } from '../api/session'
import { ActivateProfile, loadProfile, profileKey, selectProfile, type Profile } from '../api/profiles'
import { HostSelector } from './HostSelector'
type StatusIconProps = { className?: string; size?: number; 'aria-hidden'?: boolean | 'true' | 'false' }
type StatusIconType = ComponentType<StatusIconProps>

/** 运行中状态的静态圆角三角形图标（与待命圆点同级体量，不触发逐帧动画重绘）。 */
function StatusRunning({ className, size = 14, ...props }: StatusIconProps) {
  return (
    <svg
      className={`lucide lucide-play ${className ?? ''}`}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="currentColor"
      aria-hidden="true"
      {...props}
    >
      <path d="M7.5 6.5a1.5 1.5 0 0 1 2.26-1.29l9.2 5.5a1.5 1.5 0 0 1 0 2.58l-9.2 5.5A1.5 1.5 0 0 1 7.5 17.5z" />
    </svg>
  )
}

/** 待命状态的小圆点图标。 */
function StatusDot({ className, size = 14, ...props }: StatusIconProps) {
  return (
    <svg
      className={`lucide lucide-dot ${className ?? ''}`}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="currentColor"
      aria-hidden="true"
      {...props}
    >
      <circle cx="12" cy="12" r="5" />
    </svg>
  )
}

/** 图标随状态换：运行用静态三角形，更新用圆弧加载，出错与停下的静态。 */
const STATUS_ICON: Record<Status, StatusIconType> = {
  running: StatusRunning,
  starting: LoaderCircle,
  stopping: LoaderCircle,
  stopped: StatusDot,
  idle: StatusDot,
  error: AlertTriangle,
  unknown: AlertTriangle,
  failed: AlertTriangle,
  foreign: AlertTriangle,
}
export function InstanceTabs({ instances, standalone, pending, hideCreate }: { instances: Instance[]; standalone?: boolean; pending?: boolean; hideCreate?:boolean }) {
  const store = useDesktop()
  const activate=useContext(ActivateProfile)
  const [creating,setCreating] = useState(false)
  const [switching,setSwitching] = useState('')
  const [deleting,setDeleting] = useState<Profile>()
  const [offline,setOffline] = useState<Profile>()
  const [problem,setProblem] = useState('')
  const profiles=store?.directory.profiles||[]
  const blocked = !store || store.busy || pending || store.data.running
  const navigate = useNavigate()
  const { instance } = useParams()
  const { pathname } = useLocation()
  const suffix = matchPath('/i/:instance/*', pathname)?.params['*'] || 'overview'
  const tabs = useRef<HTMLDivElement>(null)
  const activeTab = useRef<HTMLAnchorElement>(null)
  useLayoutEffect(() => {
    const bar = tabs.current
    if (!bar) return
    const active = activeTab.current ?? bar.querySelector<HTMLElement>('.profile-tab.current')
    if (!active) return
    const reveal = () => {
      const track = bar.getBoundingClientRect()
      const tab = active.getBoundingClientRect()
      if (tab.left < track.left) bar.scrollLeft += tab.left - track.left
      else if (tab.right > track.right) bar.scrollLeft += tab.right - track.right
    }
    reveal()
    const resize = new ResizeObserver(reveal)
    resize.observe(bar)
    return () => resize.disconnect()
  }, [instance, instances.length, store?.data.active, profiles.length])
  useLayoutEffect(() => {
    const bar = tabs.current
    if (!bar || !standalone) return
    const scroll = (event:WheelEvent) => {
      if (event.ctrlKey || event.shiftKey || event.deltaX || !event.deltaY || bar.scrollWidth<=bar.clientWidth) return
      const before = bar.scrollLeft
      bar.scrollLeft += event.deltaY * (event.deltaMode === 1 ? 16 : 1)
      if (bar.scrollLeft !== before) event.preventDefault()
    }
    bar.addEventListener('wheel',scroll,{passive:false})
    return () => bar.removeEventListener('wheel',scroll)
  }, [standalone])
  async function choose(profile:Profile){
    if(!store)return
    setProblem('')
    store.clear()
    if(!profile.online){setOffline(profile);return}
    setSwitching(profileKey(profile))
    const shell=tabs.current?.closest<HTMLElement>('.app-shell')
    if(shell)shell.inert=true
    try {
      if(activate){
        const view=await loadProfile(profile,store.directory.hosts,pathname)
        if(view){
          activate(profile.host,pathname,view)
          return
        }
      }
      if(profile.host===store.hostId)await store.run({action:'switch',id:profile.id})
      else await selectProfile(profile,pathname.startsWith('/setup')?'/i/0/tasks':pathname)
    }catch(e){setProblem((e as Error).message)}
    finally{
      if(shell)shell.inert=false
      setSwitching('')
    }
  }
  return (
    <div className={'instance-tabs' + (standalone ? ' profile-tabs' : '')} ref={tabs} role="navigation" aria-label={standalone ? "切换配置" : "切换实例"}>
      {standalone && store ? profiles.map(profile => {
        const here=profile.host===store.hostId
        const active = here && profile.id === store.data.active
        const disabled = !!switching || (here ? blocked : !!pending || store.busy)
        const name = profiles.some(p=>p.name===profile.name && p.host!==profile.host)
          ? profile.name+' · '+profile.label : profile.name
        return <div key={profileKey(profile)}
          className={'instance-tab profile-tab ' + (active ? (instances[0]?.status ?? '') + ' current' : '')}
          data-switching={switching===profileKey(profile) || undefined}>
          <button type="button" className="profile-switch"
            disabled={active || disabled} aria-current={active ? 'page' : undefined}
            title={disabled && !active ? '等待当前操作完成后可切换' : profile.name+' · '+profile.label+(profile.online?'':' · 未连接')}
            onClick={()=>void choose(profile)}>
            {switching===profileKey(profile) ? <LoaderCircle className="instance-tab-icon" aria-hidden="true"/> :
              <StatusDot className="instance-tab-icon" size={14}/>}
            <span className="instance-tab-name">{name}{!profile.online?" · 离线":""}</span>
          </button>
          <button type="button" className="profile-delete" disabled={blocked||!!switching||!profile.online}
            aria-label={'删除配置 ' + name}
            title={blocked ? '请等待保存完成并停止调度后再删除' : '删除配置 ' + profile.name}
            onClick={()=>{store.clear(); setDeleting(profile)}}><X size={14}/></button>
        </div>
      }) : instances.map((item) => {
        const current = String(item.id) === instance
        const StatusIcon = STATUS_ICON[item.status]
        const hint = [item.name, statusLabel[item.status], item.currentTask].filter(Boolean).join(' · ')
        return (
          <NavLink
            key={item.id}
            to={'/i/' + item.id + '/' + suffix}
            ref={current ? activeTab : undefined}
            title={hint}
            className={'instance-tab ' + item.status + (current ? ' current' : '')}
          >
            <StatusIcon className="instance-tab-icon" size={14} aria-hidden="true" />
            <span className="instance-tab-name">{item.name}</span>
          </NavLink>
        )
      })}
      {standalone && !hideCreate && <button type="button" className="instance-tab-create" aria-label="新建配置"
        disabled={!store || pending || store.busy || store.data.running} title="新建配置"
        onClick={()=>{store?.clear();setCreating(true)}}><Plus size={15}/></button>}
      {offline && <Dialog title={'连接 '+offline.label} close={()=>setOffline(undefined)}>
        <p>连接后打开「{offline.name}」。</p>
        <HostSelector busy={false} viewHost={offline.host} recover={()=>{
          setOffline(undefined);void choose({...offline,online:true})
        }}/>
      </Dialog>}
      {problem&&<Dialog title="未能切换配置" close={()=>setProblem('')}><p role="alert">{problem}</p></Dialog>}
      {creating && store && <CreateProfile store={store} close={()=>setCreating(false)}/>}
      {deleting && store && <Dialog title="删除配置" busy={store.busy}
        close={()=>setDeleting(undefined)}
        footer={<>
          <button type="button" className="button secondary" disabled={store.busy}
            onClick={()=>setDeleting(undefined)}>取消</button>
          <button type="button" className="button danger" disabled={blocked||!!switching} onClick={async()=>{
            if(deleting.host!==store.hostId){
              setSwitching(profileKey(deleting))
              try{
                await selectProfile(deleting,pathname,true)
                setDeleting(undefined)
                location.reload()
              }catch(e){setDeleting(undefined);setProblem((e as Error).message)}
              finally{setSwitching('')}
              return
            }
            const next=await store.run({action:'deleteProfile', id:deleting.id})
            if (!next) return
            setDeleting(undefined)
            if (!next.active) navigate('/setup', {replace:true})
          }}>确认删除</button>
        </>}>
        <p>确定删除{deleting.label} 上的配置「<strong>{deleting.name}</strong>」吗？</p>
        <p>此模板的配置文件、运行记录和专属日志将永久删除，无法撤销。</p>
        <p className="muted">保留模拟器、游戏数据和导入源文件。外部运行包仅从列表移除。</p>
        {store.error && <p role="alert">{store.error}</p>}
      </Dialog>}
    </div>
  )
}
