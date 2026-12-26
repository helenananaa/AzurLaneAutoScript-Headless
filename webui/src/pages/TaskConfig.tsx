/* Adapted wess09/AzurPilot frontend/src/pages/TaskConfig.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-22 */
import { useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { ConnectionSettings } from '../components/ConnectionSettings'
import type { CSSProperties } from 'react'
import { ListTree, PanelLeft, PanelRight, Play, Search, X } from 'lucide-react'
import { getLayout, subscribeLayout } from '../app/layout'
import { readRailVisible, subscribeRailVisible } from '../app/railPrefs'
import { readSchedulerPosition, subscribeSchedulerPosition } from '../app/schedulerPositionPrefs'
import { smoothScrollToElement } from '../app/scroll'
import { Panel, PanelHeading } from '../components/ui/page'
import { Input } from '../components/ui/input'
import { ModernRail } from '../components/ModernRail'
import { ModernRailResizeHandle } from '../components/ModernRailResizeHandle'
import { SaveStatus } from '../components/useTaskSettings'
import { htmlToPlainText } from '../app/htmlText'
import type { Overview, Mode } from '../api/types'
import type { Controls } from '../components/useSchedulerControls'
import { ResetTask, defaultEdits } from '../components/TaskTools'
import { RotateCcw } from 'lucide-react'
import { FieldInput, isFilter } from '../components/FieldInput'

/** Match viewport rules, including the mobile stacked layout. */
function useFoldFlag(query: string): boolean {
  const subscribe = useCallback((listener: () => void) => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return () => {}
    const media = window.matchMedia(query)
    media.addEventListener('change', listener)
    return () => media.removeEventListener('change', listener)
  }, [query])
  const getSnapshot = useCallback(() => (
    typeof window !== 'undefined' && typeof window.matchMedia === 'function' && window.matchMedia(query).matches
  ), [query])
  return useSyncExternalStore(subscribe, getSnapshot, () => false)
}

