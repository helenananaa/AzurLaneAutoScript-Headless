import type { Action, Change, Settings, Bootstrap } from './types'

async function request<T>(path: string, signal?: AbortSignal, session?: string, body?: object): Promise<T> {
  const headers = new Headers({ 'X-ALAS-Client': '1' })
  if (session) {
    headers.set('X-ALAS-Session', session)
    headers.set('Content-Type', 'application/json')
  }
  const res = await fetch('./api/' + path, {
    method: body ? 'POST' : 'GET',
    mode: 'same-origin',
    cache: 'no-store',
    headers,
    signal: signal ?? AbortSignal.timeout(body ? 30000 : 8000),
    body: body ? JSON.stringify(body) : undefined,
  })
  const result = await res.json()
  if (!res.ok) throw new Error(result.message || '服务未能完成请求')
  return result
}
export const bootstrap = () => request<Bootstrap>('bootstrap')
export const readSettings = (id: number, rev: string, signal: AbortSignal) =>
  request<Settings>('settings/' + id + '?revision=' + encodeURIComponent(rev), signal)
export const execute = (session: string, id: number, revision: string, action: Action, changes: Change[]) =>
  request<{ message: string }>('action/' + id, undefined, session, {
    revision,
    action,
    confirmed: true,
    changes,
  })
