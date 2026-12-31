/* Adapted wess09/AzurPilot frontend/src/components/useSchedulerControls.ts · c8ddc0c6f · GPL-3.0-only · modified 2026-12-22 */
import { useRef, useState } from 'react'
import { useTaskSettings } from './useTaskSettings'
import type { Overview, Settings } from '../api/types'
import { execute } from '../api/client'

export function useSchedulerControls(data: Overview, session: string, editing: boolean, initial?:Settings,
  profileKey='', offline=false) {
  const [busy, setBusy] = useState(false)
  const settings = useTaskSettings(data, session, editing, initial, profileKey, offline)
  const busyRef = useRef(false)
  const target = profileKey + '/' + data.id
  const instanceRef = useRef(target)
  instanceRef.current = target
  const [result, setResult] = useState<{ message: string; error: boolean }>()
  const isRunning = data.can_stop || data.report.state === 'running' || data.report.state === 'stopping'
  const running = data?.tasks.filter((task) => task.state === 'running').length ?? 0
  const pending = data?.tasks.filter((task) => task.state === 'pending').length ?? 0
  const waiting = data.tasks.filter((task) => task.state === 'waiting').length
  const disconnected = offline || (!!profileKey && !session)
  const disabled = busy || (!disconnected && ((!isRunning && settings.pending) || !session || !(isRunning ? data.can_stop : data.can_start)))
  const toggleScheduler = async () => {
    if(disconnected){
      setResult({error:true,message:'运行主机未连接，无法提交调度命令。请在实例管理中连接主机并核对运行状态。'})
      return
    }
    if(!isRunning && settings.hasDraft){
      setResult({error:true,message:'请先处理此模板的离线修改，再启动调度。'})
      return
    }
    if (disabled || busyRef.current || !session) return
    const action = isRunning ? 'stop' : 'start'
    const revision = isRunning && data.stop_revision ? data.stop_revision : data.revision
    busyRef.current = true
    setBusy(true)
    try {
      const response = await execute(session, data.id, revision, action, [])
      if (instanceRef.current === target) setResult({ message: response.message, error: false })
    } catch (error) {
      if (instanceRef.current !== target) return
      const message =
        error instanceof TypeError || error instanceof DOMException
          ? '未收到确认，请先核对实例状态，不要重复提交'
          : (error as Error).message
      setResult({ message, error: true })
    } finally {
      busyRef.current = false
      setBusy(false)
    }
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
    result,
    setResult,
  }
}
export type Controls = ReturnType<typeof useSchedulerControls>
