import { useEffect, useRef, useState } from 'react'
import { useBlocker } from 'react-router-dom'
import { Check, LoaderCircle } from 'lucide-react'
import { execute, readSettings } from '../api/client'
import type { Field, Overview, Settings, Value } from '../api/types'
import { Dialog } from './Dialog'

type Draft = Record<string, Value>
type Commit = { revision: string; sent: Draft }
type OfflineDraft = Record<string,{before:Value; value:Value}>

function readDraft(key:string):OfflineDraft {
  try{
    const value=key && localStorage.getItem(key)
    const rows=value?JSON.parse(value):{}
    const valid=(v:unknown)=>typeof v==='boolean'||typeof v==='string'
    if(rows&&typeof rows==='object'&&!Array.isArray(rows)&&Object.values(rows).every(
      item=>!!item && typeof item==='object' && 'before' in item && 'value' in item &&
        valid(item.before)&&valid(item.value)))return rows
  }catch{/* Storage may be unavailable. Saves surface the error below. */}
  return {}
}

// A running ALAS task writes progress and timers into the same file. Only
// carry an edit across that write if its original field is still unchanged.
function canRebase(doc: Settings, next: Settings, edits: Draft, commit?: Commit) {
  if (!doc.live_run || doc.live_run !== next.live_run || !next.writable) return false
  const fields = (settings: Settings) => new Map([...settings.panels.flatMap(panel =>
    panel.groups.flatMap(group => group.items)), ...(settings.priority ? [settings.priority] : []),
    ...(settings.failureIsolation ? [settings.failureIsolation] : [])]
    .map(field => [field.path, field] as const))
  const before = fields(doc)
  const after = fields(next)
  return Object.entries(edits).every(([path, value]) => {
    if (commit?.sent[path] === value) return true
    const current = after.get(path)
    return current?.editable && current.value === (commit?.sent[path] ?? before.get(path)?.value)
  })
}

