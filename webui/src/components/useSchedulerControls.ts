/* Adapted wess09/AzurPilot frontend/src/components/useSchedulerControls.ts · c8ddc0c6f · GPL-3.0-only · modified 2026-12-22 */
import { useEffect, useRef, useState } from 'react'
import { useTaskSettings } from './useTaskSettings'
import type { Action, Overview, Settings } from '../api/types'
import { execute } from '../api/client'

export type Intent = {
  action: Exclude<Action, 'save'>
  target: Overview
}

function actionRevision(action: Intent['action'], target: Overview) {
  return action === 'stop' && target.stop_revision ? target.stop_revision : target.revision
}

export function useSchedulerControls(data: Overview, session: string, editing: boolean, initial?:Settings,
  profileKey='', offline=false) {
  const [busy, setBusy] = useState(false)
  const settings = useTaskSettings(data, session, editing, initial, profileKey, offline)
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
      actionRevision(intent.action, intent.target) !== actionRevision(intent.action, data) ||
      intent.target.id !== data.id)
  const confirm = async () => {
    if (!intent || busyRef.current || stale) return
    const { target, action } = intent
    busyRef.current = true
    setBusy(true)
    try {
      const response = await execute(session, target.id, actionRevision(action, target), action, [])
      if (instanceRef.current !== target.id) return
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
  const disconnected = offline || (!!profileKey && !session)
  const disabled = busy || (!disconnected && ((!isRunning && settings.pending) || !session || !(isRunning ? data.can_stop : data.can_start)))
  const toggleScheduler = () => {
    if(disconnected){
      setResult({error:true,message:'运行主机未连接，无法提交调度命令。请在实例管理中连接主机并核对运行状态。'})
      return
    }
    if(!isRunning && settings.hasDraft){
      setResult({error:true,message:'请先处理此模板的离线修改，再启动调度。'})
      return
    }
    if (!disabled) setIntent({ target: data, action: isRunning ? 'stop' : 'start' })
  }
  return {
    settings,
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
