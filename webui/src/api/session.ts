import type { Activation } from './profiles'
import { useCallback, useEffect, useState } from 'react'
import { bootstrap, apiBase, deviceHost, remoteId, commitDeviceRoute } from './client'
import type { Logs, Packet, Status, Overview } from './types'
import { mergeLogEntries } from '../components/log-panel/buffer'

// The API retains its original unsuccessful total for older clients.
export function outcomeCounts({failed, deferred = 0}: {failed: number; deferred?: number}) {
  const delayed = Number.isInteger(deferred) && deferred >= 0 && deferred <= failed ? deferred : 0
  return {failed: failed - delayed, deferred: delayed}
}

export function commandTitle(data: Overview, command: string) {
  const name = command.replaceAll('_', '').toLowerCase()
  if (name === 'gotomain') return '返回母港'
  return data.tasks.find(task => task.name.toLowerCase() === name)?.title || command
}

export const statusLabel: Record<Status, string> = {
  running: '运行中',
  starting: '启动中',
  stopping: '停止中',
  idle: '待命',
  stopped: '已退出',
  error: '读取失败',
  failed: '异常退出',
  unknown: '待核实',
  foreign: '其他配置占用',
}
export const modeLabel = { readonly: '只读模式', control: '控制模式', demo: '演示模式' }
export function useSession(index: number,initial?:Activation) {
  const [workspace, setWorkspace] = useState<string|undefined>(initial?.bootstrap.active)
  const [packet, setPacket] = useState<Packet|undefined>(initial?.packet)
  const [session, setSession] = useState(initial?.bootstrap.session??'')
  const [failure, setFailure] = useState('')
  const [attempt, setAttempt] = useState(0)
  const reconnect = useCallback(() => setAttempt((n) => n + 1), [])
  useEffect(() => {
    if(initial?.offline)return
    let ended = false
    let socket: WebSocket | undefined
    let timer: number
    let timeout: number
    let prepared=attempt===0?initial?.bootstrap:undefined
    if(!prepared)setSession('')
    setFailure('')
    function retry() {
      if (ended) return
      clearTimeout(timeout)
      setSession('')
      setFailure(remoteId?'运行主机连接中断，运行结果未知。请检查主机后重新连接。':'与本机服务的连接已中断，正在重连')
      timer = window.setTimeout(open, 2500)
    }
    async function open() {
      try {
        const info = prepared ?? await bootstrap()
        prepared=undefined
        if (ended) return
        if (info.standalone && !info.labels.length) {
          if(remoteId && !deviceHost && location.hash.endsWith('/device'))commitDeviceRoute(remoteId)
          location.hash = (remoteId || deviceHost) ? '#/setup?page=devices' : '#/setup'
          return
        }
        if (!Number.isInteger(index) || index < 0 || index >= info.labels.length) {
          setFailure('当前实例不存在，请返回首个实例')
          return
        }
        if (info.version !== 1) throw Error('版本不兼容')
        const endpoint = new URL(apiBase + 'live/' + index, location.href)
        endpoint.protocol = 'ws:'
        if (info.standalone && info.active) endpoint.searchParams.set('profile', info.active)
        const ws = (socket = new WebSocket(endpoint, [
          'alas.v1',
          info.session,
        ]))
        const heartbeat = () => {
          clearTimeout(timeout)
          timeout = window.setTimeout(() => {
            setSession('')
            setFailure('运行服务响应超时，正在重连')
            ws.close()
          }, 8500)
        }
        heartbeat()
        let first = true
        ws.onclose = (event) => {
          if (ended || ws !== socket) return
          if (event.code === 4001) {
            clearTimeout(timeout)
            // Keep the current shell until its replacement has a full snapshot.
            void open()
          } else retry()
        }
        ws.onmessage = (event) => {
          if (ended || ws !== socket) return
          heartbeat()
          const next: Packet | { logs: Logs; read_at: string } = JSON.parse(event.data)
          const fresh = first
          if (fresh && (!('view' in next) || next.view.id !== index)) return
          first = false
          if (fresh) setWorkspace(info.standalone ? info.active : undefined)
          setPacket((old) => {
            if ('view' in next && next.view.id !== index) return old
            const base = 'view' in next ? next : old
            if (!base || base.view.id !== index) return old
            const delta = 'view' in next ? next.view.logs : next.logs
            const entries = mergeLogEntries(fresh ? [] : old?.view.logs.entries ?? [], delta.entries, delta.reset)
            return {
              ...base,
              view: {
                ...base.view,
                read_at: 'view' in next ? next.view.read_at : next.read_at,
                logs: { ...delta, entries },
              },
            }
          })
          setSession(info.session)
          setFailure('')
        }
      } catch {
        retry()
      }
    }
    void open()
    return () => {
      ended = true
      clearTimeout(timeout)
      clearTimeout(timer)
      socket?.close()
    }
  }, [index, attempt])
  const visible = packet?.view.id === index ? packet : undefined
  if(visible && remoteId && failure && !session){
    const previous=visible.view
    const running=previous.can_stop||['starting','running','stopping'].includes(previous.report.state)
    const detail=running?'运行中与主机断开，任务可能仍在运行。请重连核对，未发送停止或重启命令。':failure
    const view:Overview={...previous,can_edit:false,can_start:false,can_stop:false,
      game:previous.game?{...previous.game,live:false}:null,
      report:{...previous.report,state:'error',detail,current_task:''}}
    return {workspace,packet:{...visible,view},session,failure:detail,reconnect}
  }
  if (visible?.view.game && !session && visible.view.game.live) {
    const game = { ...visible.view.game, live: false }
    return { workspace, packet: { ...visible, view: { ...visible.view, game } }, session, failure, reconnect }
  }
  return { workspace, packet: visible, session, failure, reconnect }
}
