/* Adapted wess09/AzurPilot frontend/src/pages/Overview.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-22 */
import { useSyncExternalStore, type ReactNode, type CSSProperties } from 'react'
import { getLayout, subscribeLayout } from '../app/layout'
import { readSchedulerPosition, subscribeSchedulerPosition } from '../app/schedulerPositionPrefs'
import { ModernRail } from '../components/ModernRail'
import { ModernRailResizeHandle } from '../components/ModernRailResizeHandle'
import { MonitorPanel } from '../components/MonitorPanel'
import { ResourceCards } from '../components/ResourceCards'
import type { Controls } from '../components/useSchedulerControls'
import type { Packet } from '../api/types'

export function ModernOverview({ packet, controls, children }: { children?: ReactNode; packet: Packet; controls: Controls }) {
  const { view: data, mode } = packet
  const layout = useSyncExternalStore(subscribeLayout, getLayout, getLayout)
  const schedulerPosition = useSyncExternalStore(
    subscribeSchedulerPosition,
    readSchedulerPosition,
    readSchedulerPosition,
  )
  return (
    <div
      className={'instance-page-grid rail-' + schedulerPosition}
      data-apu-component={children ? 'task-center' : 'overview'}
      data-scheduler-position={schedulerPosition}
      style={
        layout.railWidth ? ({ '--modern-rail-width': layout.railWidth + 'px' } as CSSProperties) : undefined
      }
    >
      <div className="instance-page-rail-wrap">
        <ModernRail data={data} controls={controls} mode={mode} taskCenter={!!children} />
        <ModernRailResizeHandle side={schedulerPosition} />
      </div>
      <div className="instance-page-main">
        {children ?? (
          <>
            <ResourceCards data={data} />
            <div className="instance-page-panel">
              <MonitorPanel data={data} />
            </div>
          </>
        )}
      </div>
    </div>
  )
}
