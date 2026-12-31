import { test, expect, type Page } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import { join } from 'node:path'

async function preview(page: Page, name: string) {
  const dir = process.env.ALAS_PREVIEW
  if (dir) {
    await page.evaluate(() => document.fonts.ready)
    await page.screenshot({ path: join(dir, 'ALAS-WebUI-' + name + '.png') })
  }
}
test('responsive overview, schedule and theme', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', (err) => errors.push(err.message))
  page.on('console', (msg) => {
    if (msg.type() === 'error') errors.push(msg.text())
  })
  await page.goto('/')
  await expect(page.getByText('演示模式')).toBeVisible()
  await expect(page.locator('.resource-card')).toHaveCount(4)
  await expect(page.locator('.resource-grid')).not.toContainText('截止')
  await expect(page.locator('.rail-task-item')).toHaveCount(7)
  await expect(page.locator('.log-entry-line')).toHaveCount(11)
  await preview(page, 'desktop')
  await page.getByRole('button', { name: '切换明暗主题' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'modern-dark')
  await preview(page, 'dark')
  await page.getByRole('button', { name: '切换明暗主题' }).click()
  for (const [width, height] of [
    [1100, 750],
    [980, 820],
    [760, 900],
    [390, 844],
    [320, 680],
  ] as const) {
    await page.setViewportSize({ width, height })
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
      .toBeTruthy()
    if (width === 390) await preview(page, 'mobile')
  }
  await page.getByRole('button', { name: '展开任务计划', exact: false }).click()
  await page.locator('[data-task="Hard"]').click()
  await expect(page.getByRole('heading', { name: '困难图', level: 1 })).toBeVisible()
  await page.getByRole('button', { name: '任务菜单' }).click()
  await page.getByRole('link', { name: '运行额度' }).click()
  await expect(page.getByText('CAMPAIGN_SORTIE')).toBeVisible()
  expect(errors).toEqual([])
})
const python = process.env.ALAS_TEST_PYTHON!
function terminalSnapshot() {
  const output = execFileSync(
    python,
    ['-B', '../scripts/python/run_alas_tui.py', '--connect', process.env.ALAS_TEST_PORT!, '--snapshot'],
    { encoding: 'utf8' },
  )
  return JSON.parse(output)
}

test('Web and Textual see the same scheduler and autosaved settings', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('button', { name: '停止', exact: true })).toBeEnabled()
  expect(terminalSnapshot()[0].report.state).toBe('running')
  let release!: () => void
  const hold = new Promise<void>(resolve => { release = resolve })
  const actions: string[] = []
  await page.route('**/api/action/0', async route => {
    actions.push(route.request().postDataJSON().action)
    await hold
    await route.continue()
  })
  await page.getByRole('button', { name: '停止', exact: true }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('button', {name: '正在提交…'})).toBeDisabled()
  await expect.poll(() => actions).toEqual(['stop'])
  release()
  await expect(page.getByRole('button', { name: '启动' })).toBeEnabled()
  expect(terminalSnapshot()[0].report.state).toBe('stopped')
  await page.getByRole('button', { name: '启动' }).click()
  await expect(page.getByRole('button', { name: '停止', exact: true })).toBeEnabled()
  expect(actions).toEqual(['stop', 'start'])
  expect(terminalSnapshot()[0].report.state).toBe('running')
  execFileSync(python, ['-B', 'e2e/terminal.py'], { timeout: 12000 })
  await expect(page.getByRole('button', { name: '启动' })).toBeEnabled()
  await page.getByRole('button', { name: '启动' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '停止', exact: true })).toBeEnabled()
  expect(terminalSnapshot()[0].report.state).toBe('running')
  await page.getByRole('link', { name: '验证', exact: true }).click()
  await page.getByRole('searchbox', { name: '搜索任务' }).fill('hard')
  await page.getByRole('link', { name: '困难图', exact: true }).click()
  const toggle = page.getByRole('switch', { name: '启用该功能' })
  await expect(toggle).toBeChecked()
  await toggle.click()
  await page.getByRole('link', { name: '运行总览' }).click()
  await expect(page).toHaveURL(/overview$/)
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect(terminalSnapshot()[1].tasks.find((t: { name: string }) => t.name === 'Hard').enabled).toBeFalsy()
  await page.goto('/#/i/1/task/Hard')
  await page.reload()
  await expect(toggle).not.toBeChecked()
  await preview(page, 'settings')
})

