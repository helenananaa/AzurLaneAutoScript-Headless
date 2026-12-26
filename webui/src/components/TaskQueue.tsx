/* Adapted wess09/AzurPilot frontend/src/components/TaskQueue.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-20 */
import { queueGroups } from '../app/monitorPreferences'
import { useLayoutEffect, useRef, useSyncExternalStore } from 'react'
import { Link } from 'react-router-dom'
import { ContextMenu } from './ContextMenu'
import { RunNowMenu, useTaskActions } from './RunNowMenu'
import type { Controls } from './useSchedulerControls'
import { SaveStatus } from './useTaskSettings'
import { Play, ChevronRight } from 'lucide-react'
import type { Overview, Task as QueueTask } from '../api/types'
/** 条目位置。用布局坐标：它不含脚本正在写的 transform，
 *  动画没停时也能读到真实位置。 */
type Box = { left: number; top: number }

/** 条目位置与尺寸。条目被移除后，靠它才能在原地画出一份等大的副本。 */
type Placement = Box & { width: number; height: number }

/** 条目在文档里的布局坐标：沿 offsetParent 链累加到 body，
 *  谁当 offsetParent 都得到同一套数值；动画未结束时读到的仍是真实落点。 */
function documentBox(node: HTMLElement) {
  let left = 0
  let top = 0
  for (let step: HTMLElement | null = node; step; step = step.offsetParent as HTMLElement | null) {
    left += step.offsetLeft
    top += step.offsetTop
    if (step === document.body) break
  }
  return { left, top }
}

/** 一次渲染前后同一条目发生位移时的起止偏移；不足 1px 的抖动不算移动。
 *  返回空表示不必为这条播动画。 */
export function movedBy(before: Box | undefined, after: Box) {
  if (!before) return null
  const dx = before.left - after.left
  const dy = before.top - after.top
  if (Math.abs(dx) < 1 && Math.abs(dy) < 1) return null
  return { dx, dy }
}

