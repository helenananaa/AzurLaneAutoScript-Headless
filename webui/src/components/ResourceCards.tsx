/* Adapted wess09/AzurPilot frontend/src/components/ResourceCards.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-20 */
import { useLayoutEffect, useRef } from 'react'
import { Activity, Box, Coins, Droplet, Gem, Ship, Zap } from 'lucide-react'
import { resourceLabels, useCards } from '../app/monitorPreferences'
import { resource } from './GameStatePanel'
import type { Overview } from '../api/types'
import { commandTitle, statusLabel } from '../api/session'

const icons = { oil: Droplet, coins: Coins, gems: Gem, cubes: Box, dock: Ship, actionPoints: Zap }
export function ResourceCards({ data }: { data: Overview }) {
  const selected = useCards()
  const gridRef = useRef<HTMLDivElement>(null)
  const r = data.report
  const live = ['starting', 'running', 'stopping'].includes(r.state)
  const name = r.current_task || r.last_command
  const task = data.tasks.find((t) => t.name.toLowerCase() === name.replaceAll('_', '').toLowerCase())
  const current = live && !!r.current_task
  const entries = [
    {
      label: current ? '当前任务' : '最近命令',
      value: name ? commandTitle(data, name) : statusLabel[r.state],
      foot: task?.name || r.detail,
      icon: Activity,
    },
    ...selected.map(key => {
      const point = resource(data.game, key)
      return { label: resourceLabels[key], value: point.value, foot: point.detail, icon: icons[key] }
    }),
  ]
  // 卡片适应：按容器宽度算一行放得下几张，列数即「卡片数与一排容量」的较小者 ——
  // 溢出到第二排以后时末排沿用第一排尺寸，总数不足一排时列数就等于卡片数因而仍均分。
  useLayoutEffect(() => {
    const grid = gridRef.current
    const target = grid
    if (!grid || !target) return
    const fit = () => {
      const style = getComputedStyle(target)
      const gap = parseFloat(style.columnGap) || 0
      const min = parseFloat(style.getPropertyValue('--resource-card-min')) || 0
      if (!target.clientWidth || !min) return
      const perRow = Math.max(1, Math.floor((target.clientWidth + gap) / (min + gap)))
      target.style.gridTemplateColumns = `repeat(${Math.min(selected.length + 1, perRow)}, minmax(0, 1fr))`
    }
    fit()
    const observer = new ResizeObserver(fit)
    observer.observe(target)
    return () => { observer.disconnect(); target.style.gridTemplateColumns = '' }
  }, [selected.length])
  return (
    <div className="resource-grid headless-resources" ref={gridRef}>
      {entries.map((entry, index) => (
        <section className={'resource-card resource-' + index} key={entry.label}>
          <div className="resource-card-body">
            <div className="resource-heading">
              <span>{entry.label}</span>
              <div className="resource-image-wrap">
                <entry.icon size={17} />
              </div>
            </div>
            <strong className="resource-value" title={entry.value}>
              {entry.value}
            </strong>
            <div className="resource-foot" title={entry.foot}>
              {entry.foot}
            </div>
          </div>
        </section>
      ))}
    </div>
  )
}