test('concurrent Web edits preserve a stale draft, never silently overwrite', async ({ page, context }) => {
  const other = await context.newPage()
  const route = '/#/i/1/task/Exercise'
  await Promise.all([page.goto(route), other.goto(route)])
  let release!: () => void
  const hold = new Promise<void>(resolve => { release = resolve })
  await other.route('**/api/action/1', async request => {
    await hold
    await request.continue()
  })
  const pending = other.waitForRequest('**/api/action/1')
  await other.getByRole('switch').click()
  await pending
  await page.getByRole('combobox', {name:'演习策略'}).click()
  await page.getByRole('option', {name:'周六零点'}).click()
  await expect(page.getByText('已自动保存')).toBeVisible()
  release()
  await expect(other.getByText(/草稿保留/)).toBeVisible()
  await expect(other.getByRole('switch')).not.toBeChecked()
  await other.getByRole('button', { name: '放弃草稿并重载' }).click()
  await expect(other.getByRole('combobox', { name: '演习策略' })).toHaveText('周六零点')
  await other.close()
})

test('log filters, clear, export, resize and keyboard tabs', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: '展开筛选' }).click()
  await page.getByRole('searchbox', { name: '搜索日志' }).fill('hard')
  await expect(page.locator('.log-entry-line')).toHaveCount(1)
  await expect(page.locator('.log-entry-line')).toContainText('12-4')
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出当前日志' }).click()
  expect((await download).suggestedFilename()).toMatch(/logs.txt$/)
  await page.getByRole('button', { name: '清空当前视图' }).click()
  await expect(page.locator('.log-entry-line')).toHaveCount(0)
  await page.getByRole('button', { name: '恢复全部日志' }).click()
  await expect(page.locator('.log-entry-line').first()).toBeVisible()
  await page.getByRole('tab', { name: '日志' }).press('ArrowRight')
  await expect(page.getByRole('heading', { name: '游戏状态' })).toBeVisible()
  await expect(page.locator('.game-facts')).toContainText('暂无数据')
  await preview(page, 'game')
  await page.getByRole('tab', { name: '游戏状态' }).press('ArrowRight')
  await expect(page.getByRole('heading', { name: '运行统计' })).toBeVisible()
  await page.getByRole('tab', { name: '运行统计' }).press('ArrowRight')
  await expect(page.getByText('持久配置')).toBeVisible()
  const rail = page.locator('.instance-page-rail-wrap')
  const before = (await rail.boundingBox())!.width
  await page.locator('.modern-rail-resize-handle').press('ArrowRight')
  await expect.poll(async () => (await rail.boundingBox())!.width).toBeGreaterThan(before)
  await page.getByRole('button', { name: '切换调度栏位置' }).click()
  await expect(page.locator('.instance-page-grid')).toHaveAttribute('data-scheduler-position', 'right')
  await expect(page.getByRole('link', { name: '运行记录' })).toHaveCount(0)
  await expect(page.locator('.history-list')).toBeVisible()
  await expect(page.locator('.history-list')).toContainText('委托')
  await expect(page.locator('.details')).not.toContainText('截止')
  await page.goto('/#/i/0/records')
  await expect(page).toHaveURL(/i\/0\/overview$/)
})

