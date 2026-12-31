import { test, expect, type Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { join } from 'node:path'
import type { Settings } from '../src/api/types'

async function capture(page: Page, name: string) {
  if (!process.env.ALAS_PREVIEW) return
  await page.evaluate(() => document.fonts.ready)
  await page.screenshot({ path: join(process.env.ALAS_PREVIEW, 'ALAS-WebUI-native-' + name + '.png') })
}
async function metadata(page: Page): Promise<Settings> {
  const headers = {'X-ALAS-Client': '1'}
  const current = await (await page.request.get('/api/state/0', {headers})).json()
  return (await page.request.get('/api/settings/0?revision=' + current.view.revision, {headers})).json()
}

test('one stop request waits for the current worker to exit before offering start', async ({ page }) => {
  const packet = await (await page.request.get('/api/state/0', {headers: {'X-ALAS-Client': '1'}})).json()
  const actions: string[] = []
  let publish: (state: 'running' | 'stopping' | 'stopped') => void
  await page.routeWebSocket('**/api/live/0*', socket => {
    publish = state => {
      packet.view.report.state = state
      packet.view.can_stop = state === 'running'
      packet.view.can_start = state === 'stopped'
      socket.send(JSON.stringify(packet))
    }
    publish('running')
  })
  await page.route('**/api/action/0', async route => {
    actions.push(route.request().postDataJSON().action)
    publish('stopping')
    await route.fulfill({json: {message: '已请求停止'}})
  })
  await page.goto('/#/i/0/overview')
  const control = (name: string) => page.getByRole('button', {name, exact: true})
  await control('停止').click()
  await expect(control('等待退出')).toBeDisabled()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(control('启动')).toHaveCount(0)
  await expect(control('停止')).toHaveCount(0)
  publish!('stopped')
  await expect(control('启动')).toBeEnabled()
  expect(actions).toEqual(['stop'])
})

test('history uses installed task names and keeps native commands and delay reasons', async ({page}) => {
  const packet = await (await page.request.get('/api/state/0', {headers: {'X-ALAS-Client': '1'}})).json()
  const history = [
    '12-27 19:43:38  shipyard · 未成功 · 3.9s · 期数按钮暂不可用，延后至 12-27 20:13',
    '12-27 19:43:42  goto_main · 已返回 · 3.1s',
    '12-27 19:49:30  opsi_daily · 已返回 · 23.9s',
    '12-27 19:49:54  future_task · 未成功 · 0.3s',
    '12-27 19:50:20  opsi_archive · 未成功 · 重读 2 次 · 已请求 ALAS 重启游戏 · 22.6s · 已重新核实页面，未重放操作，延后至 12-27 20:51',
    '12-27 19:50:55  commission · 未成功 · 重读 1 次 · 操作结果待核实，未自动重试 · 5.4s',
  ]
  Object.assign(packet.view.report, {total: 6, failed: 4, deferred: 2, history, current_task: '', last_command: 'goto_main'})
  await page.routeWebSocket('**/api/live/0*', socket => socket.send(JSON.stringify(packet)))
  await page.goto('/#/i/0/overview')
  await expect(page.locator('.resource-0 .resource-value')).toHaveText('返回母港')
  await page.getByRole('tab', {name:'实例详情'}).click()
  const rows = page.locator('.history-list .record')
  const shipyard = rows.filter({hasText:'开发船坞'})
  await expect(shipyard.locator('strong')).toHaveAttribute('title', 'shipyard')
  await expect(shipyard.locator('small')).toHaveText('期数按钮暂不可用，延后至 12-27 20:13')
  await expect(shipyard.locator('.outcome')).toHaveText('已延后')
  await expect(rows.locator('strong[title="goto_main"]')).toHaveText('返回母港')
  await expect(rows.locator('strong[title="opsi_daily"]')).toHaveText('大世界每日')
  await expect(rows.locator('strong[title="future_task"]')).toHaveText('future_task')
  const delayed = rows.filter({has: page.locator('strong[title="opsi_archive"]')})
  await expect(delayed.locator('.outcome.pending')).toHaveText('已延后')
  await expect(delayed).toContainText('已重新核实页面，未重放操作，延后至 12-27 20:51')
  await expect(delayed).toContainText('重读 2 次')
  await expect(delayed).toContainText('已请求 ALAS 重启游戏')
  await expect(delayed.locator('span:last-child')).toHaveText('22.6s')
  const failed = rows.filter({has: page.locator('strong[title="commission"]')})
  await expect(failed.locator('.outcome.failed')).toHaveText('未成功')
  await expect(failed).toContainText('操作结果待核实，未自动重试')
  await expect(failed.locator('span:last-child')).toHaveText('5.4s')
  for (const width of [1440, 390]) {
    await page.setViewportSize({width, height: 844})
    expect(await rows.evaluateAll(items => items.every(node => node.scrollWidth <= node.clientWidth + 1))).toBe(true)
  }
})

test('template protection explains a stopped command and links to its history at both widths', async ({page}) => {
  const packet = await (await page.request.get('/api/state/0', {headers: {'X-ALAS-Client': '1'}})).json()
  const detail = '当前模板已停止 · 操作结果待核实，未自动重试'
  Object.assign(packet.view.report, {
    state: 'failed', detail, total: 2, failed: 2, deferred: 0, current_task: '', last_command: 'shipyard',
    history: [
      '12-27 19:46:15  commission · 报错自动关闭 · 游戏状态校验异常（SemanticGateClosed），连续失败 3 次 · 0.6s',
      '12-27 19:50:12  shipyard · 未成功 · 操作结果待核实，未自动重试 · 6.8s',
    ],
  })
  await page.routeWebSocket('**/api/live/0*', socket => socket.send(JSON.stringify(packet)))
  for (const width of [1440, 390]) {
    await page.setViewportSize({width, height: 844})
    await page.goto('/#/i/0/overview')
    const warning = page.locator('.scheduler-widget .warning').filter({hasText: detail}).first()
    await expect(warning).toBeVisible()
    await expect(warning).toContainText('开发船坞')
    expect(await warning.evaluate(node => node.scrollWidth <= node.clientWidth + 1)).toBe(true)
    await warning.getByRole('link', {name:'查看详情'}).click()
    const rows = page.locator('.history-list .record')
    await expect(rows).toHaveCount(2)
    await expect(rows.first()).toContainText('操作结果待核实，未自动重试')
    await expect(rows.last().locator('.outcome.failed')).toHaveText('报错自动关闭')
    await expect(rows.last()).toContainText('连续失败 3 次')
    expect(await rows.evaluateAll(nodes => nodes.every(n => n.scrollWidth <= n.clientWidth + 1))).toBe(true)
  }
})

test('all installed ALAS task panels render with matching labels and controls', async ({page}) => {
  test.setTimeout(90000)
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto('/#/i/0/tasks')
  const doc = await metadata(page)
  // A desktop may control a retained profile and a newly deployed Linux node
  // with different upstream argument sets. Select the baseline from the input.
  const args=JSON.parse(await readFile(join(process.env.ALAS_TEST_ROOT!,'module/config/argument/args.json'),'utf8'))
  const counts=args.IslandGeneral ? {panels:69,tasks:58,fields:895,editable:848}
    : {panels:59,tasks:50,fields:838,editable:792}
  expect(doc.panels).toHaveLength(counts.panels)
  await expect(page.locator('.task-line[data-command]')).toHaveCount(counts.tasks)
  await expect(page.locator('.task-line .task-lock')).toHaveCount(4)
  await expect(page.getByRole('button', {name:'优先级',exact:true})).toBeEnabled()
  await capture(page,'tasks')
  await page.getByRole('button', {name:'优先级',exact:true}).click()
  await expect(page.getByRole('dialog')).toContainText('共 '+counts.tasks+' 项')
  await capture(page,'priority')
  await page.keyboard.press('Escape')
  let visible = 0
  let editable = 0
  for (const panel of doc.panels) {
    const fields = panel.groups.flatMap(group => group.items)
    visible += fields.length
    editable += fields.filter(f => f.editable).length
    await page.goto('/#/i/0/task/' + panel.name)
    const names = page.locator('.config-groups .field-name')
    await expect(names.first(), panel.name).toHaveAttribute('for', fields[0]!.path)
    await expect(names, panel.name).toHaveCount(fields.length)
    const labels = await names.evaluateAll(nodes => nodes.map(node => node.getAttribute('for')))
    expect(labels, panel.name).toEqual(fields.map(f => f.path))
    await expect(page.locator('.config-groups .field-control > output'), panel.name)
      .toHaveCount(fields.filter(f => !f.editable).length)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), panel.name).toBe(true)
    if (panel.name === 'Research') {
      await expect(page.locator('.cm-editor').first()).toBeVisible()
      await page.locator('.cm-editor').first().scrollIntoViewIfNeeded()
      await capture(page,'research')
    }
  }
  expect(visible).toBe(counts.fields)
  expect(editable).toBe(counts.editable)
  expect(errors).toEqual([])
})

