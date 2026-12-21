/* Adapted wess09/AzurPilot frontend/src/pages/TaskConfig.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-20 */
import { useEffect, useState } from 'react'
import { useBlocker } from 'react-router-dom'
import { LockKeyhole, Save, Undo2, Settings2 } from 'lucide-react'
import { readSettings } from '../api/client'
import { htmlToPlainText } from '../app/htmlText'
import type { Overview, Settings, Value } from '../api/types'
import type { Controls } from '../components/useSchedulerControls'
import { FieldInput } from '../components/FieldInput'
import { Dialog } from '../components/Dialog'

export function TaskConfig({
  task,
  data,
  controls,
  online,
}: {
  task: string
  data: Overview
  controls: Controls
  online: boolean
}) {
  const [loaded, setLoaded] = useState<Settings>()
  const [edits, setEdits] = useState<Record<string, Value>>({})
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const changes = Object.entries(edits).map(([path, value]) => ({ path, value }))
  const dirty = changes.length > 0
  const stale = loaded && loaded.revision !== data.revision
  const blocker = useBlocker(dirty)
  const revision = dirty && loaded ? loaded.revision : data.revision
  useEffect(() => {
    if (!dirty) return
    function before(event: BeforeUnloadEvent) {
      event.preventDefault()
      event.returnValue = true
    }
    window.addEventListener('beforeunload', before)
    return () => window.removeEventListener('beforeunload', before)
  }, [dirty])
  useEffect(() => {
    const controller = new AbortController()
    setError('')
    readSettings(data.id, revision, controller.signal)
      .then((doc) => {
        if (!controller.signal.aborted) setLoaded(doc)
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message)
      })
    return () => controller.abort()
  }, [revision, data.id, attempt])
  const panel = loaded?.panels.find((t) => t.name === task)
  const inactive = !!stale || !online || controls.busy || !data.can_edit || !loaded?.writable || !!error
  const reload = () => {
    setEdits({})
    setLoaded(undefined)
    setAttempt((n) => n + 1)
  }
  if (error && !loaded)
    return (
      <div className="page-card empty">
        <p>{error}</p>
        <button className="button" onClick={reload}>
          重试
        </button>
      </div>
    )
  if (!loaded) return <div className="page-card empty">正在读取任务配置…</div>
  if (!panel) return <div className="page-card empty">该实例未提供这项任务，请从任务树选择其他面板。</div>
  const allowEdit = panel.groups.some((group) => group.items.some((item) => item.editable))
  return (
    <section className="task-config-settings page-card">
      <div className="page-title">
        <Settings2 size={21} />
        <h2>{panel.title}</h2>
        <code>{panel.name}</code>
        {(!allowEdit || inactive) && (
          <span className="count">
            <LockKeyhole size={14} />
            只读
          </span>
        )}
      </div>
      {stale && dirty ? (
        <div className="warning">
          配置已被更新。草稿保留在本页，请核对后重载。
          <button className="text-button" onClick={reload}>
            放弃草稿并重载
          </button>
        </div>
      ) : error ? (
        <div className="warning">
          {error} <button onClick={reload}>重试</button>
        </div>
      ) : (
        <p className="muted">
          {allowEdit
            ? '修改后可核对差异，下次启动生效。'
            : '仅展示 ALAS 配置。运行期间、只读模式或受保护的选项不可编辑。'}
        </p>
      )}
      <div className="task-config-settings-inner">
        {panel.groups.map((group) => (
          <section className="config-group" key={group.group_name}>
            <h3>{group.group_title}</h3>
            {group.items.map((field) => {
              const { path, title: label, help } = field
              const value = edits[path] ?? field.value
              const readonly = !field.editable
              return (
                <div className={'field-row' + (edits[path] !== undefined ? ' changed' : '')} key={path}>
                  <div className="field-label">
                    <label htmlFor={path}>{label}</label>
                    {field.native && <span className="small-label">ALAS 管理</span>}
                    {help && help !== 'help' && help !== field.arg && <p>{htmlToPlainText(help)}</p>}
                    <div className="field-meta">
                      <code>{field.arg}</code>
                      <span>{field.evidence}</span>
                    </div>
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
                        onChange={(next) =>
                          setEdits((prev) => {
                            const result = { ...prev }
                            if (next === field.value) delete result[path]
                            else result[path] = next
                            return result
                          })
                        }
                      />
                    )}
                  </div>
                </div>
              )
            })}
          </section>
        ))}
        {!panel.groups.length && <p className="empty">此任务没有可显示的设置。</p>}
      </div>
      {allowEdit && (
        <div className="save-bar">
          <button className="text-button" disabled={!dirty || controls.busy} onClick={() => setEdits({})}>
            <Undo2 size={16} />
            撤销更改
          </button>
          <button
            className="button primary"
            disabled={!dirty || inactive}
            onClick={() =>
              controls.setIntent({
                target: data,
                action: 'save',
                changes,
                before: Object.fromEntries(
                  panel.groups.flatMap((g) => g.items.map((f) => [f.path, f.value])),
                ),
                onSaved: () => {
                  setEdits({})
                  setLoaded(undefined)
                },
              })
            }
          >
            <Save size={16} />
            保存{dirty ? ' (' + changes.length + ')' : ''}
          </button>
        </div>
      )}
      {blocker.state === 'blocked' && (
        <Dialog
          title="放弃未保存的修改？"
          close={() => blocker.reset()}
          footer={
            <>
              <button className="button" onClick={() => blocker.reset()}>
                继续编辑
              </button>
              <button className="button danger" onClick={() => blocker.proceed()}>
                放弃并离开
              </button>
            </>
          }
        >
          当前任务有 {changes.length} 项修改还未保存。
        </Dialog>
      )}
    </section>
  )
}