test('a lost socket disables control until a fresh snapshot arrives', async ({ page }) => {
  let attempts = 0
  let disconnect: () => void = () => {}
  await page.routeWebSocket('**/api/live/*', (ws) => {
    attempts++
    const server = ws.connectToServer()
    disconnect = () => {
      void ws.close({ code: 1011, reason: 'test disconnect' })
      void server.close()
    }
  })
  await page.goto('/')
  await expect(page.getByRole('button', { name: '停止', exact: true })).toBeEnabled()
  disconnect()
  await expect(page.getByRole('button', { name: '停止', exact: true })).toBeDisabled()
  await expect.poll(() => attempts, { timeout: 9000 }).toBeGreaterThan(1)
  await expect(page.getByRole('button', { name: '停止', exact: true })).toBeEnabled()
  expect(terminalSnapshot()[0].report.state).toBe('running')
})

test('running settings autosave without stopping or modifying another profile', async ({page}) => {
  await page.goto('/#/i/0/task/Hard')
  const input = page.getByRole('textbox', {name:'困难关卡'})
  await expect(input).toHaveValue('12-4')
  await input.fill('12-3')
  await expect(page.getByText('已自动保存')).toBeVisible()
  await page.reload()
  await expect(input).toHaveValue('12-3')
  expect(terminalSnapshot()[0].report.state).toBe('running')
  await page.getByRole('link', {name:'验证', exact:true}).click()
  await expect(input).toHaveValue('12-4')
  await page.getByRole('link', {name:'日用', exact:true}).click()
  await input.fill('12-4')
  await page.getByRole('link', {name:'← 任务管理'}).click()
  const toggle = page.getByRole('switch', {name:'困难图开关'})
  await expect(toggle).toBeChecked()
  await toggle.click()
  await expect(page.getByText('已自动保存')).toBeVisible()
  await expect(page.getByRole('button', {name: '停止', exact: true})).toBeEnabled()
  await page.reload()
  await expect(toggle).not.toBeChecked()
  await toggle.click()
  await expect(page.getByText('已自动保存')).toBeVisible()
  expect(terminalSnapshot()[0].report.state).toBe('running')
})

test('task manager filters, updates a native switch and reloads the persisted schedule', async ({ page }) => {
  await page.goto('/#/i/1/tasks')
  await expect(page.locator('.task-summary')).not.toContainText('截止')
  await page.getByRole('searchbox', { name: '筛选任务' }).fill('hard')
  const toggle = page.getByRole('switch', { name: '困难图开关' })
  await expect(toggle).toBeEnabled()
  const before = await toggle.isChecked()
  await toggle.click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByText('已自动保存')).toBeVisible()
  await expect(toggle).toBeChecked({checked: !before})
  await page.reload()
  await expect(toggle).toBeChecked({checked: !before})
  await page.getByRole('link', {name:'配置困难图', exact:true}).click()
  await expect(page.getByRole('switch', {name:'启用该功能'})).toBeChecked({checked: !before})
  await page.setViewportSize({width:390,height:844})
  await page.getByRole('link', {name:'← 任务管理'}).click()
  await expect(page.getByRole('button', {name:'启动'})).toBeVisible()
  expect(await page.evaluate(() => document.body.scrollWidth <= innerWidth)).toBeTruthy()
})

test('edits during a pending save are written in order, including a reversal', async ({page}) => {
  await page.goto('/#/i/1/tasks')
  const toggle = page.getByRole('switch', {name:'困难图开关'})
  await expect(toggle).toBeEnabled()
  const original = await toggle.isChecked()
  let release!: () => void
  const hold = new Promise<void>(resolve => { release = resolve })
  const values: boolean[] = []
  await page.route('**/api/action/1', async route => {
    values.push(route.request().postDataJSON().changes[0].value)
    await hold
    await route.continue()
  })
  await toggle.click()
  await expect.poll(() => values.length).toBe(1)
  await expect(page.getByRole('button', {name:'启动'})).toBeDisabled()
  await toggle.click()
  release()
  await expect(page.getByText('已自动保存')).toBeVisible()
  expect(values).toEqual([!original,original])
  await page.reload()
  await expect(toggle).toBeChecked({checked:original})
})

