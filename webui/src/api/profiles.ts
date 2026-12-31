import { createContext, useEffect, useState } from 'react'
import { hostUrl, remoteId, request } from './client'
import type {Operation, Setup} from './setup'
import type {Bootstrap,Packet,Settings} from './types'

export type ProfileView = {bootstrap:Bootstrap;setup:Setup;packet:Packet;settings:Settings|null}
export type Activation = ProfileView & {groups:Group[];offline?:boolean}
export const ActivateProfile=createContext<((host:string,path:string,view:Activation)=>void)|undefined>(undefined)

type Host = {id:string;name:string;ready:boolean}
export type Profile = {id:string;name:string;host:string;label:string;online:boolean;run?:Pick<Packet['instances'][number],'status'|'currentTask'>}
export type Group = Host & {profiles:Setup['profiles'];session?:string;revision?:string;profileStates?:Setup['profileStates']}
type Book = {windows:boolean;hosts:Group[]}
type Job = {id:string;busy:boolean;success:boolean;message:string;profile?:string}

export const profileKey=(p:Pick<Profile,'host'|'id'>)=>p.host+'/'+p.id
export const atHost=<T>(host:string,path:string,session?:string,command?:object)=>
  request<T>(path,undefined,session,command,host)

// Runtime ownership stays with the peer even when editing an offline draft.
export function useProfileDirectory(data:Setup|undefined,hostId:string,session:string,initial?:Group[]) {
  const [groups,setGroups]=useState<Group[]>(initial??[])
  const localName=data?.assets.linux&&!remoteId?'本机 · Linux':'本机 · Windows'
  const revision=data?.revision
  const enabled=!!data && hostId===remoteId
  const [hostRevision,setHostRevision]=useState(0)
  useEffect(()=>{
    if(!enabled)return
    const invalidate=()=>setHostRevision(n=>n+1)
    window.addEventListener('alas-hosts-changed',invalidate)
    return ()=>window.removeEventListener('alas-hosts-changed',invalidate)
  },[enabled])
  useEffect(()=>{
    if(!enabled)return
    let stopped=false,reading=false
    async function refresh(){
      if(stopped||reading||document.hidden)return
      reading=true
      try{
        const book=await atHost<Book>('', 'hosts')
        if(stopped)return
        const hosts=[{id:'',name:book.windows?'本机 · Windows':'本机 · Linux',ready:true,profiles:[]},...book.hosts]
        setGroups(old=>hosts.map(h=>{
          const prior=old.find(g=>g.id===h.id)
          return {...(h.ready?prior:undefined),...h,profiles:(h.id?h.profiles:undefined)??prior?.profiles??[]}
        }))
        await Promise.all(hosts.filter(h=>h.ready&&h.id!==remoteId).map(async h=>{
          try{
            const info=await atHost<Bootstrap>(h.id,'bootstrap')
            const rows=info.profiles??(await atHost<Setup>(h.id,'setup')).profiles
            if(stopped||!Array.isArray(rows))return
            setGroups(old=>old.map(g=>g.id===h.id?{...g,profiles:rows,session:info.profileView?info.session:undefined,
              revision:info.revision,profileStates:info.profileStates}:g))
          }catch{
            if(!stopped)setGroups(old=>old.map(g=>g.id===h.id?{...g,ready:false}:g))
          }
        }))
      }catch{/* Standalone agents may have no desktop host book. */}
      finally{reading=false}
    }
    void refresh()
    const timer=window.setInterval(refresh,5000)
    window.addEventListener('focus',refresh)
    return ()=>{stopped=true;clearInterval(timer);window.removeEventListener('focus',refresh)}
  },[enabled,revision,hostRevision])
  const current={id:hostId,name:data?.remoteName||localName,ready:!!session,profiles:data?.profiles||[],
    session:data?.profileView?session:undefined,revision:data?.revision,profileStates:data?.profileStates}
  const hosts=groups.some(g=>g.id===hostId)?groups.map(g=>g.id===hostId?current:g):[...groups,current]
  const profiles:Profile[]=hosts.flatMap(g=>(g.id===hostId?current.profiles:g.profiles)
    .map(p=>({id:p.id,name:p.name,host:g.id,label:g.name,online:g.ready,run:g.ready?g.profileStates?.[p.id]:undefined})))
  return {profiles,hosts}
}

export async function offlineProfile(host:string,id:string,groups:Group[]=[]):Promise<Activation>{
  if(!/^[a-f0-9]{16}$/.test(host))throw Error('运行主机无效')
  if(!id){
    const book=await atHost<Book>('','hosts')
    const rows=book.hosts.find(h=>h.id===host)?.profiles
    if(rows?.length===1)id=rows[0]!.id
  }
  if(!/^[a-f0-9]{16}$/.test(id))throw Error('请从配置列表选择模板')
  const copy=await atHost<Pick<ProfileView,'packet'|'settings'> & {
    host:string;profile:string;label:string;profiles:Setup['profiles']
  }>('', 'offline/'+host+'/'+id)
  if(copy.host!==host||copy.profile!==id||!copy.profiles.some(p=>p.id===id&&p.name===copy.packet.view.name))
    throw Error('离线模板与主机不匹配，请刷新。')
  // No API session, machine inventory or connection from another profile.
  const setup:Setup={
    remoteName:copy.label,active:id,profiles:copy.profiles,revision:'',running:false,connection:null,
    assets:{linux:true,files:{},servers:[],enServers:[],alas:false,python:false,powershell:false,
      image:false,observer:false,game:false,adb:false,mirror:false,sdk:false,kvm:false,mumu:false,
      mumuGuest:false,enImage:false,enGame:false,obb:false},
    machines:[],devices:[],candidates:[],platforms:null,job:null,report:null,problem:'',
    imported:{id:'',name:''},storage:{id:'',name:''}
  }
  return {groups,offline:true,setup,packet:copy.packet,settings:copy.settings,
    bootstrap:{version:1,session:'',mode:'control',standalone:true,active:id,labels:[copy.packet.view.name]}}
}