test('task failure isolation defaults on and saves an explicit opt-out', async ({page}) => {
  await page.goto('/#/i/0/tasks')
  const isolation=page.getByRole('switch',{name:'报错自动停用单个任务'})
  await expect(isolation).toBeChecked()
  await expect(page.getByText(/30 分钟内第 3 个不同任务/)).toBeVisible()
  for (const checked of [false, true]) {
    await isolation.click()
    await expect(page.getByText('已自动保存')).toBeVisible()
    await page.reload()
    await expect(isolation).toBeChecked({checked})
  }
})

test('native large import, persistence and restore without identity or notification values', async ({page}) => {
  await page.goto('/#/i/0/tasks')
  const doc = await metadata(page)
  expect(JSON.stringify(doc)).not.toContain('private-test-string')
  const download = page.waitForEvent('download')
  await page.getByRole('button', {name:'导出任务配置'}).click()
  const original = await readFile(await (await download).path(), 'utf8')
  expect(original).not.toContain('OnePushConfig')
  expect(original).not.toContain('127.0.0.1')
  const data = JSON.parse(original)
  const changes = doc.panels.flatMap(p => p.groups.flatMap(g => g.items)).filter(
    f => f.editable && (f.type === 'checkbox' || f.path.endsWith('.Scheduler.NextRun')))
  for (const f of changes) {
    const [t,group,k] = f.path.split('.')
    data[t!][group!][k!] = f.type === 'checkbox' ? !f.value : '2025-02-03 12:34:56'
  }
  const save = async (content: string) => {
    await page.getByLabel('选择任务配置').setInputFiles({
      name:'sample.json', mimeType:'application/json', buffer:Buffer.from(content),
    })
    const commit = page.getByRole('dialog').getByRole('button',{name:/导入 \d+ 项/})
    await expect(commit).toHaveText('导入 ' + changes.length + ' 项')
    const request = page.waitForRequest('**/api/action/0')
    await commit.click()
    const write = await request
    expect(write.headers()['x-alas-bulk']).toBe('1')
    expect(write.postDataBuffer()!.byteLength).toBeGreaterThan(16384)
    await expect(page.getByText('已自动保存')).toBeVisible()
    await page.reload()
    await expect(page.getByRole('button', {name:'导出任务配置'})).toBeEnabled()
    const current = await metadata(page)
    const fields = new Map(current.panels.flatMap(p => p.groups.flatMap(g => g.items)).map(f => [f.path, f.stored]))
    const input = JSON.parse(content)
    for (const change of changes) {
      const [t,g,k] = change.path.split('.')
      expect(fields.get(change.path),change.path).toEqual(input[t!][g!][k!])
    }
  }
  await save(JSON.stringify(data))
  await save(original)
})