test('a failed save keeps the draft for correction or retry', async ({page}) => {
  await page.goto('/#/i/1/task/Hard')
  const toggle = page.getByRole('switch')
  await expect(toggle).toBeEnabled()
  const original = await toggle.isChecked()
  await page.route('**/api/action/1', route => route.fulfill({
    status: 409, json: {message:'模拟保存失败'},
  }), {times:1})
  await toggle.click()
  await expect(page.getByRole('alert')).toContainText('模拟保存失败')
  await expect(toggle).toBeChecked({checked: !original})
  await page.getByRole('link', {name:'← 任务管理'}).click()
  await page.getByRole('button', {name:'继续编辑'}).click()
  await page.getByRole('button', {name:'重试'}).click()
  await expect(page.getByText('已自动保存')).toBeVisible()
  await page.reload()
  await expect(toggle).toBeChecked({checked: !original})
})

test('text changes are debounced and navigation flushes the latest value', async ({page}) => {
  await page.goto('/#/i/1/task/Hard')
  const input = page.getByRole('textbox', {name:'困难关卡'})
  const writes: string[] = []
  page.on('request', request => {
    if (request.url().endsWith('/api/action/1')) writes.push(request.postDataJSON().changes[0].value)
  })
  await input.fill('1')
  await input.fill('12-')
  await input.fill('12-3')
  await expect(page.getByText('已自动保存')).toBeVisible()
  expect(writes).toEqual(['12-3'])
  await input.fill('12-4')
  await page.getByRole('link', {name:'← 任务管理'}).click()
  await expect(page).toHaveURL(/tasks$/)
  expect(writes).toEqual(['12-3', '12-4'])
  await page.getByRole('link', {name:'配置困难图', exact:true}).click()
  await expect(input).toHaveValue('12-4')
})

test('running edits survive unrelated progress but not a same-field conflict', async ({page, context}) => {
  const other = await context.newPage()
  await Promise.all([page.goto('/#/i/0/task/Hard'), other.goto('/#/i/0/task/Hard')])
  const input = page.getByRole('textbox', {name:'困难关卡'})
  await expect(input).toHaveValue('12-4')
  for (const conflict of [false, true]) {
    let release!: () => void
    const hold = new Promise<void>(resolve => { release = resolve })
    await page.route('**/api/action/0', async route => {
      await hold
      await route.continue()
    }, {times:1})
    const pending = page.waitForRequest('**/api/action/0')
    await input.fill(conflict ? '12-2' : '12-3')
    await pending
    if (conflict) await other.getByRole('textbox', {name:'困难关卡'}).fill('12-4')
    else await other.getByRole('button', {name:'立刻运行', exact:true}).click()
    await expect(other.getByText('已自动保存')).toBeVisible()
    release()
    if (!conflict) {
      await expect(page.getByText('已自动保存')).toBeVisible()
      await expect(other.getByRole('textbox', {name:'困难关卡'})).toHaveValue('12-3')
    } else {
      await expect(page.getByText(/草稿保留/)).toBeVisible()
      await expect(input).toHaveValue('12-2')
      await page.getByRole('button', {name:'放弃草稿并重载'}).click()
      await expect(input).toHaveValue('12-4')
    }
  }
  await other.close()
})

test('desktop sidebar collapse survives reload without hiding the task page or mobile menu', async ({page}) => {
  await page.goto('/#/i/0/tasks')
  const toggle = page.getByRole('button', {name:'切换侧栏', exact:true})
  const nav = page.locator('aside.sidebar')
  const search = page.getByRole('searchbox', {name:'筛选任务'})
  await toggle.click()
  for (const reload of [false, true]) {
    if (reload) await page.reload()
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await expect(nav).toBeHidden()
    // A transparent shell still passes Playwright's toBeVisible() check.
    for (const selector of ['.topbar', '.main-shell']) {
      await expect(page.locator(selector)).toHaveCSS('opacity', '1')
    }
    await search.click({timeout: 3000})
    await expect(search).toBeFocused()
  }
  await page.setViewportSize({width:390, height:844})
  await page.getByRole('button', {name:'任务菜单'}).click()
  await expect(nav).toBeInViewport()
  await page.getByRole('button', {name:'关闭导航'}).click()
  await page.setViewportSize({width:1440, height:900})
  await toggle.click({timeout:3000})
  await expect(toggle).toHaveAttribute('aria-expanded', 'true')
  await expect(nav).toBeInViewport()
})