export function TaskConfig({
  standalone,
  mode,
  task,
  data,
  controls,
}: {
  task: string
  standalone?: boolean
  mode: Mode
  data: Overview
  controls: Controls
}) {
  const railVisibility = useSyncExternalStore(subscribeRailVisible, readRailVisible, readRailVisible)
  const schedulerPosition = useSyncExternalStore(subscribeSchedulerPosition, readSchedulerPosition, readSchedulerPosition)
  // 调度器列的宽度与总览页共用同一个持久化值，拖动任一处另一边跟着变。
  const layout = useSyncExternalStore(subscribeLayout, getLayout, getLayout)
  // Measure the grid itself: saved or dragged sidebar widths change the space
  // available without changing the viewport. Thresholds match the old desktop
  // breakpoints after subtracting the default sidebar and main padding.
  const [gridNode, setGridNode] = useState<HTMLDivElement | null>(null)
  const [gridWidth, setGridWidth] = useState<number | null>(null)
  useEffect(() => {
    if (!gridNode || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(([entry]) => { if (entry) setGridWidth(entry.contentRect.width) })
    observer.observe(gridNode)
    return () => observer.disconnect()
  }, [gridNode])
  const desktop = useFoldFlag('(min-width: 951px)')
  const directoryViewportFolded = useFoldFlag('(min-width: 951px) and (max-width: 1319px)')
  const railViewportFolded = useFoldFlag('(min-width: 951px) and (max-width: 1089px)')
  const directoryFolded = directoryViewportFolded || (desktop && gridWidth !== null && gridWidth < 1024)
  const railFolded = railViewportFolded || (desktop && gridWidth !== null && gridWidth < 794)
  // 抽屉一次只开一个；窗口跨回宽档或用户手动隐藏调度器栏时自动收回。
  const [popout, setPopout] = useState<'directory' | 'rail' | null>(null)
  const directoryRef = useRef<HTMLElement>(null)
  const railRef = useRef<HTMLDivElement>(null)
  const openerRef = useRef<HTMLButtonElement | null>(null)
  useEffect(() => {
    if (popout === 'directory' && !directoryFolded) setPopout(null)
    if (popout === 'rail' && (!railFolded || railVisibility !== 'shown')) setPopout(null)
  }, [popout, directoryFolded, railFolded, railVisibility])
  useLayoutEffect(() => {
    if (!popout) return
    const drawer = popout === 'directory' ? directoryRef.current : railRef.current
    if (!drawer) return
    const opener = openerRef.current
    const focusable = () => Array.from(drawer.querySelectorAll<HTMLElement>(
      'a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])',
    )).filter(element => element.getClientRects().length > 0 && element.tabIndex >= 0)
    // The scheduler can open a portalled confirmation dialog or context menu.
    // Let that surface manage focus and Escape until it closes.
    const hasPortalledSurface = () => Array.from(document.querySelectorAll('[role="dialog"][data-state="open"], .context-menu[role="menu"]'))
      .some(element => !drawer.contains(element))
    const focusFirst = () => (focusable()[0] ?? drawer).focus()
    focusFirst()
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || hasPortalledSurface() || (event.target instanceof Element && !drawer.contains(event.target) && event.target.closest('[role="dialog"], [role="menu"]'))) return
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        setPopout(null)
      } else if (event.key === 'Tab') {
        const items = focusable()
        const index = items.indexOf(document.activeElement as HTMLElement)
        if (!items.length || index < 0 || (event.shiftKey && index === 0) || (!event.shiftKey && index === items.length - 1)) {
          event.preventDefault()
          ;((event.shiftKey ? items[items.length - 1] : items[0]) ?? drawer).focus()
        }
      }
    }
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      if (opener?.isConnected && opener.getClientRects().length) opener.focus()
    }
  }, [popout])
  const [search, setSearch] = useState('')
  const [onlyEditable, setOnlyEditable] = useState(false)
  const { settings } = controls
  const { doc: loaded, edits, change, writable, problem, setComposing, flush } = settings
  const inactive = !writable || controls.busy
  const panel = loaded?.panels.find((t) => t.name === task)
  if (!loaded) return <div className="page-card empty">
    {problem ? <SaveStatus settings={settings} /> : settings.offline ? '尚未读取此模板的任务参数，请连接一次运行主机。' : '正在读取任务配置…'}
  </div>
  if (!panel) return <div className="page-card empty">该实例未提供这项任务，请从任务树选择其他面板。</div>
  const fields = panel.groups.flatMap((group) => group.items)
  const count = fields.filter((item) => item.editable).length
  const allowEdit = count > 0
  const scheduled = data.tasks.find((entry) => entry.name === task)
  const keyword = search.trim().toLowerCase()
  const groups = panel.groups.map(group => ({
    ...group,
    items: group.items.filter(field => (!onlyEditable || field.editable) &&
      [group.group_title, field.path, field.title, field.help].join(' ').toLowerCase().includes(keyword)),
  })).filter(group => group.items.length)
  const groupNav = <nav className="group-nav">
    {standalone && task === 'Alas' && <a href="#group-Emulator" onClick={event=>{
      event.preventDefault()
      setSearch('')
      setOnlyEditable(false)
      requestAnimationFrame(()=>document.getElementById('group-Emulator')?.scrollIntoView({block:'start'}))
      setPopout(null)
    }}>模拟器设置</a>}
    {groups.map(group => (
      <a key={group.group_name} href={'#group-' + group.group_name} onClick={event => {
        event.preventDefault()
        const target = document.getElementById('group-' + group.group_name)
        if (target) smoothScrollToElement(target)
        setPopout(null)
      }}>{group.group_title}</a>
    ))}
  </nav>
  const directory = <aside ref={directoryRef} id="task-config-directory" role={popout === 'directory' ? 'dialog' : undefined} aria-modal={popout === 'directory' || undefined} tabIndex={popout === 'directory' ? -1 : undefined} className="task-config-directory task-rail-directory instance-page-rail" aria-label={'设置目录'} onContextMenu={event => event.preventDefault()}>
    <div className="rail-section-heading">
      <div><ListTree size={15}/><span>{'设置目录'}</span></div>
      {popout === 'directory' && <button type="button" className="icon-button rail-pop-close" aria-label={'关闭'} onClick={() => setPopout(null)}><X size={15}/></button>}
    </div>
    {groupNav}
  </aside>


  const rail = <ModernRail data={data} controls={controls} mode={mode}/>
  const head = <>
    <div className="config-toolbar">
      <div className="input-icon">
        <Search size={17}/>
        <Input type="search" placeholder="搜索配置…" aria-label="搜索配置" value={search}
          onChange={event => setSearch(event.target.value)}/>
      </div>
      {allowEdit && <button className="button subtle" aria-pressed={onlyEditable}
        onClick={() => setOnlyEditable(!onlyEditable)}>
        {onlyEditable ? '显示全部' : '可编辑项 · ' + count}
      </button>}
      {allowEdit && <ResetTask fields={fields} title={panel.title} controls={controls} />}
      {scheduled && <span className="small-label">{scheduled.enabled ? '已启用' : '未启用'}</span>}
      {(!allowEdit || inactive) ? <span className="small-label">只读</span>
        : !problem && <SaveStatus settings={settings} />}
    </div>
    {problem && <SaveStatus settings={settings} />}
    {!problem && <Panel className="task-help-panel">
      <p className="task-help">
          {inactive
            ? (data.can_stop ? '当前进程未提供配置同步，暂时只读。' : '当前为只读，请检查控制模式及运行状态。')
            : !allowEdit ? '此面板只包含原生状态或运行环境设置。'
            : /^Main[23]?$/.test(task) ? '出击次数为 0 时不限次。实际停止条件和关卡递进由 ALAS 决定。'
            : ['Event', 'Event2', 'WarArchives'].includes(task)
            ? '请填写活动关卡，如 D3。ALAS 加载时会将主线示例 7-2 和 12-4 自动改为 D3。'
            : task === 'OpsiHazard1Leveling' ? '启用后，ALAS 加载配置时也会启用「短猫相接」。'
            : ['ShopOnce', 'ShopFrequent', 'OpsiShop', 'OpsiVoucher', 'OpsiArchive', 'Shipyard', 'Meowfficer', 'Dorm'].includes(task)
            ? '启用后 ALAS 按配置自动执行购买。请核对商品筛选、货币和数量。'
            : '修改自动保存。点击时间旁的播放按钮可让任务立即到期，执行顺序由 ALAS 决定。'}
      </p>
      {data.report.state === 'running' && !inactive && allowEdit && !problem &&
        <p className="task-help">运行中可修改，ALAS 下次读取配置时生效。</p>}
    </Panel>}
  </>
  const groupsSection = <div className="config-groups" onBlur={flush}
      onCompositionStart={() => setComposing(true)} onCompositionEnd={() => setComposing(false)}>
        {groups.map(group => (
          <Panel compact key={group.group_name} id={'group-' + group.group_name}>
            <PanelHeading title={group.group_title} icon={<span className="group-indicator"/>}/>
            {group.items.map((field) => {
              const { path, title: label, help } = field
              const value = edits[path] ?? field.value
              const readonly = !field.editable
              return (
                <div className={'field-row' + (field.type === 'textarea' || (!field.options.length && isFilter(path, value)) ? ' field-row-multiline' : '') + (edits[path] !== undefined ? ' changed' : '')} key={path}>
                  <div className="field-label">
                    <label className="field-name" title={path + " · " + field.evidence} htmlFor={path}>{label}</label>
                    {!inactive && defaultEdits([field], edits).length > 0 && <button className="icon-button field-reset"
                      title="恢复默认值" aria-label={'恢复默认值 · ' + label}
                      onClick={() => settings.batch(defaultEdits([field], edits))}><RotateCcw size={13}/></button>}
                    {field.native && <span className="small-label">ALAS 管理</span>}
                    {help && help !== 'help' && help !== field.arg && <p>{htmlToPlainText(help)}</p>}
                    {readonly && !field.native && allowEdit && <span className="small-label">只读</span>}
                  </div>
                  <div className="field-control">
                    {readonly ? (
                      <output id={path}>{String(value)}</output>
                    ) : (
                      <FieldInput
                        id={path}
                        value={value}
                        label={label}
                        type={field.type}
                        disabled={inactive}
                        options={field.options.map((pair) => pair[0])}
                        translateOption={(option) =>
                          field.options.find((pair) => pair[0] === option)?.[1] || String(option)
                        }
                        onChange={(next) => change(field, next)}
                      />
                    )}
                    {!readonly && path === task + '.Scheduler.NextRun' && (
                      <div className="field-actions">
                        <button type="button" className="button subtle icon-only"
                          aria-label="立刻运行" title="立刻运行" disabled={inactive}
                          onClick={() => {
                            // AP clears NextRun. ALAS supplies its own immediately-due default.
                            change(field, '')
                            flush()
                          }}><Play size={15}/></button>
                      </div>
                    )}
                  </div>
                </div>
              )
            })}
          </Panel>
        ))}
        {!groups.length && <p className="empty">没有匹配的配置项</p>}
  </div>
  return <>
    <div
      ref={setGridNode}
      className={`task-config-page task-config-modern${schedulerPosition === 'left' ? ' rail-left' : ''}${railVisibility === 'hidden' ? ' rail-hidden' : ''}${directoryFolded ? ' directory-folded' : ''}${railFolded ? ' rail-folded' : ''}${popout ? ` pop-${popout}` : ''}`}
      style={layout.railWidth ? ({'--modern-rail-width': `${layout.railWidth}px`} as CSSProperties) : undefined}
    >
      <h1 className="sr-only">{panel.title}</h1>
      <div className="task-config-settings">
        {/* 换任务时重挂内容列，触发该任务的卡片入场。 */}
        <div className="task-config-settings-inner" key={task}>{head}
          {standalone && task === 'Alas' && !onlyEditable && (!keyword || '模拟器地址 连接 游戏客户端 服务器 区服 设备 OnePush 通知'.toLowerCase().includes(keyword)) &&
            <ConnectionSettings pending={settings.pending}/>}
          {groupsSection}</div>
      </div>
      {directory}
      <div ref={railRef} id="task-config-rail" role={popout === 'rail' ? 'dialog' : undefined} aria-modal={popout === 'rail' || undefined} tabIndex={popout === 'rail' ? -1 : undefined} className="task-config-rail-slot" aria-label={'调度器与任务计划'}>
        <div className="instance-page-rail-wrap">
          {rail}
          <ModernRailResizeHandle side={schedulerPosition}/>
          {popout === 'rail' && <button type="button" className="icon-button rail-pop-close rail-pop-close-rail" aria-label={'关闭'} onClick={() => setPopout(null)}><X size={15}/></button>}
        </div>
      </div>
      {/* 窄屏折叠后的边缘浮标：唤出对应侧列的抽屉；手动隐藏调度器栏（界面设置）时不给浮标 */}
      {directoryFolded && <button type="button" className="rail-fold-chip rail-fold-chip-directory" aria-label={'设置目录'} title={'设置目录'} aria-haspopup="dialog" aria-controls="task-config-directory" aria-expanded={popout === 'directory'} onClick={event => {openerRef.current = event.currentTarget; setPopout(current => current === 'directory' ? null : 'directory')}}><ListTree size={16}/></button>}
      {railFolded && railVisibility === 'shown' && <button type="button" className={`rail-fold-chip rail-fold-chip-rail${schedulerPosition === 'left' ? ' chip-left' : ' chip-right'}`} aria-label={'调度器与任务计划'} title={'调度器与任务计划'} aria-haspopup="dialog" aria-controls="task-config-rail" aria-expanded={popout === 'rail'} onClick={event => {openerRef.current = event.currentTarget; setPopout(current => current === 'rail' ? null : 'rail')}}>{schedulerPosition === 'left' ? <PanelLeft size={16}/> : <PanelRight size={16}/>}</button>}
      {popout && <div className="task-config-pop-backdrop" onClick={() => setPopout(null)}/>}
    </div>
  </>
}