export async function loadProfile(profile:Profile,groups:Group[],path:string){
  if(profile.host&&!profile.online)return offlineProfile(profile.host,profile.id,groups)
  try{
    return await liveProfile(profile,groups,path)
  }catch(error){
    if(!profile.host || !(error instanceof TypeError || error instanceof DOMException ||
      (error instanceof Error && /主机未连接|远程连接中断/.test(error.message))))throw error
    return offlineProfile(profile.host,profile.id,groups)
  }
}

async function liveProfile(profile:Profile,groups:Group[],path:string){
  const host=groups.find(g=>g.id===profile.host)
  const cached=host?.session&&host.revision
  const info=cached?host:await atHost<Bootstrap>(profile.host,'bootstrap')
  if(!info.session||!info.revision)return
  const show=(revision:string)=>atHost<ProfileView>(profile.host,'profile-view',info.session,{
    action:'switch',id:profile.id,name:profile.name,revision,
    settings:!path.endsWith('/device')&&!path.endsWith('/settings')
  })
  let result:ProfileView
  try{result=await show(info.revision)}
  catch(error){
    // Inventory can finish after leaving the device page. Retry only a
    // rejected selection, never an action or a request of unknown outcome.
    if(!(error instanceof Error)||!['此页面的实例信息已变化，请刷新后重试。','已有操作正在进行。'].includes(error.message))throw error
    let pending=await atHost<Setup>(profile.host,'setup')
    const until=Date.now()+25000
    while(pending.job?.busy){
      if(!['inventory','scan'].includes(pending.job.action)||Date.now()>=until)throw error
      await new Promise(resolve=>setTimeout(resolve,450))
      pending=await atHost<Setup>(profile.host,'setup')
    }
    const fresh=await atHost<Bootstrap>(profile.host,'bootstrap')
    if(fresh.session!==info.session||!fresh.revision||fresh.revision!==pending.revision||
       !fresh.profiles?.some(p=>p.id===profile.id&&p.name===profile.name))throw error
    result=await show(fresh.revision)
  }
  if(result.setup.active!==profile.id||result.bootstrap.active!==profile.id||
     result.bootstrap.session!==info.session||result.packet.view.id!==0||
     (result.settings&&result.settings.revision!==result.packet.view.revision))
    throw Error('配置已变化，请刷新后重试。')
  return {...result,groups}
}

export async function selectProfile(profile:Profile,path:string,remove=false){
  const target=profile.host
  const boot=await atHost<{session:string}>(target,'bootstrap')
  const setup=await atHost<Setup>(target,'setup')
  if(!setup.profiles.some(row=>row.id===profile.id&&row.name===profile.name))
    throw Error('配置已变化，请刷新后重新选择。')
  if(remove||setup.active!==profile.id){
    const receipt=await atHost<{id:string}>(target,'setup',boot.session,{
      action:remove?'deleteProfile':'switch',id:profile.id,revision:setup.revision
    })
    for(;;){
      const state=await atHost<Setup>(target,'setup')
      if(state.job?.id!==receipt.id)throw Error('主机状态已变化，请刷新。')
      if(!state.job.busy){
        if(!state.job.success)throw Error(state.job.message)
        if(remove)return
        if(state.active!==profile.id)throw Error('配置已切换，请刷新。')
        break
      }
      await new Promise(resolve=>setTimeout(resolve,350))
    }
  }
  location.assign(hostUrl(target,path))
}

export async function routeProfile(target:string,source:string,profile:string,from:Setup,to:Setup,
    options:{binding?:Extract<Operation,{action:'bind'}>;copyName?:string}){
  const boot=await atHost<{session:string}>('','bootstrap')
  const assignment={source,profile,revision:from.revision,version:from.profileVersion,
    destinationRevision:to.revision,copyName:options.copyName,
    binding:options.binding?{...options.binding,revision:to.revision}:undefined}
  const receipt=await atHost<Job>('','hosts',boot.session,{action:'routeProfile',id:target||undefined,assignment})
  for(;;){
    const {job}=await atHost<{job:Job}>('','hosts')
    if(!job||job.id!==receipt.id)throw Error('主机操作已变化，请刷新检查同步结果。')
    if(!job.busy){
      if(!job.success)throw Error(job.message)
      location.assign(hostUrl(target,'/i/0/task/Alas'))
      if(target===remoteId)location.reload()
      return
    }
    await new Promise(resolve=>setTimeout(resolve,450))
  }
}