test('AP layout keeps task settings, directory and scheduler accessible', async ({page}) => {
  await page.goto('/#/i/1/tasks')
  await expect(page.getByRole('switch', {name:'困难图开关'})).toBeEnabled()
  await preview(page, 'tasks')
  await page.getByRole('link', {name:'配置困难图', exact:true}).click()
  const search = page.getByRole('searchbox', {name:'搜索配置'})
  await expect(search).toBeVisible()
  await preview(page, 'config')
  await expect(page.getByRole('complementary', {name:'设置目录'})).toBeVisible()
  await search.fill('困难关卡')
  await expect(page.getByRole('switch', {name:'启用该功能'})).toHaveCount(0)
  await expect(page.getByRole('textbox', {name:'困难关卡'})).toBeVisible()
  await search.clear()
  await page.setViewportSize({width:1040,height:780})
  await page.getByRole('button', {name:'设置目录'}).click()
  await expect(page.getByRole('dialog', {name:'设置目录'})).toBeVisible()
  await page.keyboard.press('Escape')
  await page.setViewportSize({width:390,height:844})
  await preview(page, 'mobile-settings')
  await page.getByRole('link', {name:'← 任务管理'}).click()
  await preview(page, 'mobile-tasks')
  await expect(page.getByRole('switch', {name:'困难图开关'})).toBeVisible()
})

test('AP next run uses a seconds-preserving text input and inline run-now action', async ({page}) => {
  await page.goto('/#/i/1/task/Hard')
  const time = page.getByRole('textbox', {name:'下一次运行时间'})
  const runNow = page.getByRole('button', {name:'立刻运行', exact:true})
  await expect(time).toHaveAttribute('data-slot', 'input')
  await expect(runNow.locator('svg')).toBeVisible()
  const stamp = '2032-07-14 15:16:27'
  await time.fill(stamp)
  await time.press('Enter')
  await expect(page.getByText('已自动保存')).toBeVisible()
  await page.reload()
  await expect(time).toHaveValue(stamp)
  await preview(page, 'next-run')
  for (const width of [1440, 390, 320]) {
    await page.setViewportSize({width, height:860})
    const box = (await time.boundingBox())!
    const action = (await runNow.boundingBox())!
    expect(action.x).toBeGreaterThanOrEqual(box.x + box.width - 1)
    expect(action.x + action.width).toBeLessThanOrEqual(width)
    expect(Math.abs(action.y + action.height / 2 - box.y - box.height / 2)).toBeLessThan(3)
  }
  const request = page.waitForRequest('**/api/action/1')
  await runNow.click()
  expect((await request).postDataJSON().changes).toEqual([{path:'Hard.Scheduler.NextRun', value:''}])
  await expect(page.getByText('已自动保存')).toBeVisible()
  await page.reload()
  await expect(time).toHaveValue('2020-01-01 00:00:00')
  expect(terminalSnapshot()[1].report.state).toBe('stopped')
})

