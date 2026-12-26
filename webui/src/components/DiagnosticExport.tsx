import { useState } from 'react'
import { Download, LoaderCircle } from 'lucide-react'
import { request } from '../api/client'

export async function diagnostics<T>(host:string, command:object, signal?:AbortSignal){
  const {session}=await request<{session:string}>('bootstrap',signal,undefined,undefined,host)
  return request<T>('diagnostics',signal,session,command,host)
}

export function DiagnosticExport({host,profile,day,compact=false}:{
  host:string;profile?:string;day?:string;compact?:boolean
}){
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  async function download(){
    setBusy(true)
    setError('')
    try{
      const result=await diagnostics<{zip:string}>(host,{action:'export',profile,day:day||undefined})
      const bytes=Uint8Array.from(atob(result.zip),c=>c.charCodeAt(0))
      const url=URL.createObjectURL(new Blob([bytes],{type:'application/zip'}))
      const link=document.createElement('a')
      link.href=url
      link.download='ALAS-diagnostics-'+new Date().toISOString().slice(0,19).replaceAll(':','-')+'.zip'
      link.click()
      window.setTimeout(()=>URL.revokeObjectURL(url),30000)
    }catch(e){setError((e as Error).message)}
    finally{setBusy(false)}
  }
  return <>
    <button type="button" className={compact?'text-button':'button primary'} disabled={busy} onClick={download}
      title="下载脱敏日志、异常堆栈摘要和运行环境，不上传任何文件">
      {busy?<LoaderCircle size={15} className="spin"/>:<Download size={15}/>}导出诊断包
    </button>
    {error&&<span role="alert">{error}</span>}
  </>
}
