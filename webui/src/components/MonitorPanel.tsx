/* Adapted wess09/AzurPilot frontend/src/components/MonitorPanel.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-20 */
import { useState } from 'react'
import { Terminal, Server } from 'lucide-react'
import { SegmentedControl } from './SegmentedControl'
import { LogPanel } from './LogPanel'
import { Details } from '../pages/Records'
import type { Overview } from '../api/types'

export function MonitorPanel({ data }: { data: Overview }) {
  const [view, setView] = useState<'logs' | 'details'>('logs')
  return (
    <section className="monitor-panel">
      <div className="monitor-tabs">
        <SegmentedControl
          label="监控视图"
          value={view}
          onChange={setView}
          options={[
            {
              value: 'logs',
              label: (
                <>
                  <Terminal size={15} />
                  日志
                </>
              ),
            },
            {
              value: 'details',
              label: (
                <>
                  <Server size={15} />
                  实例详情
                </>
              ),
            },
          ]}
        />
        <span className="synced" title={data.read_at}>
          更新于 {data.read_at.slice(11, 19)}
        </span>
      </div>
      <div className="monitor-view" role="tabpanel" hidden={view !== 'logs'}>
        <LogPanel instance={String(data.id)} active={view === 'logs'} logs={data.logs} />
      </div>
      <div className="monitor-view scroll" role="tabpanel" hidden={view !== 'details'}>
        <Details data={data} />
      </div>
    </section>
  )
}