test('AP popup menus support pointer, keyboard, dark theme and the empty category', async ({page}) => {
  await page.goto('/#/i/1/task/Exercise')
  const trigger = page.getByRole('combobox', {name:'演习策略'})
  await expect(trigger).toHaveAttribute('data-slot', 'select-trigger')
  await trigger.click()
  const list = page.getByRole('listbox')
  await expect(list).toHaveAttribute('data-slot', 'select-content')
  await expect(list.locator('[data-slot="select-item-indicator"] svg')).toHaveCount(1)
  await preview(page, 'select')
  await page.keyboard.press('Escape')
  await expect(trigger).toBeFocused()
  await page.getByRole('button', {name:'切换明暗主题'}).click()
  await expect(page.locator('html')).toHaveClass(/dark/)
  // Radix closes an open menu on window resize. Observe the actual close
  // before asking the newly sized trigger to open it again.
  await trigger.press('ArrowDown')
  await expect(list).toBeVisible()
  await page.setViewportSize({width:390,height:844})
  await expect(list).toBeHidden()
  await trigger.press('ArrowDown')
  await expect(list).toBeVisible()
  await preview(page, 'select-mobile')
  await page.keyboard.press('Escape')
  await page.getByRole('link', {name:'← 任务管理'}).click()
  const category = page.getByRole('combobox', {name:'任务分类'})
  await category.click()
  await page.getByRole('option', {name:'出击', exact:true}).click()
  await expect(category).toHaveText('出击')
  await category.click()
  await preview(page, 'category')
  await page.getByRole('option', {name:'全部分类', exact:true}).click()
  await expect(category).toHaveText('全部分类')
  await page.goto('/#/i/0/overview')
  await page.getByRole('button', {name:'展开筛选'}).click()
  const level = page.getByRole('combobox', {name:'级别'})
  await level.click()
  await expect(page.getByRole('listbox')).toBeVisible()
  await page.getByRole('option', {name:'INFO', exact:true}).click()
  await expect(level).toHaveText('INFO')
})


test('AP task priority, reset, task export and scoped import use native autosave', async ({page}) => {
  await page.goto('/#/i/1/tasks')
  const priority = page.getByRole('button', {name:'优先级',exact:true})
  await priority.click()
  const dialog = page.getByRole('dialog')
  const top = dialog.getByRole('button', {name: '困难图 置顶',exact:true})
  await expect(top).toBeVisible()
  await preview(page, 'priority')
  const moved = page.waitForRequest('**/api/action/1')
  await top.click()
  const changes = (await moved).postDataJSON().changes
  expect(changes).toHaveLength(1)
  expect(changes[0].path).toBe('Alas.Optimization.TaskPriority')
  expect(changes[0].value).toMatch(/^Hard\n>/)
  await expect(dialog.getByText('已自动保存')).toBeVisible()
  await page.reload()
  await priority.click()
  await expect(top).toBeDisabled()
  await dialog.getByRole('button', {name:'恢复默认',exact:true}).click()
  await expect(dialog.getByText('已自动保存')).toBeVisible()
  await page.keyboard.press('Escape')
  const downloading = page.waitForEvent('download')
  await page.getByRole('button',{name:'导出任务配置'}).click()
  const downloaded = await downloading
  const buffer = await (await import('node:fs/promises')).readFile(await downloaded.path())
  const config = JSON.parse(buffer.toString('utf8'))
  expect(config.Alas.Emulator).toEqual({})
  expect(buffer.toString('utf8')).not.toMatch(/OnePushConfig|PackageName|Serial|token|password/i)
  config.Alas.Emulator.Serial = '127.0.0.1:5555'
  config.Alas.Error = {OnePushConfig: 'never-import-this'}
  config.Hard.Hard.HardStage = '10-4'
  await page.getByLabel('选择任务配置').setInputFiles({
    name: 'profile.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(config)),
  })
  await expect(dialog).toContainText('困难关卡')
  const saving = page.waitForRequest('**/api/action/1')
  await dialog.getByRole('button',{name:'导入 1 项'}).click()
  expect((await saving).postDataJSON().changes).toEqual([{path:'Hard.Hard.HardStage',value:'10-4'}])
  await expect(page.getByText('已自动保存')).toBeVisible()
  await page.getByRole('link',{name:'配置困难图',exact:true}).click()
  await expect(page.getByLabel('困难关卡',{exact:true})).toHaveValue('10-4')
  await page.getByRole('button',{name:'恢复默认',exact:true}).click()
  await dialog.getByRole('button',{name:'恢复 1 项'}).click()
  await expect(page.getByText('已自动保存')).toBeVisible()
  await expect(page.getByLabel('困难关卡',{exact:true})).toHaveValue('12-4')
})

