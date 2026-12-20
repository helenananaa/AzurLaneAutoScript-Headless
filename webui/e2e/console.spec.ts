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
  await expect(page.getByRole('heading', { name: '困难图', level: 2 })).toBeVisible()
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

test('Web and Textual see the same scheduler and confirmed settings', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('button', { name: '请求停止' })).toBeEnabled()
  expect(terminalSnapshot()[0].report.state).toBe('running')
  await page.getByRole('button', { name: '请求停止' }).click()
  await page.getByRole('button', { name: '取消' }).click()
  expect(terminalSnapshot()[0].report.state).toBe('running')
  execFileSync(python, ['-B', 'e2e/terminal.py'], { timeout: 12000 })
  await expect(page.getByRole('button', { name: '启动日用' })).toBeEnabled()
  await page.getByRole('button', { name: '启动日用' }).click()
  await page.getByRole('button', { name: '确认启动日用' }).click()
  await expect(page.getByRole('button', { name: '请求停止' })).toBeEnabled()
  expect(terminalSnapshot()[0].report.state).toBe('running')
  await page.getByRole('link', { name: '验证', exact: true }).click()
  await page.getByRole('searchbox', { name: '搜索任务' }).fill('hard')
  await page.getByRole('link', { name: '困难图', exact: true }).click()
  const toggle = page.getByRole('switch', { name: '启用该功能' })
  await expect(toggle).toBeChecked()
  await toggle.click()
  await page.getByRole('link', { name: '运行总览' }).click()
  await page.getByRole('button', { name: '继续编辑' }).click()
  await expect(toggle).not.toBeChecked()
  await page.getByRole('button', { name: /保存/ }).click()
  await expect(page.getByRole('dialog')).toContainText('Hard.Scheduler.Enable')
  await page.getByRole('button', { name: '确认保存配置' }).click()
  await expect(page.getByRole('status').filter({ hasText: '已应用' })).toBeVisible()
  await expect(toggle).not.toBeChecked()
  expect(terminalSnapshot()[1].tasks.find((t: { name: string }) => t.name === 'Hard').enabled).toBeFalsy()
  await page.reload()
  await expect(toggle).not.toBeChecked()
  await expect(page.getByRole('button', { name: /保存/ })).toBeDisabled()
  await preview(page, 'settings')
})

test('concurrent Web edits preserve a stale draft, never silently overwrite', async ({ page, context }) => {
  const other = await context.newPage()
  const route = '/#/i/1/task/Exercise'
  await Promise.all([page.goto(route), other.goto(route)])
  for (const tab of [page, other]) {
    await tab.getByRole('combobox', { name: '演习策略' }).selectOption({ label: '周六零点' })
    await expect(tab.getByRole('button', { name: /保存/ })).toBeEnabled()
  }
  await page.getByRole('button', { name: /保存/ }).click()
  await page.getByRole('button', { name: '确认保存配置' }).click()
  await expect(other.getByText(/草稿保留/)).toBeVisible()
  await expect(other.getByRole('button', { name: /保存/ })).toBeDisabled()
  await other.getByRole('button', { name: '放弃草稿并重载' }).click()
  await expect(other.getByRole('combobox', { name: '演习策略' })).toHaveValue('"sat0"')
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
  await expect(page.getByText('持久配置')).toBeVisible()
  const rail = page.locator('.instance-page-rail-wrap')
  const before = (await rail.boundingBox())!.width
  await page.locator('.modern-rail-resize-handle').press('ArrowRight')
  await expect.poll(async () => (await rail.boundingBox())!.width).toBeGreaterThan(before)
  await page.getByRole('button', { name: '切换调度栏位置' }).click()
  await expect(page.locator('.instance-page-grid')).toHaveAttribute('data-scheduler-position', 'right')
  await page.getByRole('link', { name: '运行记录' }).click()
  await expect(page.locator('.history-list')).toContainText('委托')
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
  await expect(page.getByRole('button', { name: '请求停止' })).toBeEnabled()
  await page.getByRole('button', { name: '请求停止' }).click()
  disconnect()
  await expect(page.getByRole('dialog')).toContainText('当前会话或配置已变化')
  await expect(page.getByRole('button', { name: '确认请求停止' })).toBeDisabled()
  await page.getByRole('button', { name: '取消' }).click()
  await expect.poll(() => attempts, { timeout: 9000 }).toBeGreaterThan(1)
  await expect(page.getByRole('button', { name: '请求停止' })).toBeEnabled()
  expect(terminalSnapshot()[0].report.state).toBe('running')
})

test('readonly task state and instance changes cannot cross profiles', async ({ page }) => {
  await page.goto('/#/i/0/task/Hard')
  await expect(page.getByText('只读', { exact: true })).toBeVisible()
  await expect(page.getByRole('switch')).toHaveCount(0)
  await page.getByRole('link', { name: '验证', exact: true }).click()
  await expect(page.getByRole('switch')).toBeEnabled()
  await page.getByRole('link', { name: '日用', exact: true }).click()
  await expect(page.getByRole('switch')).toHaveCount(0)
  await page.getByRole('link', { name: '运行总览' }).click()
  await expect(page.getByText('困难图 · 进入 12-4', { exact: false })).toBeVisible()
  await page.getByRole('link', { name: '验证', exact: true }).click()
  await expect(page.getByText('困难图 · 进入 12-4', { exact: false })).toHaveCount(0)
})
