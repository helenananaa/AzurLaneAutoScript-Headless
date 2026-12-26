import { test, expect, type Page } from '@playwright/test'
import { join } from 'node:path'

async function preview(page: Page, name: string) {
  if (process.env.ALAS_PREVIEW) {
    await page.evaluate(() => document.fonts.ready)
    await page.screenshot({ path: join(process.env.ALAS_PREVIEW, 'ALAS-WebUI-' + name + '.png') })
  }
}
async function fits(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true)
}


test('AP desktop, independent hardware, native profile creation, import and copy', async ({ page }) => {
  test.setTimeout(82000)
  page.setDefaultTimeout(5600)
  const errors: string[] = []
  page.on('pageerror', err => errors.push(err.message))
  const button = (name: string) => page.getByRole('button',{name,exact:true})
  const click = (name:string) => button(name).click({timeout:6200})
  const dialog = page.getByRole('dialog')
  const modal = (name:string) => dialog.getByRole('button',{name,exact:true}).click({timeout:6000})
  const choose = async (name:string, option:string|RegExp) => {
    await page.getByRole('combobox',{name,exact:true}).click()
    await page.getByRole('option',{name:option}).click({timeout:3500})
  }
  const global = (name:string) => page.getByRole('navigation',{name:'全局工具'}).getByRole('link',{name}).click()
  const tab = () => page.locator('.profile-tab.current')
  const platform = page.getByRole('combobox',{name:'模拟器类型'})
  await page.goto('/')
  await expect(dialog).toHaveAccessibleName('新建配置')
  await expect(page).toHaveURL(/#\/setup$/)
  await expect(dialog.getByRole('radio')).toHaveCount(3)
  await expect(dialog.getByRole('radio',{name:'复制现有配置'})).toBeDisabled()
  await expect(dialog).not.toContainText('模拟器地址')
  await expect(page.locator('.brand-title img')).toHaveJSProperty('complete', true)
  await expect(page.locator('.brand-title img')).not.toHaveJSProperty('naturalWidth', 0)
  await expect(dialog.locator('h2 img')).not.toHaveJSProperty('naturalWidth', 0)
  await preview(page,'setup')
  await page.setViewportSize({ width:390, height:844 })
  await fits(page)
  await preview(page,'setup-mobile')
  await page.setViewportSize({ width:1440, height:900 })
  await modal('取消')
  await expect(page.locator('.no-config img')).toBeVisible()
  await preview(page,'setup-home')
  await click('实例管理')
  await expect(page.getByText('MuMu 0 · 国服')).toBeVisible()
  await preview(page,'empty-machines')
  await page.locator('.discover-line',{hasText:'MuMu 0'}).getByRole('button').click()
  await expect(dialog.getByLabel('模拟器名称')).toHaveValue('国服')
  await expect(dialog.getByRole('combobox',{name:'游戏客户端'})).toHaveCount(0)
  await preview(page,'attach')
  await modal('连接')
  await expect(dialog).toHaveCount(0)
  await expect(page.locator('.machine')).toContainText('127.0.0.1:58534')
  const original=page.locator('.machine').first()
  await original.getByRole('button',{name:'安装或更新游戏'}).click()
  await choose('游戏客户端',/美服 EN/)
  await expect(dialog).toContainText('APKPure')
  await preview(page,'client-install')
  await modal('安装或更新游戏')
  await expect(dialog).toHaveCount(0)
  await expect(original.getByRole('tab',{name:/美服 EN/})).toContainText('已安装')
  await original.getByRole('button',{name:'复制到 Android 15'}).click()
  await expect(dialog).toContainText('保留原实例')
  await expect(dialog).toContainText('登录凭据')
  await modal('取消')
  await original.getByRole('tab',{name:/国服官服/}).click()
  await expect(original.getByRole('tab',{name:/国服官服/})).toHaveAttribute('aria-selected','true')
  await click('新建模拟器')
  await platform.click()
  await expect(page.getByRole('option',{name:/KVM/})).toHaveCount(0)
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveAccessibleName('新建模拟器')
  await expect(page.getByRole('option')).toHaveCount(0)
  await platform.click()
  await page.getByRole('option',{name:'WSL Redroid'}).click()
  await dialog.getByLabel('模拟器名称').fill('日常模拟器')
  await page.getByRole('switch',{name:'安装碧蓝航线'}).click()
  await page.getByRole('switch',{name:'安装后启用无渲染'}).click()
  await preview(page,'machine')
  await modal('创建并启动')
  await expect(dialog).toHaveCount(0)
  await expect(page.locator('.machine')).toHaveCount(2)
  await expect(page.locator('.machine').last()).toContainText('已设置 ANGLE NULL')
  await click('管理 国服')
  await click('从此设备新建无头实例')
  await expect(dialog.getByLabel('模拟器名称')).toHaveValue('国服 · 无头')
  await dialog.getByRole('switch',{name:'同时复用公共资源'}).click()
  await expect(dialog.getByRole('switch',{name:'安装后启用无渲染'})).toBeChecked()
  await preview(page,'migrate')
  await modal('创建并启动')
  await expect(dialog).toHaveCount(0)
  await expect(page.locator('.machine').last()).toContainText('国服 · 无头')
  await expect(page.locator('.machine').last()).toContainText('已设置 ANGLE NULL')
  await click('新建配置')
  await dialog.getByLabel('配置名称').fill('日常')
  await modal('创建')
  await expect(page).toHaveURL(/#\/i\/0\/task\/Alas$/)
  await expect(tab()).toContainText('日常')
  await expect(page.getByRole('combobox',{name:'模拟器地址'})).toContainText('暂不连接')
  await choose('模拟器地址',/日常模拟器/)
  await choose('游戏服务器','[国服] 莱茵演习')
  await page.getByRole('switch',{name:'退出时关闭模拟器'}).click()
  await click('保存连接')
  await expect(button('测试连接')).toBeEnabled()
  await page.reload()
  await expect(page.getByRole('combobox',{name:'游戏服务器'})).toContainText('莱茵演习')
  await expect(page.getByRole('switch',{name:'退出时关闭模拟器'})).toBeChecked()
  await preview(page,'connection')
  await choose('游戏客户端','美服 EN')
  await expect(page.getByRole('combobox',{name:'游戏服务器'})).toContainText('沿用游戏当前区服')
  await choose('游戏服务器',/Washington/)
  await click('保存连接')
  await expect(button('测试连接')).toBeEnabled()
  await page.reload()
  await expect(page.getByRole('combobox',{name:'模拟器地址'})).toContainText('日常模拟器')
  await expect(page.getByRole('combobox',{name:'游戏客户端'})).toContainText('美服 EN')
  await expect(page.getByRole('combobox',{name:'游戏服务器'})).toContainText('Washington')
  await choose('游戏客户端','国服官服')
  await choose('游戏服务器','[国服] 莱茵演习')
  await click('保存连接')
  await expect(button('测试连接')).toBeEnabled()
  await click('测试连接')
  await expect(page.getByText('设备连接测试完成')).toBeVisible()
  await page.getByRole('link',{name:'运行总览',exact:true}).click()
  await page.getByRole('tab',{name:'游戏状态'}).click()
  await expect(page.locator('.game-facts')).toContainText('上次检测')
  await expect(page.locator('.resource-grid')).toContainText('7,380')
  await expect(page.locator('.game-facts')).not.toContainText('持续更新')
  await global('实例管理')
  await expect(page.locator('.machine')).toHaveCount(3)
  await click('管理 日常模拟器')
  await preview(page,'device')
  await page.setViewportSize({width:390,height:844})
  await fits(page)
  await preview(page,'device-mobile')
  await page.setViewportSize({width:1440,height:900})
  await click('临时登录')
  await expect(dialog).toContainText('官方窗口')
  await modal('临时登录')
  await expect(dialog).toHaveCount(0)
  await click('结束登录')
  await expect(page.locator('.machine').last()).toContainText('已设置 ANGLE NULL')
  await global('软件设置')
  await expect(page.getByText('游戏安装包',{exact:true})).toBeVisible()
  await preview(page,'settings')
  await click('重命名')
  await dialog.getByLabel('配置名称').fill('主配置')
  await modal('保存')
  await expect(tab()).toContainText('主配置')
  await page.goto('/#/i/0/task/Alas')
  await click('设置 OnePush')
  await dialog.locator('textarea').fill('provider: test\nsecret: fake-browser-token')
  await modal('保存通知')
  await expect(page.getByText('OnePush · 已配置')).toBeVisible()
  await expect(page.locator('body')).not.toContainText('fake-browser-token')
  await click('新建配置')
  await dialog.getByText('导入外部配置').click()
  await modal('选择 ALAS 配置文件 (.json)')
  await expect(dialog.getByText('ALAS-test.json')).toBeVisible()
  await expect(dialog.getByLabel('配置名称')).toHaveValue('ALAS-test')
  await preview(page,'import')
  await modal('创建')
  await expect(tab()).toContainText('ALAS-test')
  await expect(page.getByText('OnePush · 未配置')).toBeVisible()
  await choose('模拟器地址','手动输入地址')
  await page.locator('#manual-adb').fill('127.0.0.1:5598')
  await choose('游戏客户端','国服官服')
  await expect(page.locator('#manual-adb')).toHaveValue('127.0.0.1:5598')
  await click('保存连接')
  await expect(button('测试连接')).toBeEnabled()
  await click('新建配置')
  await dialog.getByText('复制现有配置').click()
  await dialog.getByLabel('配置名称').fill('活动')
  await expect(dialog.getByRole('combobox')).toContainText('ALAS-test')
  await preview(page,'copy')
  await modal('创建')
  await expect(tab()).toContainText('活动')
  await expect(page.getByRole('combobox',{name:'模拟器地址'})).toContainText('暂不连接')
  const widths = () => page.locator('.profile-tab').evaluateAll(tabs => tabs.map(t => t.clientWidth))
  const wide = await widths()
  expect(wide).toHaveLength(3)
  expect(new Set(wide).size).toBe(1)
  expect(wide[0]).toBeGreaterThan(190)
  const colors = await tab().evaluate(t=>[getComputedStyle(t).backgroundColor,
    getComputedStyle(t.closest('.modern-page-nav')!).backgroundColor])
  expect(colors[0]).not.toBe(colors[1])
  await page.setViewportSize({width:520,height:844})
  await expect.poll(async()=>Math.max(...await widths())).toBeLessThan(wide[0]!)
  await fits(page)
  await page.setViewportSize({width:1440,height:900})
  await expect(tab().getByRole('button',{name:'活动',exact:true})).toHaveAttribute('aria-current','page')
  await page.evaluate(()=>{
    const observer = new MutationObserver(()=>{
      if (!document.querySelector('.profile-tab.current')) document.body.dataset.tabsLost='true'
    })
    observer.observe(document.body,{subtree:true,childList:true})
    window.addEventListener('switch-checked',()=>observer.disconnect(),{once:true})
  })
  await click('主配置')
  await expect(tab()).toContainText('主配置')
  await expect(page.getByRole('combobox',{name:'游戏服务器'})).toContainText('莱茵演习')
  await expect(page.getByText('OnePush · 已配置')).toBeVisible()
  expect(await page.evaluate(()=>{
    window.dispatchEvent(new Event('switch-checked'))
    return document.body.dataset.tabsLost
  })).toBeUndefined()
  await expect(page.locator('body')).not.toContainText('fake-browser-token')
  await global('实例管理')
  await click('切换明暗主题')
  await preview(page,'device-dark')
  await click('连接已有模拟器')
  await choose('模拟器类型','已有 Redroid')
  await expect(dialog.getByRole('combobox').nth(1)).toContainText('demo')
  await modal('连接')
  await expect(page.locator('.machine')).toHaveCount(5)
  await click('新建配置')
  await expect(dialog.locator('h2 img')).toHaveCount(0)
  await preview(page,'setup-dark')
  await modal('取消')
  await click('删除配置 活动')
  await expect(dialog).toContainText('「活动」')
  await expect(dialog).toContainText('配置文件、运行记录和专属日志将永久删除')
  await expect(dialog).not.toContainText('归档')
  await modal('取消')
  await expect(button('活动')).toBeVisible()
  await click('删除配置 活动')
  await modal('确认删除')
  await expect(button('活动')).toHaveCount(0)
  await expect(tab()).toContainText('主配置')
  await click('删除配置 主配置')
  await modal('确认删除')
  await expect(tab()).toContainText('ALAS-test')
  await expect(page.locator('.machine')).toHaveCount(5)
  await click('删除配置 ALAS-test')
  await modal('确认删除')
  await expect(dialog).toHaveAccessibleName('新建配置')
  await expect(dialog.getByRole('radio',{name:'复制现有配置'})).toBeDisabled()
  await dialog.getByLabel('配置名称').fill('主配置')
  await modal('创建')
  await expect(tab()).toContainText('主配置')
  expect(errors).toEqual([])
})

test('host selection keeps credentials out of the probe and checks capabilities before deployment', async ({ page }) => {
  const fp='SHA256:'+'a'.repeat(43)
  const id='a'.repeat(16)
  let book:Record<string,unknown>={hosts:[],windows:false,distros:[],media:{observer:true,image:true,enImage:true}}
  let reads=0
  await page.route('**/api/hosts',async route=>{
    if(route.request().method()==='GET')return route.fulfill({json:book})
    const data=route.request().postDataJSON()
    const job={id:'id'+(++reads),action:data.action,success:true,busy:false,message:''}
    if(data.action==='fingerprint'){
      expect(data.password).toBeUndefined()
      book={...book,job:{...job,fingerprint:fp}}
    }else{
      expect(data.action).toBe('connect')
      expect(data.target.fingerprint).toBe(fp)
      expect(data.password).toBe('local-test-password')
      const info={arch:'x86_64',cpus:4,memory:8192,free:102400,binder:false,kvm:false,engine:false}
      book={...book,hosts:[{id,...data.target,info,connected:true,ready:false}],job:{...job,target:id}}
    }
    await route.fulfill({json:job})
  })
  await page.goto('/#/setup?page=devices')
  const d=page.getByRole('dialog')
  await page.getByRole('button',{name:'添加主机'}).click()
  await d.getByRole('combobox',{name:'调度位置'}).click()
  await page.getByRole('option',{name:/主机独立调度/}).click()
  await d.getByLabel('主机名称',{exact:true}).fill('Linux')
  await d.getByLabel('服务器地址').fill('node.test')
  await d.getByLabel('SSH 用户名').fill('example')
  await d.getByRole('button',{name:'读取主机指纹'}).click()
  await expect(d).toContainText(fp)
  await d.getByRole('combobox',{name:'认证方式'}).click()
  await page.getByRole('option',{name:'密码'}).click()
  await d.getByLabel('SSH 密码').fill('local-test-password')
  await d.getByRole('button',{name:'连接并检测'}).click()
  await expect(d).toContainText('未检测到 KVM 或 Binder')
  await expect(d.getByRole('button',{name:'一键部署并连接'})).toBeEnabled()
  await expect(d.getByRole('switch',{name:'准备 Linux KVM'})).toHaveCount(0)
  await expect(d.getByRole('switch',{name:'上传国服镜像'})).toHaveCount(0)
  expect(await page.evaluate(()=>JSON.stringify({...localStorage,...sessionStorage}))).not.toContain('local-test-password')
  expect(reads).toBe(2)
  await page.setViewportSize({width:390,height:844})
  await fits(page)
  await d.getByRole('button',{name:'关闭',exact:true}).click()
})

test('Linux empty host chooses its own ADB, KVM and Redroid at desktop and phone widths', async ({ page }) => {
  const id = 'b'.repeat(16)
  const remoteName = '本机 Linux · Ubuntu'
  const host = {id, name: remoteName, kind:'wsl', address:'Ubuntu', connected:true, ready:true, service:25557,
    info:{arch:'x86_64',cpus:4,memory:8192,free:102400,binder:true,kvm:true,engine:true,controlPort:28543,managed:true}}
  const json = {
    remoteName, active:'', revision:'r01', devices:[], candidates:[], machines:[], profiles:[], problem:'',
    imported:{id:'',name:''}, assets:{linux:true,adb:true,observer:true,image:true,enImage:true,files:{}},
    platforms:{native:true, locations:[], distros:[], available:['kvm','redroid'], reasons:{}, projects:[]}
  }
  let updateJob:object|undefined
  await page.route('**/api/hosts', async route=>{
    if(route.request().method()==='POST'){
      expect(route.request().postDataJSON()).toEqual({action:'update',id})
      updateJob={id:'upgrade',action:'update',target:id,busy:false,success:true,message:'已连接最新执行端'}
      return route.fulfill({json:updateJob})
    }
    return route.fulfill({json:{hosts:[host],windows:true,distros:['Ubuntu'],media:{},job:updateJob}})
  })
  await page.route('**/api/remote/'+id+'/**', route=>{
    expect(route.request().method()).toBe('GET')
    const boot = {standalone:true,session:'test',active:'',mode:'control',remoteName}
    return route.fulfill({json:route.request().url().endsWith('/bootstrap') ? boot : json})
  })
  await page.goto('/?host='+id+'#/setup?page=devices')
  await expect(page.getByRole('link',{name:/返回本机/})).toContainText(remoteName)
  const dialog=page.getByRole('dialog')
  await page.getByRole('button',{name:'管理主机'}).click()
  await expect(dialog).toContainText('ALAS 端口 28543')
  await Promise.all([
    page.waitForEvent('load'),
    dialog.getByRole('button',{name:'更新执行端'}).click()
  ])
  expect(updateJob).toBeTruthy()
  await expect(page.getByRole('link',{name:/返回本机/})).toContainText(remoteName)
  await page.getByRole('button',{name:'管理主机'}).click()
  await dialog.getByRole('button',{name:'完成'}).click()
  for (const [label,value] of [['连接 ADB','ADB'],['Linux KVM','Linux KVM'],['Linux Redroid','Linux Redroid']] as const) {
    await page.getByRole('button',{name:new RegExp('^'+label)}).click()
    await expect(dialog.getByRole('combobox',{name:'模拟器类型'})).toContainText(value)
    if(value==='ADB')await expect(dialog.getByLabel('运行主机上的 ADB 地址')).toBeVisible()
    else await expect(dialog.getByRole('combobox',{name:'数据磁盘位置'})).toBeVisible()
    await fits(page)
    await dialog.getByRole('button',{name:'取消'}).click()
    await page.setViewportSize({width:390,height:844})
    await fits(page)
  }
  await expect(page.getByRole('link',{name:/返回本机/})).toHaveAttribute('href','./#/i/0/device')
})

test('stored checks never imply a live device and Linux initialization resumes on the selected client', async ({ page }) => {
  const id = 'c'.repeat(16)
  const target = 'd'.repeat(16)
  const base = '/api/remote/'+id+'/'
  const h = {id,name:'Linux',kind:'ssh',address:'node.test',connected:true,ready:true}
  const report = {state:'ready',action:'check',message:'上次检查完成',steps:[]}
  const machine = {
    id:target,kind:'redroid',client:'en',serial:'127.0.0.1:5556',name:'测试设备',canBoot:true,managed:true,
    online:null as boolean|null,clients:{
      cn:{installed:false,null:false,supported:true},
      en:{installed:true,null:false,supported:true,report}
    }
  }
  let job:object|null=null
  let prepared=0
  await page.route('**/api/hosts',route=>route.fulfill({json:{hosts:[h],distros:[],media:{}}}))
  await page.route('**'+base+'**', async route=>{
    const request=route.request()
    if (request.url().endsWith('/bootstrap'))return route.fulfill({json:{standalone:true,session:'test',active:'',mode:'control'}})
    if (request.method()==='POST'){
      const body=request.postDataJSON()
      if(body.action==='inventory'){
        machine.online=true
      }else{
        expect(body).toMatchObject({action:'manage',operation:'prepare',client:'en',target})
        prepared++
        machine.clients.en.null=true
      }
      job={id:'id-'+body.action,busy:false,success:true,message:'已完成'}
      return route.fulfill({json:job})
    }
    return route.fulfill({json:{
      remoteName:'Linux',active:'',revision:'v1',profiles:[],machines:[machine],candidates:[],devices:[],job,
      assets:{linux:true,adb:true,observer:true,files:{observer:'AngleLibraries.apk'}},
      platforms:{native:true,distro:'Linux',distros:[],available:[],reasons:{},
        projects:[{name:'installed',port:5798,state:'exited',dockerDigest:'sha256:'+'a'.repeat(64)}]}
    }})
  })
  await page.goto('/?host='+id+'#/setup?page=devices')
  await page.getByRole('button',{name:'管理主机'}).click()
  await expect(page.getByRole('dialog').getByRole('button',{name:'更新执行端'})).toHaveCount(0)
  await page.getByRole('dialog').getByRole('button',{name:'完成'}).click()
  const row=page.locator('.machine')
  await expect(row.locator('.machine-state')).toHaveText('待检测')
  await expect(row.getByRole('button',{name:'启动',exact:true})).toBeVisible()
  await page.getByRole('button',{name:'刷新设备'}).click()
  await expect(row.locator('.machine-state')).toHaveText('在线')
  await row.getByRole('button',{name:'管理 测试设备'}).click()
  await row.getByRole('button',{name:'一键初始化'}).click()
  const dialog=page.getByRole('dialog')
  await expect(dialog.getByRole('combobox',{name:'游戏客户端'})).toContainText('美服')
  await expect(dialog).not.toContainText('从 APKPure 下载')
  await dialog.getByRole('button',{name:'一键初始化'}).click()
  await expect(dialog).toHaveCount(0)
  expect(prepared).toBe(1)
  await expect(row.getByRole('tab',{name:/美服/})).toContainText('无渲染')
  await page.getByRole('button',{name:'连接已有模拟器'}).click()
  await dialog.getByRole('combobox',{name:'模拟器类型'}).click()
  await page.getByRole('option',{name:'已有 Redroid'}).click()
  await expect(dialog).toContainText('直接使用 Docker 中已有的镜像')
  await expect(dialog.getByRole('combobox',{name:'Android 系统镜像'})).toHaveCount(0)
  await expect(dialog.getByRole('button',{name:'上传'})).toHaveCount(0)
  await expect(dialog.getByRole('button',{name:'连接',exact:true})).toBeEnabled()
  await dialog.getByRole('button',{name:'取消'}).click()
})


test('reopening a saved Linux tab reconnects its own host without replaying a task', async ({ page }) => {
  const id = '7'.repeat(16)
  const host = {id,kind:'wsl',name:'开发主机',address:'Ubuntu',connected:false,ready:false}
  let job:object|undefined
  const requests:string[]=[]
  let desktopStarting=true
  await page.route('**/api/hosts',async route=>{
    const req=route.request()
    if(req.method()==='GET' && desktopStarting){
      desktopStarting=false
      return route.abort('connectionrefused')
    }
    if(req.method()==='POST'){
      expect(req.postDataJSON()).toEqual({action:'connect',id})
      requests.push('connect')
      job={id:'recovered',action:'connect',target:id,busy:false,success:true,message:'ok'}
      host.ready=host.connected=true
      return route.fulfill({json:job})
    }
    return route.fulfill({json:{hosts:[host],windows:true,distros:['Ubuntu'],media:{},job}})
  })
  await page.route('**/api/remote/'+id+'/**',route=>{
    const req=route.request()
    expect(req.method()).toEqual('GET')
    if(!host.ready)return route.fulfill({status:409,json:{message:'运行主机未连接'}})
    if(req.url().endsWith('/bootstrap'))return route.fulfill({
      json:{standalone:true,version:1,session:'test',labels:[],active:'',mode:'control',remoteName:host.name}
    })
    return route.fulfill({json:{remoteName:host.name,active:'',revision:'r1',devices:[],candidates:[],
      machines:[],profiles:[],assets:{linux:true,files:{}},platforms:{native:true,available:[],locations:[],projects:[],distros:[],reasons:{}}}})
  })
  await page.goto('/?host='+id+'#/i/0/device')
  const recover = page.getByRole('button',{name:'重新连接主机'})
  await expect(recover).toBeVisible()
  await expect(page.getByText('Failed to fetch')).toHaveCount(0)
  expect(requests).toEqual([])
  await recover.click()
  await expect(page.getByRole('link',{name:/返回本机/})).toContainText(host.name)
  await expect(page.getByRole('button',{name:/连接 ADB/})).toBeVisible()
  expect(requests).toEqual(['connect'])
  host.ready=host.connected=false
  await page.reload()
  await expect(recover).toBeVisible()
  expect(requests).toEqual(['connect'])
  await recover.click()
  await expect(page.getByRole('link',{name:/返回本机/})).toContainText(host.name)
  expect(requests).toEqual(['connect','connect'])
})


test('a stale SSH link requests its password again and never uses another saved host', async ({ page }) => {
  const id='8'.repeat(16)
  const fp='SHA256:'+'A'.repeat(43)
  const host={id,kind:'ssh',auth:'password',name:'远端',address:'example.test',user:'test',service:25557,
    port:22,fingerprint:fp,connected:false,ready:false}
  const posted:string[]=[]
  await page.route('**/api/hosts',route=>{
    if(route.request().method()!=='GET')posted.push(route.request().postDataJSON().action)
    return route.fulfill({json:{hosts:[{...host,id:'0'.repeat(16),name:'另一台主机'},host],windows:true,distros:[],media:{}}})
  })
  await page.route('**/api/remote/'+id+'/**',route=>route.fulfill({status:409,json:{message:'运行主机未连接'}}))
  await page.goto('/?host='+id+'#/setup?page=devices')
  const recover=page.getByRole('button',{name:'重新连接主机'})
  await recover.click()
  const dialog=page.getByRole('dialog')
  await expect(dialog.getByRole('combobox',{name:'管理的主机'})).toContainText('远端')
  await expect(dialog).toContainText(fp)
  await expect(dialog.getByRole('button',{name:'连接并检测'})).toBeDisabled()
  await dialog.getByLabel('SSH 密码').fill('temporary-fixture')
  await expect(dialog.getByRole('button',{name:'连接并检测'})).toBeEnabled()
  await dialog.getByRole('button',{name:'取消'}).click()
  await recover.click()
  await expect(dialog.getByLabel('SSH 密码')).toHaveValue('')
  expect(posted).toEqual([])
})

test('only local ADB is added by default, deployment stays optional',async({page})=>{
  page.setDefaultTimeout(6000)
  await page.goto('/#/setup?page=devices')
  await page.getByRole('button',{name:'添加主机'}).click()
  const dialog=page.getByRole('dialog')
  const mode=dialog.getByRole('combobox',{name:'调度位置'})
  await expect(mode).toContainText('本机调度')
  await mode.click()
  await page.getByRole('option',{name:/主机独立调度/}).click()
  await expect(dialog.getByLabel('ALAS 端口')).toBeVisible()
  await mode.click()
  await page.getByRole('option',{name:/本机调度/}).click()
  await expect(dialog.getByLabel('ALAS 端口')).toHaveCount(0)
  await dialog.getByLabel('服务器地址').fill('fixture.invalid')
  await dialog.getByLabel('实例名称').fill('隧道实例')
  await dialog.getByLabel('SSH 用户名').fill('test')
  await dialog.getByLabel('远程 ADB 端口').fill('5585')
  await dialog.getByRole('button',{name:'读取主机指纹'}).click()
  await dialog.getByRole('button',{name:'建立 SSH 隧道'}).click()
  await expect(page.locator('.machine').filter({hasText:'隧道实例'})).toContainText('远程 ADB 5585')
  await page.getByRole('button',{name:'管理主机'}).click()
  await dialog.getByRole('button',{name:'断开'}).click()
  await expect(dialog).toHaveCount(0)
  await page.getByRole('button',{name:'管理主机'}).click()
  await dialog.getByRole('button',{name:'建立 SSH 隧道'}).click()
  await expect(dialog).toHaveCount(0)
})

test('WSL local mode inspects Windows devices without contacting an ALAS peer',async({page})=>{
  test.skip(process.platform!=='win32')
  const actions:string[]=[]
  page.on('request',req=>{
    if(req.method()==='POST'&&req.url().endsWith('/api/hosts'))actions.push(req.postDataJSON().action)
  })
  await page.goto('/#/setup?page=devices')
  await page.getByRole('button',{name:'添加主机'}).click()
  const dialog=page.getByRole('dialog')
  await dialog.getByRole('combobox',{name:'连接方式'}).click()
  await page.getByRole('option',{name:/WSL/}).click()
  const inventory=page.waitForRequest(req=>req.method()==='POST'&&req.url().endsWith('/api/setup')&&
    req.postDataJSON().action==='inventory')
  await dialog.getByRole('button',{name:'查看本机实例'}).click()
  expect((await inventory).postDataJSON().distro).toBe('Ubuntu-22.04')
  await expect(dialog).toHaveCount(0)
  expect(actions.filter(a=>a!=='detect')).toEqual([])
})
