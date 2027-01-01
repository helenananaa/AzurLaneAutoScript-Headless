import { Check, ChevronRight, CircleAlert, FolderOpen, LoaderCircle, RefreshCw } from 'lucide-react'
import { remoteId, localDevices } from '../api/client'
import type { SetupStore, Source } from '../api/setup'
import { BrandIcon } from './Brand'
import { HostSelector } from './HostSelector'
import { DiagnosticExport } from './DiagnosticExport'

const fileLabels: Record<Source, string> = {
  mumuGuest: 'MuMu 美服 ARM64 组件', image: 'Redroid 镜像目录', observer: '无渲染组件 APK',
  sdk: 'Windows Android SDK', kvm: 'Linux Android SDK', mumu: 'MuMu 多开器',
  enImage: 'Redroid 美服转译镜像', enGame: '美服安装包', obb: '美服 OBB 数据包',
  game: '国服安装包', adb: 'Android 调试工具', mirror: '登录窗口工具',
}
const missing: Record<Source, string> = {
  mumuGuest: 'Android 15 · libEGL.so', image: 'x86_64 OCI 归档和构建说明', observer: 'AngleLibraries · x86_64',
  sdk:'含 Emulator 和 API 32 镜像', kvm:'可复用 Windows 镜像并下载 Linux 工具', mumu:'MuMuManager.exe',
  enImage:'带 ARM64 转译和游戏状态组件', enGame:'APK / XAPK / APKS', obb:'main.*.com.YoStarEN.AzurLane.obb',
  game: '国服官方完整安装包', adb: 'adb.exe', mirror: 'scrcpy.exe',
}

export function SourceRow({ kind, store, optional }: { kind: Source; store: SetupStore; optional?: boolean }) {
  const { data: { assets }, busy, run } = store
  const bundled = assets.desktopVersion && (kind === 'observer' || kind === 'mumuGuest')
  return <div className="setup-source">
    <div className={'source-icon' + (assets[kind] ? ' found' : '')}>
      {assets[kind] ? <Check size={15} /> : <FolderOpen size={15} />}
    </div>
    <div><strong>{fileLabels[kind]}{optional && <small>可选</small>}</strong>
      <span className="muted">{bundled ? '桌面版内置 · 随版本更新' : assets[kind] ? assets.files[kind] : missing[kind]}</span></div>
    {!bundled && !(store.hostId && ['adb','sdk','kvm','mumu','mumuGuest','mirror'].includes(kind))&&<button type="button" className="text-button" disabled={busy} onClick={() => void run({ action: 'pick', kind })}>
      {store.hostId?'上传':assets[kind] ? '更换' : '选择'}<ChevronRight size={14}/>
    </button>}
  </div>
}

export function Feedback({ store, hideSuccess }: { store: SetupStore; hideSuccess?: boolean }) {
  const { message, busy, error } = store
  if (error) return <div role="alert" className="setup-note bad"><CircleAlert size={16}/><div>{error}
    <DiagnosticExport compact host={store.hostId} profile="system"/></div></div>
  if (!message || (!busy && hideSuccess)) return null
  const transfer = busy && /(\d+(?:\.\d+)?)\s*\/\s*(\d+(?:\.\d+)?)\s*(?:MB|GB)\b/.exec(message)
  const percent = transfer && Number(transfer[2])>0 ? Math.min(100,Math.floor(100*Number(transfer[1])/Number(transfer[2]))) : undefined
  return <div role="status" className="setup-note">
    {busy ? <LoaderCircle size={16} className="spin"/> : <Check size={16}/>}
    <div className="setup-progress">
      <span>{message}{percent!=null&&<b>{percent}%</b>}</span>
      {percent!=null&&<progress aria-label="当前传输进度" value={percent} max={100}/>}
    </div>
  </div>
}

export function RuntimeRow({ store }: { store: SetupStore }) {
  const { data: { assets }, busy, run } = store
  const ready = assets.alas && assets.python
  return <div className="setup-source">
    <div className={'source-icon' + (ready ? ' found' : '')}>{ready ? <Check size={15}/> : <RefreshCw size={15}/>}</div>
    <div><strong>ALAS 运行环境</strong><span className="muted">{assets.desktopVersion ? `内置 ${assets.desktopVersion} · ALAS 和 Python 随桌面版更新` : ready ? '已找到 ALAS 和 Python' : '自动配置 ALAS、Python 和依赖'}</span></div>
    <button type="button" className="text-button" disabled={busy} onClick={() => void run({ action: 'prepare' })}>
      {assets.desktopVersion ? '修复环境' : ready ? '检查' : '准备环境'}<ChevronRight size={14}/>
    </button>
  </div>
}

export function SetupPending({ error }: { error: string }) {
  return <div className="loading">
    <BrandIcon size={44} />
    <strong>ALAS Headless</strong>
    {error ? <><span role="alert">{error}</span>
      {remoteId?<><HostSelector busy={false} recover={()=>location.reload()}/>
        <a href={localDevices}>返回本机 · 管理主机</a></>:
        <button className="button" onClick={() => location.reload()}>重新连接</button>}</>
      : <span role="status">{remoteId?'读取远程实例…':'读取本机实例…'}</span>}
  </div>
}
