/* Adapted wess09/AzurPilot frontend/src/components/InstanceTabs.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-20 */
import { useRef, useLayoutEffect, type ComponentType } from 'react'
import { NavLink, useLocation, matchPath, useParams } from 'react-router-dom'
import { LoaderCircle, AlertTriangle, Clock3, Moon, Pause } from 'lucide-react'
import type { Status, Instance } from '../api/types'
import { statusLabel } from '../api/session'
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
  queued: Clock3,
  sleeping: Moon,
  paused: Pause,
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
export function InstanceTabs({ instances }: { instances: Instance[] }) {
  const { instance } = useParams()
  const { pathname } = useLocation()
  const suffix = matchPath('/i/:instance/*', pathname)?.params['*'] || 'overview'
  const tabs = useRef<HTMLDivElement>(null)
  const activeTab = useRef<HTMLAnchorElement>(null)
  useLayoutEffect(() => {
    if (!tabs.current || !activeTab.current) return
    const track = tabs.current.getBoundingClientRect()
    const tab = activeTab.current.getBoundingClientRect()
    if (tab.left < track.left) tabs.current.scrollLeft += tab.left - track.left
    if (tab.right > track.right) tabs.current.scrollLeft += tab.right - track.right
  }, [instance, instances.length])
  return (
    <div className="instance-tabs" ref={tabs} role="navigation" aria-label="切换实例">
      {instances.map((item) => {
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
    </div>
  )
}
