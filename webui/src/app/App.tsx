/* Adapted wess09/AzurPilot frontend/src/app/App.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-23 */
import { useEffect, useRef, useState, useSyncExternalStore, type CSSProperties } from 'react'
import { Link, Navigate, NavLink, useParams } from 'react-router-dom'
import {
  Activity,
  ArrowLeftRight,
  BookOpen,
  Boxes,
  CircleHelp,
  Gauge,
  LayoutDashboard,
  ListChecks,
  LockKeyhole,
  Menu,
  Moon,
  MonitorSmartphone,
  PanelLeft,
  RefreshCw,
  ShieldCheck,
  Settings2,
  Ship,
  Sun,
  X,
} from 'lucide-react'
import { getLayout, subscribeLayout, setSidebarCollapsed } from './layout'
import { SidebarResizeHandle } from './SidebarResizeHandle'
import { readSchedulerPosition, setSchedulerPosition } from './schedulerPositionPrefs'
import { useSession, modeLabel } from '../api/session'
import type { Packet } from '../api/types'
import { BrandIcon } from '../components/Brand'
import { TaskNavTree } from '../components/TaskNavTree'
import { InstanceTabs } from '../components/InstanceTabs'
import { useSchedulerControls } from '../components/useSchedulerControls'
import { Dialog } from '../components/Dialog'
import { ConfirmOperation } from '../components/ConfirmOperation'
import { ModernOverview } from '../pages/Overview'
import { TaskCenter } from '../pages/TaskCenter'
import { FleetSwitch, hasFleetConfig } from '../pages/FleetSwitch'
import { TaskConfig } from '../pages/TaskConfig'
import { DisplaySettings } from '../components/DisplaySettings'
import { DevicePage, SettingsPage, PreviewContext, type DevicePreview } from '../pages/DeviceRoutes'
import { Desktop, useDesktopStore } from '../pages/InstanceSetup'
import { SetupPending } from '../components/ConnectionFields'
import { HostSelector } from '../components/HostSelector'
import { DiagnosticExport } from '../components/DiagnosticExport'
import { flushSync } from 'react-dom'
import { ActivateProfile, type Activation } from '../api/profiles'
import { remoteId, localDevices, commitProfileRoute } from '../api/client'
import { Budgets } from '../pages/Budgets'

const pages = [
  { id: 'overview', label: '运行总览', icon: LayoutDashboard },
  { id: 'tasks', label: '任务管理', icon: ListChecks },
  { id: 'fleet', label: '舰队配置', icon: Ship },
  { id: 'device', label: '实例管理', icon: MonitorSmartphone },
  { id: 'settings', label: '软件设置', icon: Settings2 },
  { id: 'budgets', label: '运行额度', icon: Gauge },
]
export function App() {
  const { instance } = useParams()
  const index = Number(instance)
  const [initial, setInitial] = useState<Activation>()
  const devices=useRef<DevicePreview|undefined>(undefined)
  function activate(host:string,path:string,next:Activation){
    // No old event handler can send edits to the next host between changing
    // the route and mounting the new host's session and settings.
    flushSync(()=>{
      commitProfileRoute(host,path)
      setInitial(next)
    })
  }
  return <ActivateProfile.Provider value={activate}>
    <PreviewContext.Provider value={devices}>
      <Connected key={initial?.packet.view.revision??instance} index={index} initial={initial}/>
    </PreviewContext.Provider>
  </ActivateProfile.Provider>
}

function Connected({ index,initial }: { index: number;initial?:Activation }) {
  const { workspace, packet, session, failure, reconnect } = useSession(index,initial)
  const desktop = useDesktopStore(workspace ? session : '', workspace,initial)
  if (!packet)
    return (
      <main className="loading">
        <BrandIcon size={44} />
        <strong>ALAS Headless</strong>
        {failure ? (
          <>
            <p role="alert">{failure}</p>
            {remoteId?<HostSelector busy={false} recover={reconnect}/>:
              <button className="button" onClick={reconnect}>重新连接</button>}
            {remoteId && <a href={localDevices}>返回本机 · 管理主机</a>}
            {remoteId && <DiagnosticExport compact host="" profile="system"/>}
            {index !== 0 && <Link to="/i/0/overview">首个实例</Link>}
          </>
        ) : (
          <span role="status">正在连接运行服务…</span>
        )}
      </main>
    )
  return <Shell key={workspace} initial={initial} workspace={workspace} local={desktop} packet={packet} session={session} failure={failure} reconnect={reconnect} />
}

