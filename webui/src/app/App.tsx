/* Adapted wess09/AzurPilot frontend/src/app/App.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-20 */
import { useEffect, useState, useSyncExternalStore, type CSSProperties } from 'react'
import { Link, NavLink, useParams } from 'react-router-dom'
import {
  Activity,
  ArrowLeftRight,
  BookOpen,
  Boxes,
  CircleHelp,
  Gauge,
  History,
  LayoutDashboard,
  LockKeyhole,
  Menu,
  Moon,
  PanelLeft,
  RefreshCw,
  ShieldCheck,
  Sun,
  X,
} from 'lucide-react'
import { getLayout, subscribeLayout, setSidebarCollapsed } from './layout'
import { SidebarResizeHandle } from './SidebarResizeHandle'
import { readSchedulerPosition, setSchedulerPosition } from './schedulerPositionPrefs'
import { useSession, modeLabel } from '../api/session'
import type { Packet } from '../api/types'
import { TaskNavTree } from '../components/TaskNavTree'
import { InstanceTabs } from '../components/InstanceTabs'
import { useSchedulerControls } from '../components/useSchedulerControls'
import { Dialog } from '../components/Dialog'
import { ConfirmOperation } from '../components/ConfirmOperation'
import { ModernOverview } from '../pages/Overview'
import { TaskConfig } from '../pages/TaskConfig'
import { Records, Budgets } from '../pages/Records'

const pages = [
  { id: 'overview', label: '运行总览', icon: LayoutDashboard },
  { id: 'records', label: '运行记录', icon: History },
  { id: 'budgets', label: '运行额度', icon: Gauge },
]
export function App() {
  const { instance } = useParams()
  const index = Number(instance)
  return <Connected key={instance} index={index} />
}

function Connected({ index }: { index: number }) {
  const { packet, session, failure, reconnect } = useSession(index)
  if (!packet)
    return (
      <main className="loading">
        <img src="./mark.svg" alt="" width="44" />
        <strong>ALAS Headless</strong>
        {failure ? (
          <>
            <p role="alert">{failure}</p>
            <button className="button" onClick={reconnect}>
              重新连接
            </button>
            {index !== 0 && <Link to="/i/0/overview">首个实例</Link>}
          </>
        ) : (
          <span role="status">连接本机服务…</span>
        )}
      </main>
    )
  return <Shell packet={packet} session={session} failure={failure} reconnect={reconnect} />
}

function Shell({
  packet,
  session,
  failure,
  reconnect,
}: {
  packet: Packet
  session: string
  failure: string
  reconnect: () => void
}) {
  const { view: data, instances, mode } = packet
  const [page, task] = useParams()['*']?.split('/') ?? []
  const title = pages.find((p) => p.id === page)?.label ?? (page === 'task' ? '任务配置' : '运行总览')
  const [drawer, setDrawer] = useState(false)
  const [help, setHelp] = useState(false)
  const [dark, setDark] = useState(document.documentElement.dataset.theme === 'modern-dark')
  const { sidebarWidth, sidebarCollapsed } = useSyncExternalStore(subscribeLayout, getLayout, getLayout)
  const controls = useSchedulerControls(data, session)
  const { result, setResult } = controls
  const hide = () => setDrawer(false)
  const switchTheme = () => {
    const next = dark ? 'modern-light' : 'modern-dark'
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
  return (
    <div
      className={'app-shell' + (sidebarCollapsed ? ' collapsed' : '') + (drawer ? ' drawer' : '')}
      style={sidebarWidth ? ({ '--sidebar-size': sidebarWidth + 'px' } as CSSProperties) : undefined}
    >
      <header className="topbar">
        <div className="brand">
          <button
            className="icon-button mobile-only"
            onClick={() => setDrawer(!drawer)}
            aria-label="任务菜单"
            aria-expanded={drawer}
          >
            <Menu size={20} />
          </button>
          {location.pathname.startsWith('/alas/') ? (
            <a href="/" className="host-home" aria-label="返回本机总览">← 总览 · ALAS</a>
          ) : (
            <><img src="./mark.svg" alt="" width="32" height="32" /><b>ALAS <span>Headless</span></b></>
          )}
          <button
            className="icon-button desktop-only collapse"
            title="切换侧栏"
            aria-label="切换侧栏"
            onClick={() => setSidebarCollapsed(!sidebarCollapsed)}
          >
            <PanelLeft size={17} />
          </button>
        </div>
        <h1>{title}</h1>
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
          <button className="icon-button" title="帮助" aria-label="帮助" onClick={() => setHelp(true)}>
            <CircleHelp size={18} />
          </button>
        </div>
      </header>
      {drawer && <button className="scrim mobile-only" aria-label="收起菜单" onClick={hide} />}
      <aside className="sidebar" aria-label="导航">
        <div className="side-scroll">
          <nav>
            {pages.map(({ id, label, icon: Icon }) => (
              <NavLink key={id} onClick={hide} to={'/i/' + data.id + '/' + id}>
                <Icon size={18} />
                {label}
              </NavLink>
            ))}
          </nav>
          <TaskNavTree schema={data.catalog} onNavigate={hide} />
        </div>
        <div className="connection">
          <span className={'dot' + (session ? ' live' : '')} />
          {session ? '本机服务已连接' : '连接中断'}
          <button className="icon-button" onClick={reconnect} title="重新连接" aria-label="重新连接">
            <RefreshCw size={15} />
          </button>
        </div>
        <SidebarResizeHandle />
      </aside>
      <main className="workspace">
        <div className="tabs-row">
          <InstanceTabs instances={instances} />
          <span
            className="mode"
            title={
              mode === 'demo'
                ? '模拟数据，不操作设备'
                : mode === 'readonly'
                  ? '此服务未启用写操作'
                  : '仅可操作已核实的运行包'
            }
          >
            <Badge size={14} />
            {modeLabel[mode]}
          </span>
        </div>
        {failure && (
          <div role="alert" className="warning">
            {failure} · 当前为上次读取结果{' '}
            <button className="text-button" onClick={reconnect}>
              重试
            </button>
          </div>
        )}
        <div className={'page-body ' + (page === 'task' ? 'settings-body' : '')} key={page + '/' + task}>
          {page === 'task' && task ? (
            <TaskConfig data={data} task={task} controls={controls} online={!!session} />
          ) : page === 'records' ? (
            <Records data={data} />
          ) : page === 'budgets' ? (
            <Budgets data={data} />
          ) : (
            <ModernOverview controls={controls} packet={packet} />
          )}
        </div>
      </main>
      <ConfirmOperation mode={mode} controls={controls} />
      {result && (
        <div role="status" className={'toast' + (result.error ? ' problem' : '')}>
          {result.message}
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
            配置。实际选择、重试和退出均由原生调度器决定。运行记录反映任务边界，不代表游戏画面。
          </p>
          <p>
            默认只读。只在确认没有其他验证进程时使用控制模式。修改配置和启停均需确认，日志清屏只影响当前视图。
          </p>
          <p>界面改编自 AzurPilot · GPL-3.0-only</p>
        </Dialog>
      )}
    </div>
  )
}
