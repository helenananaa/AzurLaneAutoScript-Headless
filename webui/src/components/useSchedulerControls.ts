/* Adapted wess09/AzurPilot frontend/src/components/useSchedulerControls.ts · c8ddc0c6f · GPL-3.0-only · modified 2026-12-20 */
import { useEffect, useRef, useState } from 'react'
import type { Action, Change, Overview } from '../api/types'
import { execute } from '../api/client'

export type Intent = {
  action: Action
  target: Overview
  changes?: Change[]
  before?: Record<string, Change['value']>
  onSaved?: () => void
}

export function useSchedulerControls(data: Overview, session: string) {
  const [busy, setBusy] = useState(false)
  const busyRef = useRef(false)
  const instanceRef = useRef(data.id)
  instanceRef.current = data.id
  const [intent, setIntent] = useState<Intent>()
  const [result, setResult] = useState<{ message: string; error: boolean }>()
  const [invalidated, setInvalidated] = useState<Intent>()
  useEffect(() => {
    if (!session && intent) setInvalidated(intent)
  }, [session, intent])
  const stale =
    !!intent &&
    (!session ||
      invalidated === intent ||
      intent.target.revision !== data.revision ||
      intent.target.id !== data.id)
  const confirm = async () => {
    if (!intent || busyRef.current || stale) return
    const { target, action, changes = [], onSaved } = intent
    busyRef.current = true
    setBusy(true)
    try {
      const response = await execute(session, target.id, target.revision, action, changes)
      if (instanceRef.current !== target.id) return
      onSaved?.()
      setResult({ message: response.message, error: false })
    } catch (error) {
      if (instanceRef.current === target.id) {
        const message =
          error instanceof TypeError || error instanceof DOMException
            ? '未收到确认，请先核对实例状态，不要重复提交'
            : (error as Error).message
        setResult({ message, error: true })
      }
    } finally {
      busyRef.current = false
      setBusy(false)
      setIntent(undefined)
    }
  }
  const isRunning = data.can_stop || data.report.state === 'running' || data.report.state === 'stopping'
  const running = data?.tasks.filter((task) => task.state === 'running').length ?? 0
  const pending = data?.tasks.filter((task) => task.state === 'pending').length ?? 0
  const waiting = data.tasks.filter((task) => task.state === 'waiting').length
  const disabled = busy || !session || !(isRunning ? data.can_stop : data.can_start)
  const toggleScheduler = () => {
    if (!disabled) setIntent({ target: data, action: isRunning ? 'stop' : 'start' })
  }
  return {
    isRunning,
    running,
    pending,
    waiting,
    busy,
    disabled,
    toggleScheduler,
    intent,
    setIntent,
    confirm,
    stale,
    result,
    setResult,
  }
}
export type Controls = ReturnType<typeof useSchedulerControls>