test('AP filter editor autosaves text and does not lose edits on navigation', async ({page}) => {
  await page.goto('/#/i/1/task/Research')
  const field = page.getByRole('textbox', {name: '科研筛选器',exact:true})
  await expect(field).toHaveClass(/cm-content/)
  await field.fill('S7-DR-2.5 > Q-0.5 > reset')
  await expect(page.getByText('已自动保存')).toBeVisible()
  await expect(field.locator('[class*="cm-filter-"]').first()).toBeVisible()
  await preview(page, 'filter')
  await page.reload()
  await expect(field).toHaveText('S7-DR-2.5 > Q-0.5 > reset')
  await page.getByRole('button', {name:'恢复默认值 · 科研筛选器'}).click()
  await expect(page.getByText('已自动保存')).toBeVisible()
  await expect(field).toHaveText('D-2 > 0:30 > reset')
})

test('AP queue right click and run now groups never enable tasks or start scheduler', async ({page}) => {
  await page.goto('/#/i/1/overview')
  const runAll = page.getByRole('button', {name:'批量立刻运行'})
  await expect(runAll).toBeEnabled()
  await page.locator('[data-task="Dorm"]').click({button:'right'})
  const menu = page.getByRole('menu')
  await expect(menu.getByText('打开配置')).toBeVisible()
  await preview(page,'context')
  const run = page.waitForRequest('**/api/action/1')
  await menu.getByRole('menuitem', {name:'立刻运行'}).click()
  expect((await run).postDataJSON().changes).toEqual([{path:'Dorm.Scheduler.NextRun',value:''}])
  await expect(page.getByText('已自动保存')).toBeVisible()
  await runAll.click()
  await expect(page.getByRole('dialog')).toContainText('按优先级选择')
  await preview(page,'run-now')
  const request = page.waitForRequest('**/api/action/1')
  await page.getByRole('button', {name:/全部立刻运行/}).click()
  const payload = (await request).postDataJSON()
  expect(payload.action).toBe('save')
  expect(payload.changes.length).toBeGreaterThan(1)
  for(const change of payload.changes) {
    expect(change.path).toMatch(/\.Scheduler\.NextRun$/)
    expect(change.path).not.toMatch(/Restart/)
  }
  await expect(page.getByText('已自动保存')).toBeVisible()
  await expect(runAll).toHaveCount(0)
  expect(terminalSnapshot()[1].report.state).toBe('stopped')
})

test('dashboard preferences persist independently of the native config', async ({page}) => {
  await page.goto('/#/i/0/overview')
  const requests: string[] = []
  page.on('request', request => { if (request.method() === 'POST') requests.push(request.url()) })
  await page.getByRole('button', {name:'界面设置'}).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('switch', {name:'心智魔方'}).click()
  await dialog.getByRole('switch', {name:'紧凑布局'}).click()
  await dialog.getByRole('switch', {name:'按状态分组显示任务计划'}).click()
  await dialog.getByRole('combobox', {name:'界面字体'}).click()
  await page.getByRole('option',{name:'系统字体'}).click()
  await preview(page,'preferences')
  await page.reload()
  await expect(page.locator('.resource-card')).toHaveCount(5)
  await expect(page.locator('.resource-card').last()).toContainText('心智魔方')
  await expect(page.locator('html')).toHaveAttribute('data-alas-font','system')
  await expect(page.locator('html')).toHaveAttribute('data-density','compact')
  await expect(page.locator('.queue-group-label').first()).toBeVisible()
  expect(requests).toHaveLength(0)
})