export function useTaskSettings(data: Overview, session: string, editing: boolean, initial?:Settings,
  profileKey='', offline=false) {
  const key=profileKey?'alas.draft.v1/'+profileKey:''
  const [draft,setDraft]=useState(()=>readDraft(key))
  const draftRef=useRef(draft)
  const [doc, setDoc] = useState<Settings|undefined>(initial?.revision===data.revision?initial:undefined)
  const [edits, setEdits] = useState<Draft>({})
  const [saving, setSaving] = useState(false)
  const submitted = useRef<Draft | null>(null)
  const [commit, setCommit] = useState<Commit>()
  const [saved, setSaved] = useState(false)
  const [collision, setCollision] = useState(false)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [due, setDue] = useState(0)
  const [composing, setComposing] = useState(false)
  const dirty = Object.keys(edits).length > 0
  const pending = dirty || saving || !!commit
  const blocker = useBlocker(pending)
  const leaving = blocker.state === 'blocked'
  const online = !!session && data.can_edit && !offline
  const current = doc?.revision === data.revision
  // A socket update may precede the POST response. Never rebase queued
  // keystrokes onto a revision published by a different editor.
  const stale = dirty && !saving && !current && (!commit || (
    commit.revision !== data.revision && edits !== commit.sent
  ))
  const merging = stale && !!doc?.live_run && data.report.state === 'running' && data.can_edit
  const conflict = collision || (stale && !merging)
  const writable = !!doc?.writable && (online || offline) && !conflict && (current || saving || !!commit || merging)
  const refresh = !offline && editing && !!data.config && !current && !saving && !conflict
  const draftItems=Object.entries(draft)
  const hasDraft=draftItems.length>0
  const fields=new Map<string,Field>()
  if(hasDraft && doc){
    for(const panel of doc.panels)for(const group of panel.groups)for(const f of group.items)fields.set(f.path,f)
    if(doc.priority)fields.set(doc.priority.path,doc.priority)
    if(doc.failureIsolation)fields.set(doc.failureIsolation.path,doc.failureIsolation)
  }
  const draftConflict=!!doc && draftItems.some(([path,change])=>{
    const field=fields.get(path)
    return !field?.editable || (field.value!==change.before && field.value!==change.value)
  })
  const canSync=online&&writable&&current&&!pending&&!draftConflict&&!data.can_stop
  function persist(next:OfflineDraft){
    try{
      if(!key || JSON.stringify(readDraft(key))!==JSON.stringify(draftRef.current))
        throw Error('其他窗口已修改离线草稿，请刷新。')
      if(Object.keys(next).length)localStorage.setItem(key,JSON.stringify(next))
      else localStorage.removeItem(key)
      draftRef.current=next
      setDraft(next)
      setError('')
    }catch(e){setError((e as Error).message||'无法保存离线修改。')}
  }
  function sync(){
    if(!canSync)return
    const changes:[Field,Value][]=[]
    for(const [path,row] of draftItems){
      const field=fields.get(path)!
      if(field.value!==row.value)changes.push([field,row.value])
    }
    if(changes.length)batch(changes)
    else persist({})
  }
  useEffect(()=>{
    if(hasDraft && online && current && !pending && saved &&
      draftItems.every(([path,row])=>fields.get(path)?.value===row.value))persist({})
  },[doc,online,current,pending,saved,hasDraft])

  useEffect(() => {
    if (!refresh) return
    const controller = new AbortController()
    readSettings(data.id, data.revision, controller.signal).then(next => {
      if (controller.signal.aborted) return
      if (merging && (!doc || !canRebase(doc, next, edits, commit))) {
        setCollision(true)
        return
      }
      setDoc(next)
      setError('')
      if (commit) {
        submitted.current = null
        setEdits(latest => Object.fromEntries(Object.entries(latest).filter(
          ([key, value]) => commit.sent[key] !== value,
        )))
        setCommit(undefined)
        setSaved(next.revision === commit.revision)
      } else setSaved(false)
    }).catch(err => {
      if (!controller.signal.aborted) setError(err.message)
    })
    return () => controller.abort()
  }, [refresh, data.id, data.revision, attempt, commit, merging, edits, doc])

  useEffect(() => {
    if (!dirty || !current || saving || commit || error || !writable || !doc || composing) return
    const timer = window.setTimeout(async () => {
      // Blur and a blocked link click can flush the same render before
      // React commits the saving flag. Claim the batch synchronously.
      if (submitted.current) return
      submitted.current = edits
      setSaving(true)
      try {
        const changes = Object.entries(edits).map(([path, value]) => ({ path, value }))
        const result = await execute(session, data.id, doc.revision, 'save', changes)
        setCommit({ revision: result.revision ?? '', sent: edits })
      } catch (failure) {
        submitted.current = null
        setError(failure instanceof TypeError || failure instanceof DOMException
          ? '未收到保存结果，请检查连接。' : (failure as Error).message)
      } finally {
        setSaving(false)
      }
    }, leaving ? 0 : Math.max(0, due - Date.now()))
    return () => clearTimeout(timer)
  }, [dirty, current, saving, commit, error, writable, doc, composing, edits, session, data.id, leaving, due])

  useEffect(() => {
    if (blocker.state === 'blocked' && !pending) blocker.proceed()
  }, [blocker, pending])
  useEffect(() => {
    if (!pending) return
    const before = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = true
    }
    window.addEventListener('beforeunload', before)
    return () => window.removeEventListener('beforeunload', before)
  }, [pending])

  function batch(changes: [Field, Value][], immediate = true) {
    if (!writable || !changes.length || changes.some(([field]) => !field.editable)) return
    if(offline){
      const next={...draftRef.current}
      for(const [field,value] of changes){
        if(field.value===value)delete next[field.path]
        else next[field.path]={before:field.value,value}
      }
      persist(next)
      return
    }
    setEdits(previous => {
      const next = { ...previous }
      for (const [field, value] of changes) {
        // A reversal during a request is an edit against the pending write.
        if (!submitted.current && field.value === value) delete next[field.path]
        else next[field.path] = value
      }
      return next
    })
    setDue(immediate ? 0 : Date.now() + 500)
    if (!commit) setError('')
  }
  function change(field: Field, value: Value) {
    batch([[field, value]], typeof value === 'boolean' || !!field.options.length)
  }
  function retry() {
    setError('')
    setDue(0)
    setAttempt(n => n + 1)
  }
  function discard() {
    submitted.current = null
    setCollision(false)
    setDoc(undefined)
    setEdits({})
    setCommit(undefined)
    setSaved(false)
    retry()
  }
  const problem = conflict ? '配置已被更新。草稿保留在本页，请核对后重载。'
    : error || (pending && !online && !saving ? '暂时无法写入，修改仍保留在本页。' : '')
  const displayed=offline?Object.fromEntries(draftItems.map(([path,row])=>[path,row.value])):edits
  return { doc, edits:displayed, change, batch, writable, pending, saving, saved, problem, conflict, retry,
    offline,hasDraft,canSync,sync,draftConflict,clearDraft:()=>persist({}),
    discard, blocker, flush: () => setDue(0), setComposing }
}

export function SaveStatus({ settings }: { settings: ReturnType<typeof useTaskSettings> }) {
  const { doc, pending, saving, saved, problem, conflict, retry, discard, blocker } = settings
  if (problem) return <>
    <div role="alert" className="warning plan-alert">
      {problem}
      {!conflict && <button className="text-button" onClick={retry}>重试</button>}
      {pending && !saving && <button className="text-button" onClick={discard}>放弃草稿并重载</button>}
    </div>
    {blocker.state === 'blocked' && !saving &&
      <Dialog title="修改尚未保存" close={() => blocker.reset()} footer={<>
        <button className="button" onClick={() => blocker.reset()}>继续编辑</button>
        <button className="button danger" onClick={() => { discard(); blocker.proceed() }}>放弃并离开</button>
      </>}>{problem}</Dialog>}
  </>
  if (!doc?.writable) return null
  if(settings.offline)return <span className="auto-save" role="status">{settings.hasDraft?'已保存到本机':'离线编辑'}</span>
  return <span role="status" className={'auto-save' + (pending ? ' pending' : '')}>
    {pending ? <LoaderCircle size={14} /> : <Check size={14} />}
    {pending ? '保存中…' : saved ? '已自动保存' : '自动保存'}
  </span>
}