test('fleet tabs edit only the selected ALAS task and preserve native numeric types', async ({page}) => {
  await page.goto('/#/i/0/tasks')
  await page.getByRole('link', { name: '舰队配置' }).click()
  await expect(page.locator('.fleet-row')).toHaveCount(13)
  await capture(page, 'fleet')
  const main = page.locator('[id="Main.Fleet.Fleet1"]')
  await main.click()
  const action = page.waitForRequest('**/api/action/0')
  await page.getByRole('option',{name:'3',exact:true}).click()
  expect((await action).postDataJSON().changes).toEqual([{path:'Main.Fleet.Fleet1',value:'3'}])
  await expect(page.getByText('已自动保存')).toBeVisible()
  const doc = await metadata(page)
  const item = (task: string) => doc.panels.find(t => t.name === task)?.groups
    .flatMap(group => group.items).find(f => f.path === task + '.Fleet.Fleet1')
  expect(item('Main')?.stored).toBe(3)
  expect(item('Main2')?.stored).toBe(1)
  await main.click()
  await page.getByRole('option',{name:'1',exact:true}).click()
  await expect(page.getByText('已自动保存')).toBeVisible()
  await page.getByRole('tab',{name:'阵型与自律'}).click()
  await expect(page.locator('[id="Main.Fleet.Fleet2Mode"]')).toBeVisible()
  await capture(page, 'tactics')
  await page.getByRole('tab',{name:'潜艇'}).click()
  await expect(page.locator('[id="Main.Submarine.Fleet"]')).toBeVisible()
  await page.getByRole('tab',{name:'大世界'}).click()
  await expect(page.locator('.fleet-row')).toHaveCount(9)
  await page.reload()
  await expect(page.getByRole('tab',{name:'大世界'})).toHaveAttribute('aria-selected','true')
  await page.getByRole('searchbox',{name:'搜索舰队任务'}).fill('OpsiStronghold')
  await expect(page.locator('.fleet-row')).toHaveCount(1)
  await expect(page.locator('.cm-editor')).toBeVisible()
  await page.getByRole('searchbox',{name:'搜索舰队任务'}).clear()
  await page.setViewportSize({width:390,height:844})
  await page.getByRole('tab',{name:'出击编队'}).click()
  await expect(main).toBeVisible()
  await capture(page,'fleet-phone')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true)
})
