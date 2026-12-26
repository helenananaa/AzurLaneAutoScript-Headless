import { Cable, Plus, RefreshCw } from 'lucide-react'
import type { SetupStore } from '../api/setup'

export function DeviceHeader({store,open,refreshing}:{
  store?:SetupStore;open?:(mode:'new'|'attach')=>void;refreshing?:boolean
}){
  const disabled=!store||store.busy
  return <div className="instance-header" aria-busy={refreshing}>
    <div><h1>实例管理</h1><p className="muted">切换主机只改变设备列表。模板的运行主机、模拟器和区服在 ALAS 设置中选择。</p></div>
    <div className="device-actions">
      <button className="icon-button" disabled={disabled} title="刷新设备" aria-label="刷新设备"
        onClick={()=>void store?.run({action:'inventory',distro:store.data.platforms?.distro})}>
        <RefreshCw size={16} className={refreshing?'spin':undefined}/>
      </button>
      <button className="button secondary" onClick={()=>open?.('attach')} disabled={disabled}><Cable size={16}/>连接已有模拟器</button>
      <button className="button primary" onClick={()=>open?.('new')} disabled={disabled}><Plus size={16}/>新建模拟器</button>
    </div>
  </div>
}
