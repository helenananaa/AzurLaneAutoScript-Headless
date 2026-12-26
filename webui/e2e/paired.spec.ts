import { test, expect } from '@playwright/test'

test('new templates default to the desktop even while viewing the independent peer',async({page})=>{
  await page.goto('/?host='+'a'.repeat(16)+'#/i/0/tasks')
  const tabs=page.getByRole('navigation',{name:'切换配置'})
  await expect(tabs.getByRole('button',{name:'AAA',exact:true})).toBeVisible()
  await tabs.getByRole('button',{name:'新建配置'}).click()
  const dialog=page.getByRole('dialog')
  await expect(dialog.getByRole('combobox',{name:'调度位置'})).toContainText('本机调度')
  await dialog.getByLabel('配置名称').fill('桌面默认')
  await dialog.getByRole('button',{name:'创建',exact:true}).click()
  await expect(page).toHaveURL(/\/#\/i\/0\/task\/Alas$/)
  await expect(page.locator('.profile-tab.current')).toContainText('桌面默认')
  await tabs.getByRole('button',{name:'删除配置 桌面默认'}).click()
  await page.getByRole('dialog').getByRole('button',{name:'确认删除',exact:true}).click()
  await expect(page.locator('.profile-tab.current')).toContainText('AAA')
})

test('browsing another device host preserves the profile, binding moves only selected ALAS tasks', async ({page})=>{
  test.setTimeout(60000)
  page.setDefaultTimeout(6000)
  const errors:string[]=[]
  page.on('pageerror',e=>errors.push(e.message))
  const tab=(name:string)=>page.getByRole('navigation',{name:'切换配置'}).getByRole('button',{name,exact:true})
  const combo=(name:string)=>page.getByRole('combobox',{name,exact:true})
  async function choose(name:string,value:string|RegExp){
    await combo(name).click()
    await page.getByRole('option',{name:value}).click()
  }
  async function current(name:string){
    for (const n of ['ALAS','AAA','111'])await expect(tab(n)).toHaveCount(1)
    await expect(tab(name)).toHaveAttribute('aria-current','page')
  }
  const save=page.getByRole('button',{name:'保存连接',exact:true})
  await page.goto('/#/i/0/device')
  await current('AAA')
  await expect(page.locator('.machine')).toContainText('桌面设备')
  await choose('运行主机','测试 Linux')
  await expect(page.locator('.machine')).toContainText('远端设备')
  await expect(page.locator('.machine')).not.toContainText('桌面设备')
  await current('AAA')
  await page.reload()
  await expect(page.locator('.machine')).toContainText('远端设备')
  await current('AAA')
  await tab('111').click()
  await current('111')
  await expect(page.locator('.machine')).toContainText('远端设备')
  await choose('运行主机',/本机 ·/)
  await expect(page.locator('.machine')).toContainText('桌面设备')
  await current('111')
  await tab('AAA').click()
  await current('AAA')
  await page.getByRole('link',{name:'前往 ALAS 设置'}).click()
  await expect(combo('运行主机')).toContainText('本机')
  await choose('运行主机','测试 Linux')
  await expect(combo('模拟器地址')).toContainText('暂不连接')
  await choose('模拟器地址',/远端设备/)
  await choose('游戏服务器',/巴巴罗萨/)
  await save.click()
  await expect(page).toHaveURL(/\?host=a{16}#\/i\/0\/task\/Alas$/)
  await current('AAA')
  await expect(combo('模拟器地址')).toContainText('远端设备')
  await expect(combo('游戏服务器')).toContainText('巴巴罗萨')
  await page.reload()
  await current('AAA')
  await expect(combo('运行主机')).toContainText('测试 Linux')
  await choose('运行主机',/本机 ·/)
  await choose('模拟器地址',/桌面设备/)
  await save.click()
  await expect(page).toHaveURL(/:\d+\/#\/i\/0\/task\/Alas$/)
  await current('AAA')
  await expect(combo('模拟器地址')).toContainText('桌面设备')
  expect(errors).toEqual([])
})


test('offline tabs stay visible and cross-host copies are unbound', async ({page})=>{
  const tabs=page.getByRole('navigation',{name:'切换配置'})
  await page.goto('/#/i/0/tasks')
  await expect(tabs.getByRole('button',{name:'111',exact:true})).toBeVisible()
  await page.route('**/api/hosts',async route=>{
    const book=await (await route.fetch()).json()
    for(const host of book.hosts){host.connected=false;host.ready=false}
    await route.fulfill({json:book})
  })
  await page.reload()
  await expect(tabs.getByRole('button',{name:'111 · 离线',exact:true})).toBeVisible()
  await expect(tabs.getByRole('button',{name:'删除配置 111'})).toBeDisabled()
  await page.unroute('**/api/hosts')
  await page.reload()
  await expect(tabs.getByRole('button',{name:'111',exact:true})).toBeVisible()
  await tabs.getByRole('button',{name:'新建配置'}).click()
  const dialog=page.getByRole('dialog')
  await dialog.getByRole('radio',{name:'复制现有配置'}).click()
  await dialog.getByRole('combobox',{name:'来源配置'}).click()
  await page.getByRole('option',{name:/111/}).click()
  await dialog.getByLabel('配置名称').fill('独立副本')
  await dialog.getByRole('button',{name:'创建',exact:true}).click()
  await expect(page.locator('.profile-tab.current')).toContainText('独立副本')
  await expect(page.getByRole('combobox',{name:'模拟器地址'})).toContainText('暂不连接')
  await expect(tabs.getByRole('button',{name:'111',exact:true})).toBeVisible()
})

test('profile switching keeps the loaded application and selects the requested settings', async ({page})=>{
  test.setTimeout(45000)
  await page.goto('/#/i/0/tasks')
  const tab=(name:string)=>page.getByRole('navigation',{name:'切换配置'}).getByRole('button',{name,exact:true})
  const ready=async(name:string)=>{
    await expect(tab(name)).toHaveAttribute('aria-current','page')
    await expect(page.getByRole('switch',{name:/困难.*开关/})).toBeEnabled()
    await expect(page).toHaveTitle('任务管理 · '+name+' · ALAS Headless')
  }
  if(await tab('AAA').getAttribute('aria-current')!=='page')await tab('AAA').click()
  await ready('AAA')
  let reloads=0
  page.on('domcontentloaded',()=>{reloads++})
  const timings={local:[] as number[],toPeer:[] as number[],fromPeer:[] as number[]}
  for(let round=0;round<3;round++){
    for(const [name,category] of [['ALAS','local'],['AAA','local'],['111','toPeer'],['AAA','fromPeer']] as const){
      await expect(tab(name)).toBeEnabled()
      const start=Date.now()
      await tab(name).click()
      await ready(name)
      timings[category].push(Date.now()-start)
    }
  }
  console.log('profile timings', JSON.stringify({timings,reloads}))
  expect(reloads).toBe(0)
})

test('in-page switching isolates autosaves and waits for pending writes', async ({page})=>{
  const tab=(name:string)=>page.getByRole('navigation',{name:'切换配置'}).getByRole('button',{name,exact:true})
  const toggle=page.getByRole('switch',{name:/困难.*开关/})
  await page.goto('/#/i/0/tasks')
  await expect(tab('AAA')).toBeVisible()
  if(await tab('AAA').getAttribute('aria-current')!=='page')await tab('AAA').click()
  await expect(toggle).toBeEnabled()
  const local=await toggle.isChecked()
  await tab('111').click()
  await expect(tab('111')).toHaveAttribute('aria-current','page')
  await expect(toggle).toBeEnabled()
  const peer=await toggle.isChecked()
  let release!:()=>void
  const hold=new Promise<void>(resolve=>{release=resolve})
  await page.route('**/api/remote/*/action/0',async route=>{
    await hold
    await route.continue()
  })
  const sending=page.waitForRequest(req=>req.url().includes('/api/remote/')&&req.url().endsWith('/action/0'))
  await toggle.click()
  await sending
  await expect(tab('AAA')).toBeDisabled()
  release()
  await expect(tab('AAA')).toBeEnabled()
  await tab('AAA').click()
  await expect(tab('AAA')).toHaveAttribute('aria-current','page')
  await expect(toggle).toBeChecked({checked:local})
  await tab('111').click()
  await expect(tab('111')).toHaveAttribute('aria-current','page')
  await expect(toggle).toBeChecked({checked:!peer})
  await page.reload()
  await expect(toggle).toBeChecked({checked:!peer})
})

test('device host switching keeps the document, task socket and active template', async ({page})=>{
  await page.goto('/#/i/0/device')
  const host=page.getByRole('combobox',{name:'运行主机',exact:true})
  const active=page.locator('.profile-tab.current .instance-tab-name')
  const name=await active.innerText()
  const machine=page.locator('.machine')
  await expect(machine).toContainText('桌面设备')
  await expect(host).toBeEnabled()
  let reloads=0,sockets=0
  page.on('domcontentloaded',()=>reloads++)
  page.on('websocket',()=>sockets++)
  const timings={toPeer:[] as number[],toLocal:[] as number[]}
  const interactive={toPeer:[] as number[],toLocal:[] as number[]}
  for(let round=0;round<3;round++){
    for(const [label,expected,group] of [['测试 Linux','远端设备','toPeer'],[/本机 ·/,'桌面设备','toLocal']] as const){
      await host.click()
      const option=page.getByRole('option',{name:label})
      await expect(option).toBeVisible()
      const started=Date.now()
      await option.click()
      await machine.filter({hasText:expected}).waitFor({state:'visible'})
      timings[group].push(Date.now()-started)
      await page.locator('button[aria-label="刷新设备"]:enabled').waitFor()
      interactive[group].push(Date.now()-started)
      await expect(active).toHaveText(name)
      await expect(host).toBeEnabled()
    }
  }
  console.log('host timings', JSON.stringify({timings,interactive,reloads,sockets}))
  expect(reloads).toBe(0)
  expect(sockets).toBe(0)
})

test('the device host and selected client follow the library across task tabs',async({page})=>{
  const tabs=page.getByRole('navigation',{name:'切换配置'})
  const tab=(name:string)=>tabs.getByRole('button',{name,exact:true})
  const nav=(name:string)=>page.getByRole('link',{name,exact:true})
  await page.goto('/#/i/0/device')
  await page.getByRole('combobox',{name:'运行主机'}).click()
  await page.getByRole('option',{name:'测试 Linux'}).click()
  const machine=page.locator('.machine')
  await expect(machine).toContainText('远端设备')
  const en=machine.getByRole('tab',{name:/美服 EN/})
  await en.click()
  await expect(en).toHaveAttribute('aria-selected','true')
  await nav('任务管理').click()
  await tab('111').click()
  await expect(tab('111')).toHaveAttribute('aria-current','page')
  await tab('AAA').click()
  await expect(tab('AAA')).toHaveAttribute('aria-current','page')
  await nav('实例管理').click()
  await expect(machine).toContainText('远端设备')
  await expect(en).toHaveAttribute('aria-selected','true')
  await expect(machine).not.toContainText('当前配置已选择')
  await expect(page.getByRole('button',{name:'刷新设备'})).toBeEnabled()
  await page.reload()
  await expect(machine).toContainText('远端设备')
})

test('a superseded device read cannot replace the current host or redirect commands',async({page})=>{
  const host=page.getByRole('combobox',{name:'运行主机',exact:true})
  const refresh=page.getByRole('button',{name:'刷新设备'})
  const machine=page.locator('.machine')
  const choose=async(name:string|RegExp)=>{
    await host.click()
    await page.getByRole('option',{name}).click()
  }
  await page.goto('/#/i/0/device')
  await expect(refresh).toBeEnabled()
  await choose('测试 Linux')
  await expect(machine).toContainText('远端设备')
  await expect(refresh).toBeEnabled()
  const inventory=async(path:string)=>{
    const sending=page.waitForRequest(req=>req.method()==='POST'&&req.url().endsWith('/setup'))
    await refresh.click()
    const req=await sending
    expect(new URL(req.url()).pathname).toBe(path)
    expect(req.postDataJSON().action).toBe('inventory')
    await expect(refresh).toBeEnabled()
  }
  await inventory('/api/remote/'+'a'.repeat(16)+'/setup')
  await choose(/本机 ·/)
  await expect(refresh).toBeEnabled()
  let release!:()=>void
  const hold=new Promise<void>(resolve=>{release=resolve})
  const peer='**/api/remote/*/setup'
  await page.route(peer,async route=>{
    await hold
    await route.continue()
  })
  const reading=page.waitForRequest(peer)
  await choose('测试 Linux')
  await reading
  try{
    await expect(machine).toContainText('远端设备')
    await expect(refresh).toBeDisabled()
    await choose(/本机 ·/)
    await expect(machine).toContainText('桌面设备')
    await expect(refresh).toBeEnabled()
  }finally{release()}
  await page.unrouteAll({behavior:'wait'})
  await inventory('/api/setup')
  await expect(machine).toContainText('桌面设备')
  await expect(page).toHaveURL(/\/#\/i\/0\/device$/)
})

test('choosing an offline host and reconnecting leaves the selector clickable',async({page})=>{
  await page.emulateMedia({reducedMotion:'no-preference'})
  let connected=false
  const id='a'.repeat(16)
  await page.route('**/api/hosts',async route=>{
    if(route.request().method()==='POST'){
      expect(route.request().postDataJSON()).toEqual({action:'connect',id})
      connected=true
    }
    const job={id:'reconnected',action:'connect',target:id,success:true,busy:false,message:''}
    const host={id,kind:'wsl',address:'Ubuntu',service:25557,name:'测试 Linux',connected,ready:connected}
    await route.fulfill({json:route.request().method()==='POST'?job:{
      hosts:[host],windows:true,distros:['Ubuntu'],media:{},job:connected?job:undefined
    }})
  })
  await page.goto('/#/i/0/device')
  const select=page.getByRole('combobox',{name:'运行主机',exact:true})
  await select.click()
  await page.getByRole('option',{name:/测试 Linux.*未连接/}).click()
  await page.getByRole('button',{name:'连接并检测'}).click({timeout:4000})
  await expect(page.locator('.machine')).toContainText('远端设备')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await select.click({timeout:3000})
  await page.getByRole('option',{name:/本机 ·/}).click()
  await expect(page.locator('.machine')).toContainText('桌面设备')
})

test('an offline peer opens its own tasks and never redirects execution or device selection',async({page})=>{
  const tabs=page.getByRole('navigation',{name:'切换配置'})
  const tab=(name:string)=>tabs.getByRole('button',{name,exact:true})
  const toggle=page.getByRole('switch',{name:/困难.*开关/})
  const peer='a'.repeat(16)
  await page.goto('/#/i/0/tasks')
  await expect(tab('111')).toBeVisible()
  await tab('111').click()
  await expect(tab('111')).toHaveAttribute('aria-current','page')
  await expect(toggle).toBeEnabled()
  const previous=await toggle.isChecked()
  await tab('AAA').click()
  await expect(tab('AAA')).toHaveAttribute('aria-current','page')
  const local=await toggle.isChecked()
  const writes:string[]=[]
  page.on('request',r=>{if(r.method()==='POST'&&r.url().includes('/action/'))writes.push(r.url())})
  await page.route('**/api/hosts',async route=>{
    const book=await (await route.fetch()).json()
    for(const host of book.hosts){host.connected=false;host.ready=false}
    await route.fulfill({json:book})
  })
  await page.route('**/api/remote/**',route=>route.abort('connectionrefused'))
  await page.reload()
  await tab('111 · 离线').click()
  await expect(tab('111 · 离线')).toHaveAttribute('aria-current','page')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(toggle).toBeChecked({checked:previous})
  await toggle.click()
  await expect(toggle).toBeChecked({checked:!previous})
  await page.reload()
  await expect(toggle).toBeChecked({checked:!previous})
  await page.getByRole('button',{name:'启动调度',exact:true}).first().click()
  await expect(page.getByText(/无法提交调度命令/)).toBeVisible()
  await page.getByRole('link',{name:'实例管理',exact:true}).click()
  await expect(page.locator('.machine')).toContainText('桌面设备')
  await tab('AAA').click()
  await expect(tab('AAA')).toHaveAttribute('aria-current','page')
  await expect(page.locator('.machine')).toContainText('桌面设备')
  await page.getByRole('link',{name:'任务管理',exact:true}).click()
  await expect(toggle).toBeChecked({checked:local})
  expect(writes).toEqual([])
  await page.unroute('**/api/remote/**')
  await page.unroute('**/api/hosts')
  await page.reload()
  await tab('111').click()
  await expect(toggle).toBeChecked({checked:previous})
  await page.getByRole('button',{name:'应用离线修改'}).click()
  await expect(page.getByRole('button',{name:'应用离线修改'})).toHaveCount(0)
  await expect(toggle).toBeChecked({checked:!previous})
  expect(writes.map(url=>new URL(url).pathname)).toEqual(['/api/remote/'+peer+'/action/0'])
  await tab('AAA').click()
})

test('a dropped remote run reports unknown outcome without replaying or blocking local tabs',async({page})=>{
  const id='a'.repeat(16)
  const tab=(name:string)=>page.getByRole('navigation',{name:'切换配置'}).getByRole('button',{name,exact:true})
  const calls:string[]=[]
  let drop=()=>{}
  await page.routeWebSocket('**/api/remote/*/live/0*',async socket=>{
    const packet=await (await page.request.get('/api/remote/'+id+'/state/0',{headers:{'X-ALAS-Client':'1'}})).json()
    packet.view.report.state='running'
    packet.view.can_stop=true
    drop=()=>{void socket.close({code:1011})}
    socket.send(JSON.stringify(packet))
  })
  page.on('request',r=>{if(r.method()==='POST'&&r.url().includes('/action/'))calls.push(r.url())})
  await page.goto('/#/i/0/tasks')
  await tab('111').click()
  await expect(page.getByRole('button',{name:'请求停止'}).first()).toBeVisible()
  drop()
  await expect(page.getByRole('alert').filter({hasText:'运行中与主机断开'})).toBeVisible()
  await tab('AAA').click()
  await expect(tab('AAA')).toHaveAttribute('aria-current','page')
  expect(calls).toEqual([])
})

test('deleting the last peer template identifies its host and preserves the desktop',async({page})=>{
  await page.goto('/#/i/0/device')
  const active=page.locator('.profile-tab.current .instance-tab-name')
  const name=await active.innerText()
  const remove=page.getByRole('button',{name:'删除配置 111',exact:true})
  await remove.click()
  const dialog=page.getByRole('dialog',{name:'删除配置'})
  await expect(dialog).toContainText('测试 Linux 上的配置「111」')
  await expect(dialog).toContainText('专属日志将永久删除')
  const submitted=page.waitForRequest(req=>req.method()==='POST'&&req.url().endsWith('/setup')
    &&req.postDataJSON().action==='deleteProfile')
  await dialog.getByRole('button',{name:'确认删除'}).click()
  expect(new URL((await submitted).url()).pathname).toBe('/api/remote/'+'a'.repeat(16)+'/setup')
  await expect(dialog).toHaveCount(0)
  await expect(remove).toHaveCount(0)
  await expect(active).toHaveText(name)
  await expect(page.locator('.machine')).toContainText('桌面设备')
})

test('diagnostic downloads, settings and previews stay on the selected host',async({page})=>{
  page.setDefaultTimeout(6000)
  await page.goto('/#/i/0/settings')
  const name=await page.locator('.profile-tab.current .instance-tab-name').innerText()
  await page.getByRole('link',{name:'日志与诊断'}).click()
  await expect(page.getByRole('heading',{name:'历史日志'})).toBeVisible()
  const host=page.getByRole('combobox',{name:'日志主机'})
  const days=page.getByLabel('保留天数')
  await expect(days).toHaveValue('30')
  await days.fill('14')
  await page.getByRole('button',{name:'保存保留设置'}).click()
  await expect(page.getByRole('status')).toContainText('已保存')
  await host.click()
  await page.getByRole('option',{name:'测试 Linux'}).click()
  await expect(days).toHaveValue('30')
  const exporting=page.waitForRequest(req=>req.url().endsWith('/diagnostics')&&req.postDataJSON()?.action==='export')
  const download=page.waitForEvent('download')
  await page.getByRole('button',{name:'导出诊断包'}).click()
  expect(new URL((await exporting).url()).pathname).toBe('/api/remote/'+'a'.repeat(16)+'/diagnostics')
  expect((await download).suggestedFilename()).toMatch(/^ALAS-diagnostics-.*\.zip$/)
  await expect(page.locator('.profile-tab.current .instance-tab-name')).toHaveText(name)
  await page.setViewportSize({width:390,height:844})
  await expect(page.getByRole('button',{name:'导出诊断包'})).toBeVisible()
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
  await host.click()
  await page.getByRole('option',{name:/本机 ·/}).click()
  await expect(days).toHaveValue('14')
  await page.getByRole('combobox',{name:'日志模板'}).click()
  await page.getByRole('option',{name:'主机与设备'}).click()
  await expect(page.getByRole('combobox',{name:'日志模板'})).toContainText('主机与设备')
})