export function TaskQueue({ instance, data, controls }: { instance: number; data: Overview; controls: Controls }) {
  const { menuItems, canRun, run } = useTaskActions(data, controls)
  const grouped = useSyncExternalStore(queueGroups.subscribe, queueGroups.read, queueGroups.read) === 'grouped'
  const positions = useRef(new Map<string, Placement>())
  const known = useRef(new Set<string>())
  const list = useRef<HTMLDivElement>(null)
  const heights = useRef(new Map<string, number>())
  const snapshots = useRef(new Map<string, HTMLElement>())
  const synced = useRef(false)
  const host = useRef<HTMLDivElement | null>(null)

  useLayoutEffect(() => {
    const container = list.current
    if (!container) {
      synced.current = false
      return
    }
    // 容器被换掉时，先前的记账对新节点作废，重新建基准。
    const fresh = !synced.current || host.current !== container
    synced.current = true
    host.current = container
    if (fresh) {
      known.current.clear()
      heights.current.clear()
    }
    const previous = fresh ? new Map<string, Placement>() : positions.current
    const next = new Map<string, Placement>()
    const moving: { element: HTMLElement; state: string; dx: number; dy: number }[] = []
    const arrived: HTMLElement[] = []
    const bodies: HTMLElement[] = []
    // 条目只在列表内部移动，位移不会超过列表自身尺寸。
    const span = { w: container.offsetWidth, h: container.offsetHeight }
    // 减去容器自身的位置，条目坐标即与容器相对，整页位移不会算成条目在动。
    const origin = documentBox(container)
    for (const body of container.querySelectorAll<HTMLElement>('.rail-queue-body')) {
      bodies.push(body)
      const state = body.closest('.rail-queue-group')?.className.split(' ').pop() ?? ''
      for (const element of body.querySelectorAll<HTMLElement>('[data-task]')) {
        // 键带上组名：同一条目换组后是另一个节点，位置按组分别记账。
        const key = `${state}/${element.dataset.task}`
        const box = documentBox(element)
        const after = {
          left: box.left - origin.left,
          top: box.top - origin.top,
          width: element.offsetWidth,
          height: element.offsetHeight,
        }
        // 这一轮结束后元素可能已被移除，动画要用它当替身。
        snapshots.current.set(key, element.cloneNode(true) as HTMLElement)
        next.set(key, after)
        const shift = movedBy(previous.get(key), after)
        if (shift && Math.abs(shift.dx) <= span.w && Math.abs(shift.dy) <= span.h)
          moving.push({ element, state, ...shift })
      }
    }
    const departed: { key: string; box: Placement }[] = []
    for (const [key, box] of previous) {
      if (!next.has(key)) departed.push({ key, box })
    }
    for (const element of container.querySelectorAll<HTMLElement>('[data-task]')) {
      const state = element.closest('.rail-queue-group')?.className.split(' ').pop() ?? ''
      if (!known.current.has(`${state}/${element.dataset.task}`)) arrived.push(element)
    }
    for (const key of next.keys()) known.current.add(key)
    // 首次记录只建立基准，不播动画。
    positions.current = next
    // 正在塌陷的分组只播塌陷动画。
    const collapsing = new Set(departed.map(({ key }) => key.split('/')[0]))
    if (fresh || matchMedia('(prefers-reduced-motion: reduce)').matches) return
    // 组的挤压缩放：高度骤变会让下方内容瞬移，补间后容器不再跳。
    for (const body of bodies) {
      const state = body.closest('.rail-queue-group')?.className.split(' ').pop() ?? ''
      const target = body.offsetHeight
      const seen = heights.current.get(state)
      // 动画中途量到的 offsetHeight 是中间值，取两者较大者当起点。
      const from = seen === undefined ? undefined : Math.max(seen, target)
      heights.current.set(state, target)
      if (from === undefined || from === target || collapsing.has(state)) continue
      body.animate([{ height: `${from}px` }, { height: `${target}px` }], {
        duration: 260,
        easing: 'cubic-bezier(.22, .61, .36, 1)',
      })
    }
    for (const { element, state, dx, dy } of moving) {
      if (collapsing.has(state)) continue
      element.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: 'none' }], {
        duration: 320,
        easing: 'cubic-bezier(.22, .61, .36, 1)',
      })
    }
    // 插入：在腾出的空位中心自小放大。
    for (const element of arrived) {
      element.animate(
        [
          { opacity: 0, transform: 'scale(.72)' },
          { opacity: 1, transform: 'none' },
        ],
        { duration: 260, easing: 'cubic-bezier(.22, .61, .36, 1)' },
      )
    }
    // 移除：把副本送回原位收缩塌陷；它塌掉的就是腾出的那段高度。
    for (const { key } of departed) {
      const source = snapshots.current.get(key)
      const state = key.split('/')[0] ?? ''
      const body = container.querySelector<HTMLElement>(`.rail-queue-group.${state} .rail-queue-body`)
      const target = heights.current.get(state)
      if (!source || !body || target === undefined) continue
      const gap = Number.parseFloat(getComputedStyle(body).rowGap) || 0
      // 这一组的高度由「目标值 + 离场条目」收缩到目标值。
      body.animate([{ height: `${target + source.offsetHeight + gap}px` }, { height: `${target}px` }], {
        duration: 260,
        easing: 'cubic-bezier(.22, .61, .36, 1)',
      })
      source.style.pointerEvents = 'none'
      body.appendChild(source)
      const animation = source.animate(
        [
          {
            opacity: 1,
            transform: 'scale(1)',
            height: `${source.offsetHeight}px`,
            marginBottom: `${gap}px`,
            offset: 0,
          },
          {
            opacity: 0,
            transform: 'scale(.86)',
            height: `${source.offsetHeight}px`,
            marginBottom: `${gap}px`,
            offset: 0.4,
          },
          { opacity: 0, transform: 'scale(.86)', height: '0px', marginBottom: '0px', offset: 1 },
        ],
        { duration: 260, easing: 'cubic-bezier(.22, .61, .36, 1)' },
      )
      animation.finished.then(() => source.remove()).catch(() => source.remove())
    }
  }, [data.tasks, grouped])
  const labels = { running: '运行中', pending: '已到期', waiting: '已排期', disabled: '已停用' }
  const tasks = data.tasks.filter((task) => task.enabled)
  function renderTask(task: QueueTask) {
    const nextRun = task.nextRun?.replace('T', ' ').trim()
    return (
      <ContextMenu key={task.name} items={menuItems(task)}>
      <div data-task={task.name} className={`rail-task-item ${task.state}`}>
      <Link className="rail-task-link" to={`/i/${instance}/task/${task.name}`}>
        <div className="rail-task-main">
          <strong>{task.title}</strong>
          {nextRun && <small>{nextRun}</small>}
        </div>
        {
          <span className={`rail-task-state ${task.state}`}>
            {task.state === 'running' && (
              <span className="thinking-dots" aria-hidden="true">
                <i />
                <i />
                <i />
              </span>
            )}
            <span className="state-label">{labels[task.state]}</span>
          </span>
        }
        <ChevronRight size={13} />
      </Link>
      {task.state === 'waiting' && canRun(task) && <button type="button" className="icon-button rail-now-action"
          aria-label={'立刻运行' + task.title} title="立刻运行" onClick={() => run([task.name])}><Play size={14}/></button>}
      </div>
      </ContextMenu>
    )
  }

  return (
    <div className="rail-task-list" ref={list}>
      <div className="rail-task-heading">
        <strong>任务计划</strong>
        <span>{tasks.length}</span>
        <RunNowMenu data={data} controls={controls}/>
      </div>
      {location.hash.endsWith('/overview') && (controls.settings.problem || controls.settings.pending || controls.settings.saved) &&
        <div className="queue-save"><SaveStatus settings={controls.settings}/></div>}
      {grouped && tasks.length ? (['running','pending','waiting'] as const).map(key => {
        const rows = tasks.filter(t => t.state === key)
        return rows.length ? <section key={key} className={'rail-queue-group rail-queue-section ' + key} aria-label={labels[key]}>
          <strong className="queue-group-label">{labels[key]} · {rows.length}</strong>
          <div className="rail-queue-body">{rows.map(renderTask)}</div>
        </section> : null
      }) : <section className="rail-queue-group tasks" aria-label="已启用任务">
        <div className="rail-queue-body">
          {tasks.map(renderTask)}
          {!tasks.length && <p className="empty">{data.config ? '没有已启用任务' : '计划暂不可用'}</p>}
        </div>
      </section>}
    </div>
  )
}
