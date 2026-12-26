/* Adapted wess09/AzurPilot frontend/src/components/MonitorPanel.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-20 */
import { useSearchParams } from 'react-router-dom'
import { Activity, ChartNoAxesColumn, Terminal, Server } from 'lucide-react'
import { SegmentedControl } from './SegmentedControl'
import { GameStatePanel, RunStatistics } from './GameStatePanel'
import { LogPanel } from './LogPanel'
import { InstanceDetails } from './InstanceDetails'
import type { Overview } from '../api/types'

export function MonitorPanel({ data }: { data: Overview }) {
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab')
  const view = tab === 'game' || tab === 'stats' || tab === 'details' ? tab : 'logs'
  return (
    <section className="monitor-panel">
      <div className="monitor-tabs">
        <SegmentedControl
          label="监控视图"
          value={view}
          onChange={next => setParams(next === 'logs' ? {} : {tab:next}, {replace:true, preventScrollReset:true})}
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
            { value: 'game', label: <><Activity size={15}/>游戏状态</> },
            { value: 'stats', label: <><ChartNoAxesColumn size={15}/>运行统计</> },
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
      {view === 'game' && <div className="monitor-view scroll" role="tabpanel"><GameStatePanel data={data}/></div>}
      {view === 'stats' && <div className="monitor-view scroll" role="tabpanel"><RunStatistics data={data}/></div>}
      <div className="monitor-view scroll" role="tabpanel" hidden={view !== 'details'}>
        <InstanceDetails data={data} />
      </div>
    </section>
  )
}
