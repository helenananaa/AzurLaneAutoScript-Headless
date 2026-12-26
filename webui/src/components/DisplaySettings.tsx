import { useState, useSyncExternalStore } from 'react'
import { SlidersHorizontal } from 'lucide-react'
import { Dialog } from './Dialog'
import { Select } from './Select'
import { Switch } from './task-ui/switch'
import { applyPreferences, cards, density, font, queueGroups, resourceKeys, resourceLabels, useCards } from '../app/monitorPreferences'

export function DisplaySettings({ dark, toggleTheme }: { dark: boolean; toggleTheme: () => void }) {
  const [open, setOpen] = useState(false)
  const selected = useCards()
  const face = useSyncExternalStore(font.subscribe, font.read, font.read)
  const compact = useSyncExternalStore(density.subscribe, density.read, density.read) === 'compact'
  const grouped = useSyncExternalStore(queueGroups.subscribe, queueGroups.read, queueGroups.read) === 'grouped'
  return <>
    <button type="button" aria-label="界面设置" title="界面设置" className="icon-button" onClick={() => setOpen(true)}>
      <SlidersHorizontal size={17}/>
    </button>
    {open && <Dialog title="界面设置" close={() => setOpen(false)}>
      <div className="form-stack display-settings">
        <label>界面字体<Select aria-label="界面字体" value={face} onChange={e => {
          font.write(e.target.value as typeof face)
          applyPreferences()
        }}>
          <option value="default">默认字体</option><option value="system">系统字体</option>
          <option value="yahei">微软雅黑</option><option value="serif">宋体</option>
        </Select></label>
        <div className="setup-options">
          <label>深色模式<Switch checked={dark} onCheckedChange={toggleTheme}/></label>
          <label>紧凑布局<Switch checked={compact} onCheckedChange={on => {
            density.write(on ? 'compact' : 'normal')
            applyPreferences()
          }}/></label>
          <label>按状态分组显示任务计划<Switch checked={grouped} onCheckedChange={on => queueGroups.write(on ? 'grouped' : 'flat')}/></label>
        </div>
        <h3>总览资源卡片</h3>
        <div className="setup-options">
          {resourceKeys.map(key => <label key={key}>{resourceLabels[key]}
            <Switch checked={selected.includes(key)} onCheckedChange={checked => {
              cards.write((checked ? [...selected, key] : selected.filter(k => k !== key)).join(','))
            }}/></label>)}
        </div>
        <p className="muted">按选中顺序排列。界面偏好保存在当前浏览器，所有实例共用。</p>
      </div>
    </Dialog>}
  </>
}