function Shell({
  initial,
  workspace,
  local,
  packet,
  session,
  failure,
  reconnect,
}: {
  initial?:Activation
  workspace?: string
  local: ReturnType<typeof useDesktopStore>
  packet: Packet
  session: string
  failure: string
  reconnect: () => void
}) {
  const { view: data, instances, mode } = packet
  const [page, task] = useParams()['*']?.split('/') ?? []
  const [switchedPage] = useState(initial ? page+'/'+task : undefined)
  const title = pages.find((p) => p.id === page)?.label ?? (task ? data.catalog.titles[task] ?? '任务配置' : '运行总览')
  const [drawer, setDrawer] = useState(false)
  const [help, setHelp] = useState(false)
  const [dark, setDark] = useState(document.documentElement.dataset.theme === 'modern-dark')
  const { sidebarWidth, sidebarCollapsed } = useSyncExternalStore(subscribeLayout, getLayout, getLayout)
  const changing = !!workspace && !!local && local.data.active !== workspace
  const desktop = local && {...local, data:{...local.data,
    active: workspace ?? local.data.active,
    running:['starting','running','stopping'].includes(data.report.state)}, busy: local.busy || changing}
  const controls = useSchedulerControls(data, session, true, initial?.settings??undefined)
  const { result, setResult } = controls
  const hide = () => setDrawer(false)
  const switchTheme = () => {
    const next = dark ? 'modern-light' : 'modern-dark'
    document.documentElement.classList.toggle('dark', !dark)
    document.documentElement.dataset.theme = next
    setDark(!dark)
    try {
      localStorage.setItem(location.pathname.startsWith('/alas/') ? 'autoscript.theme' : 'alas.theme', next)
    } catch {
      /* session only */
    }
  }
  useEffect(() => {
    document.title = title + ' · ' + data.name + ' · ALAS Headless'
  }, [data.name, title])
  useEffect(() => {
    if (!result) return
    const id = setTimeout(() => setResult(undefined), result.error ? 7500 : 3600)
    return () => clearTimeout(id)
  }, [result, setResult])
  useEffect(() => {
    function escape(e: KeyboardEvent) {
      if (e.key === 'Escape') hide()
    }
    document.addEventListener('keydown', escape)
    return () => document.removeEventListener('keydown', escape)
  }, [])
  const Badge = mode === 'readonly' ? LockKeyhole : mode === 'demo' ? Boxes : ShieldCheck
  const brand = <Link className="brand-title" to={'/i/' + data.id + '/overview'} onClick={hide}>
    <BrandIcon className="brand-logo" size={28} />
    <span>ALAS Headless</span>
  </Link>
  return (
    <Desktop.Provider value={desktop}><div
      className={'app-shell modern-shell' + (sidebarCollapsed ? ' nav-collapsed' : '') + (drawer ? ' mobile-open' : '') + (task ? ' task-config-shell' : '')}
      data-apu-component="shell"
      style={sidebarWidth ? ({ '--sidebar-width': sidebarWidth + 'px' } as CSSProperties) : undefined}
    >
      <header className="topbar">
        <div className="sidebar-brand modern-topbar-brand"><div className="sidebar-brand-left">{brand}</div></div>
        <button className="mobile-toggle icon-button" aria-label="任务菜单" aria-expanded={drawer}
          onClick={() => setDrawer(!drawer)}><Menu size={20} /></button>
        <button className="icon-button desktop-only" title="切换侧栏" aria-label="切换侧栏" aria-expanded={!sidebarCollapsed}
          onClick={() => setSidebarCollapsed(!sidebarCollapsed)}><PanelLeft size={17} /></button>
        <span className="modern-topbar-title">{title}</span>
        <div className="top-actions">
          <button
            className="icon-button desktop-only"
            aria-label="切换调度栏位置"
            title="切换调度栏位置"
            onClick={() => setSchedulerPosition(readSchedulerPosition() === 'left' ? 'right' : 'left')}
          >
            <ArrowLeftRight size={17} />
          </button>
          <button
            className="icon-button"
            aria-label="切换明暗主题"
            title="切换明暗主题"
            onClick={switchTheme}
          >
            {dark ? <Sun size={18} /> : <Moon size={17} />}
          </button>
          <DisplaySettings dark={dark} toggleTheme={switchTheme}/>
          <button className="icon-button" title="帮助" aria-label="帮助" onClick={() => setHelp(true)}>
            <CircleHelp size={18} />
          </button>
        </div>
      </header>
      {drawer && <button className="scrim mobile-only" aria-label="收起菜单" onClick={hide} />}
      <aside className="sidebar" aria-label="导航">
        <SidebarResizeHandle />
        <div className="sidebar-brand modern-sidebar-actions">
          <div className="sidebar-brand-left">{brand}</div>
          <button className="mobile-close icon-button" aria-label="关闭导航" onClick={hide}><X size={18}/></button>
        </div>
        <div className="side-scroll">
          <nav className="primary-nav" data-apu-component="navigation">
            {pages.filter(p => (!data.native_settings || p.id !== 'budgets') && p.id !== 'device' && p.id !== 'settings' &&
              (p.id !== 'fleet' || hasFleetConfig(controls.settings.doc?.panels))).map(({ id, label, icon: Icon }) => (
              <NavLink key={id} onClick={hide} to={'/i/' + data.id + '/' + id}>
                <Icon size={18} />
                {label}
              </NavLink>
            ))}
          </nav>
          <TaskNavTree schema={data.catalog} onNavigate={hide} />
        </div>
        {workspace && <nav className="primary-nav global-nav" aria-label="全局工具">
          {pages.filter(p => ['device','settings'].includes(p.id)).map(({id,label,icon:Icon}) =>
            <NavLink key={id} onClick={hide} to={'/i/' + data.id + '/' + id}><Icon size={18}/>{label}</NavLink>)}
        </nav>}
        <div className="connection">
          <span className={'dot' + (session ? ' live' : '')} />
          {session ? (remoteId?'远端服务已连接':'本机服务已连接') : '连接中断'}
          <button className="icon-button" onClick={reconnect} title="重新连接" aria-label="重新连接">
            <RefreshCw size={15} />
          </button>
        </div>
      </aside>
      <div className="main-shell">
        <div className="modern-page-nav">
          <div className="breadcrumb with-tabs">
            {location.pathname.startsWith('/alas/') && <a href="/" className="host-home">← 总览</a>}
            <InstanceTabs instances={instances} standalone={!!workspace} pending={controls.settings.pending||controls.busy}/>
            {task && <Link className="breadcrumb-current" to={'/i/' + data.id + '/tasks'}>← 任务管理</Link>}
          </div>
          {remoteId && <a className="remote-home" href={localDevices} title="返回本机，远端调度继续运行">
            <MonitorSmartphone size={14}/>{local?.data.remoteName || '远程主机'} · 返回本机</a>}
          <span
            className="mode"
            title={
              mode === 'demo'
                ? '模拟数据，不操作设备'
                : mode === 'readonly'
                  ? '此服务未启用写操作'
                  : '本机实例与 ALAS 任务设置'
            }
          >
            <Badge size={14} />
            {modeLabel[mode]}
          </span>
        </div>
        {failure && (
          <div role="alert" className="warning">
            {failure} · 当前为上次读取结果{' '}
            {remoteId?<HostSelector busy={false} recover={reconnect}/>:
              <button className="text-button" onClick={reconnect}>重试</button>}
            {remoteId&&<DiagnosticExport compact host="" profile="system"/>}
          </div>
        )}
        <main id="main-content" data-profile-switch={switchedPage===page+'/'+task || undefined} tabIndex={-1} key={page + '/' + task} aria-busy={changing}>
          {changing ? null : page === 'task' && task ? (
            <TaskConfig mode={mode} data={data} task={task} controls={controls} standalone={!!workspace} />
          ) : page === 'tasks' ? (
            <ModernOverview controls={controls} packet={packet}>
              <TaskCenter data={data} controls={controls} />
            </ModernOverview>
          ) : page === 'fleet' ? (
            <FleetSwitch data={data} controls={controls}/>
          ) : page === 'device' && workspace ? (
            desktop ? <DevicePage store={desktop}/> : <SetupPending error={failure}/>
          ) : page === 'settings' && workspace ? (
            desktop ? <SettingsPage store={desktop}/> : <SetupPending error={failure}/>
          ) : page === 'records' ? (
            <Navigate replace to={'/i/' + data.id + '/overview'} />
          ) : page === 'budgets' ? (
            <Budgets data={data} />
          ) : (
            <ModernOverview controls={controls} packet={packet} />
          )}
        </main>
      </div>
      <ConfirmOperation mode={mode} controls={controls} />
      {result && (
        <div role="status" className={'toast' + (result.error ? ' problem' : '')}>
          {result.message}
          {result.error&&desktop&&<DiagnosticExport compact host={desktop.hostId} profile={desktop.data.active}/>}
          <button className="icon-button" aria-label="关闭消息" onClick={() => setResult(undefined)}>
            <X size={16} />
          </button>
        </div>
      )}
      {help && (
        <Dialog title="ALAS Headless" close={() => setHelp(false)}>
          <h3>
            <Activity size={17} />
            共享本机服务
          </h3>
          <p>
            在终端运行 <code>python scripts/python/run_alas_tui.py --connect {location.port}</code>{' '}
            即可连接同一服务。关闭浏览器或终端不会请求停止调度器。
          </p>
          <h3>
            <BookOpen size={17} />
            运行说明
          </h3>
          <p>
            任务到期时间来自 ALAS
            配置。实际选择、重试和退出均由原生调度器决定。最近调用可在运行总览的实例详情中查看。
          </p>
          <p>
            {workspace ? '加号新建或复制任务配置，在 ALAS 设置中选择模拟器和区服。实例管理独立维护本机 Android。' : mode === 'readonly' ? '当前服务为只读。' : ''}
            任务配置自动保存，启停调度需确认，清屏只影响当前日志视图。
          </p>
          <p>界面改编自 AzurPilot · GPL-3.0-only</p>
        </Dialog>
      )}
    </div></Desktop.Provider>
  )
}
