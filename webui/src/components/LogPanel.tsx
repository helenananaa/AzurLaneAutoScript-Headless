/* Adapted wess09/AzurPilot frontend/src/components/LogPanel.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-20 */
import { Select } from './Select'
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { ArrowDownUp, Download, Pause, Play, Search, Terminal, Trash2 } from 'lucide-react'
import { Input } from './ui/input'
import { LogLine } from './log-panel/log-line'
import { LOG_LEVELS, filterLogEntries, loadLogDescending, loadLogLevel } from './log-panel/prefs'
import {
  findVisibleRange,
  logWindowTop,
  safeRaf,
  safeCancelRaf,
  OVERSCAN_BUFFER_PX,
} from './log-card-view/virtual'
import {
  LOG_ENTRY_LIMIT,
  LOG_LINE_RE,
  LINE_HEIGHT_ESTIMATE,
  PURE_RULE_RE,
  VIRTUAL_LINE_THRESHOLD,
  buildLineLayout,
  followStep,
} from './log-panel/buffer'
import type { LogEntry, Logs } from '../api/types'

function line(entry: LogEntry) {
  // ALAS emits a short local date; preserve it for filtering and export.
  const parsed = /^(\d\d-\d\d )?(\d\d:\d\d:\d\d)\s+(.*)$/.exec(entry.text)
  if (!parsed) return entry
  if (/^[═─]{3}/.test(parsed[3] ?? '')) return { ...entry, text: parsed[3] ?? '' }
  return { ...entry, text: entry.level + ' ' + (parsed[1] ?? '') + parsed[2] + ' │ ' + parsed[3] }
}
export function LogPanel({ instance, logs, active }: { instance: string; logs: Logs; active: boolean }) {
  const entries = useMemo(() => logs.entries.map(line), [logs.entries])
  const [search, setSearch] = useState('')
  const [level, setLevel] = useState(() => loadLogLevel(instance))
  const [filtersOpen, setFiltersOpen] = useState(false)
  const [follow, setFollow] = useState(true)
  const [descending, setDescending] = useState(() => loadLogDescending(instance))
  const [floor, setFloor] = useState(0)
  const scroll = useRef<HTMLDivElement>(null)
  const freshFrom = useRef<number | null>(null)
  useEffect(() => {
    if (logs.reset) setFloor(0)
  }, [logs.reset])
  function updateLevel(next: string) {
    setLevel(next)
    try {
      localStorage.setItem(`alas-headless.log.level.${instance}`, next)
    } catch {
      /* 无存储权限时仅本页生效。 */
    }
  }

  function toggleOrder() {
    setDescending((previous) => {
      const next = !previous
      try {
        localStorage.setItem(`alas-headless.log.order.${instance}`, next ? 'desc' : 'asc')
      } catch {
        /* 存储不可用时仅本次会话生效。 */
      }
      return next
    })
  }

  useLayoutEffect(() => {
    freshFrom.current = entries.at(-1)?.id ?? null
  }, [entries])

  useLayoutEffect(() => {
    if (!active || !follow || !scroll.current) return
    const container = scroll.current
    // 量与写都放进 rAF：layout effect 阶段刚改完 DOM，此刻读 scrollHeight 会强制同步布局；
    // 每帧只在帧首读一次 scrollTop、帧尾写一次。
    // 只改日志容器自身的滚动位置，不会像尾部元素的 scrollIntoView 那样连带滚动整个页面。
    let frame = requestAnimationFrame(function step() {
      const top = container.scrollTop
      const target = descending ? 0 : container.scrollHeight - container.clientHeight
      const remaining = target - top
      /* 与目标相距超过一屏：直接落位，不做逐帧滚入。 */
      if (Math.abs(remaining) > container.clientHeight) {
        container.scrollTop = target
        return
      }
      if (Math.abs(remaining) <= 1) {
        if (remaining !== 0) container.scrollTop = target
        return
      }
      container.scrollTop = top + followStep(remaining)
      frame = requestAnimationFrame(step)
    })
    return () => cancelAnimationFrame(frame)
  }, [entries, follow, active, descending])

  // 预览时仍收取日志并更新摘要，但冻结隐藏列表，保留滚动位置和卡片展开状态。
  const lastVisible = useRef(entries)
  useLayoutEffect(() => {
    if (active) lastVisible.current = entries
  }, [active, entries])
  const displayed = active ? entries : lastVisible.current
  const searchLower = search.trim().toLowerCase()
  const visible = useMemo(
    () => filterLogEntries(displayed, floor, level, searchLower),
    [displayed, floor, level, searchLower],
  )
  // 倒序只反转渲染顺序；相邻行的居中标题判断是对称的（前后都要求是分割线），不受影响。
  const ordered = useMemo(() => (descending ? [...visible].reverse() : visible), [descending, visible])

  /* 经典视图行数超过阈值时只渲染视口附近的行，其余用占位高度撑住滚动条。 */
  const virtualLines = ordered.length >= VIRTUAL_LINE_THRESHOLD
  const lineHeights = useRef(new Map<number, number>())
  const lineNodes = useRef(new Map<Element, number>())
  const lineObserver = useRef<ResizeObserver | null>(null)
  const [lineVersion, setLineVersion] = useState(0)
  const [lineScroll, setLineScroll] = useState({ top: 0, client: 0 })

  useEffect(() => {
    if (!virtualLines) return
    const container = scroll.current
    if (!container) return
    const sync = () => {
      const top = logWindowTop(container.scrollTop)
      const client = container.clientHeight
      setLineScroll((previous) =>
        previous.top === top && previous.client === client ? previous : { top, client },
      )
    }
    sync()
    let rafId: number | null = null
    const onScroll = () => {
      if (rafId !== null) return
      rafId = safeRaf(() => {
        rafId = null
        sync()
      })
    }
    container.addEventListener('scroll', onScroll, { passive: true })
    let observer: ResizeObserver | null = null
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(sync)
      observer.observe(container)
    }
    return () => {
      container.removeEventListener('scroll', onScroll)
      if (rafId !== null) safeCancelRaf(rafId)
      observer?.disconnect()
    }
  }, [virtualLines])

  /* 只观察窗口内已渲染的行：高度实测后替换占位值，未渲染的行继续用估算高度。 */
  useLayoutEffect(() => {
    if (!virtualLines || typeof ResizeObserver === 'undefined') return
    const container = scroll.current
    if (!container) return
    if (!lineObserver.current) {
      lineObserver.current = new ResizeObserver((entries) => {
        let changed = false
        for (const entry of entries) {
          const id = lineNodes.current.get(entry.target)
          /* contentRect 不含 padding，行高要按 border box 取。 */
          const height = entry.borderBoxSize?.[0]?.blockSize ?? entry.contentRect.height
          if (id === undefined || height <= 0 || lineHeights.current.get(id) === height) continue
          lineHeights.current.set(id, height)
          changed = true
        }
        if (changed) setLineVersion((version) => version + 1)
      })
    }
    const live = new Set<Element>()
    for (const node of container.querySelectorAll('[data-line-id]')) {
      live.add(node)
      lineNodes.current.set(node, Number((node as HTMLElement).dataset.lineId))
      lineObserver.current.observe(node)
    }
    for (const node of [...lineNodes.current.keys()]) {
      if (live.has(node)) continue
      lineObserver.current.unobserve(node)
      lineNodes.current.delete(node)
    }
  })

  useEffect(
    () => () => {
      lineObserver.current?.disconnect()
      lineObserver.current = null
    },
    [],
  )

  useEffect(() => {
    const heights = lineHeights.current
    if (heights.size <= 2 * LOG_ENTRY_LIMIT) return
    const retained = new Set(entries.map((entry) => entry.id))
    for (const id of heights.keys()) {
      if (!retained.has(id)) heights.delete(id)
    }
    setLineVersion((version) => version + 1)
  }, [entries])

  const lineLayout = useMemo(
    () => (virtualLines ? buildLineLayout(ordered, lineHeights.current, LINE_HEIGHT_ESTIMATE) : null),
    [ordered, lineVersion, virtualLines],
  )

  // clientHeight 首次量到前为 0，按 800 兜底一屏高度。
  const [lineStart, lineEnd] = lineLayout
    ? findVisibleRange(
        lineLayout.offsets,
        lineLayout.heights,
        lineScroll.top - OVERSCAN_BUFFER_PX,
        lineScroll.top + (lineScroll.client || 800) + OVERSCAN_BUFFER_PX,
        ordered.length,
      )
    : [0, Math.max(0, ordered.length - 1)]

  function download() {
    const exported = ordered
    const url = URL.createObjectURL(
      new Blob([exported.map((entry) => entry.text).join('\n')], { type: 'text/plain;charset=utf-8' }),
    )
    const link = document.createElement('a')
    link.href = url
    link.download = `${instance}-logs.txt`
    link.click()
    URL.revokeObjectURL(url)
  }

  return (
    <section className="log-panel">
      <div className="log-toolbar" aria-label={'日志工具'}>
        <span className="log-total">
          {visible.length} 条{logs.error && ' · ' + logs.error}
        </span>
        <button
          className={`icon-button ${search || level !== 'ALL' ? 'filter-active' : ''}`}
          aria-label={filtersOpen ? '收起筛选' : '展开筛选'}
          title={'搜索与筛选'}
          aria-expanded={filtersOpen}
          aria-controls="log-filters"
          onClick={() => setFiltersOpen(!filtersOpen)}
        >
          <Search size={15} />
        </button>
        <button
          className="icon-button"
          onClick={() => setFollow(!follow)}
          aria-label={follow ? '暂停跟随' : '恢复跟随'}
        >
          {follow ? <Pause size={15} /> : <Play size={15} />}
        </button>
        <button
          className="icon-button"
          onClick={toggleOrder}
          aria-label={'切换日志顺序'}
          aria-pressed={descending}
          title={descending ? '新到旧' : '旧到新'}
        >
          <ArrowDownUp size={15} />
        </button>
        <button
          className="icon-button"
          title="清空当前视图"
          aria-label="清空当前视图"
          onClick={() => setFloor(entries.at(-1)?.id ?? 0)}
        >
          <Trash2 size={15} />
        </button>
        <button className="text-button" onClick={download} aria-label={'导出当前日志'}>
          <Download size={15} />
          {'导出'}
        </button>
      </div>
      {filtersOpen && (
        <div className="log-filters" id="log-filters">
          <div className="search-box">
            <Search
              size={15}
              className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-muted-foreground"
            />
            <Input
              type="search"
              aria-label={'搜索日志'}
              placeholder={'筛选日志内容…'}
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </div>
          <Select aria-label={'级别'} value={level} onChange={(event) => updateLevel(event.target.value)}>
            {LOG_LEVELS.map((item) => (
              <option key={item} value={item}>
                {item === 'ALL' ? '所有级别' : item}
              </option>
            ))}
          </Select>
          <span>{entries.length} 条</span>
        </div>
      )}
      <div className="log-content" ref={scroll} aria-label="运行日志" tabIndex={0}>
        {visible.length ? (
          <>
            {lineLayout && lineStart > 0 && (
              <div style={{ height: lineLayout.offsets[lineStart] }} aria-hidden="true" />
            )}
            {ordered.slice(lineStart, lineEnd + 1).map((entry, offset) => {
              const index = lineStart + offset
              const prev = ordered[index - 1]
              const next = ordered[index + 1]
              const isCenterByContext = Boolean(
                prev &&
                  next &&
                  PURE_RULE_RE.test(prev.text.trim()) &&
                  prev.text.includes('═') &&
                  PURE_RULE_RE.test(next.text.trim()) &&
                  next.text.includes('═') &&
                  !PURE_RULE_RE.test(entry.text.trim()) &&
                  !LOG_LINE_RE.test(entry.text.trim()),
              )
              return (
                <LogLine
                  key={entry.id}
                  entry={entry}
                  search={search}
                  isCenter={isCenterByContext}
                  fresh={freshFrom.current !== null && entry.id > freshFrom.current}
                />
              )
            })}
            {lineLayout && lineEnd < ordered.length - 1 && (
              <div
                style={{
                  height:
                    lineLayout.total -
                    (lineLayout.offsets[lineEnd] ?? 0) -
                    (lineLayout.heights[lineEnd] ?? 0),
                }}
                aria-hidden="true"
              />
            )}
          </>
        ) : (
          <div className="empty">
            <Terminal size={25} />
            <strong>{entries.length ? '没有可显示的日志' : '等待新日志'}</strong>
            {entries.length ? (
              <button
                className="text-button"
                onClick={() => {
                  setSearch('')
                  updateLevel('ALL')
                  setFloor(0)
                }}
              >
                恢复全部日志
              </button>
            ) : (
              <span>收到当前实例的原生记录后会自动显示</span>
            )}
          </div>
        )}
      </div>
    </section>
  )
}
