/* Adapted wess09/AzurPilot frontend/src/components/ModernRail.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-22 */
import { useState } from 'react'
import { ListChecks, ChevronDown } from 'lucide-react'
import { TaskQueue } from './TaskQueue'
import { SchedulerWidget } from './SchedulerWidget'
import type { Controls } from './useSchedulerControls'
import type { Mode, Overview } from '../api/types'

export function ModernRail({ data, controls, mode, taskCenter }: { taskCenter?: boolean; data: Overview; controls: Controls; mode: Mode }) {
  const [expanded, setExpanded] = useState(false)
  return (
    <div className="instance-page-rail">
      <SchedulerWidget data={data} controls={controls} mode={mode} taskCenter={taskCenter} />
      <button
        type="button"
        className="plan-toggle mobile-only"
        aria-expanded={expanded}
        aria-controls="plan"
        onClick={() => setExpanded((v) => !v)}
      >
        <ListChecks size={17} />
        {expanded ? '收起任务计划' : '展开任务计划'} · {data.tasks.filter((t) => t.enabled).length}
        <ChevronDown size={15} />
      </button>
      <section id="plan" className={'rail-schedule' + (expanded ? ' expanded' : '')} aria-label="任务计划">
        <TaskQueue instance={data.id} data={data} controls={controls} />
      </section>
    </div>
  )
}
