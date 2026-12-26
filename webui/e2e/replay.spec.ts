import { test, expect, type Page } from '@playwright/test'
import { join } from 'node:path'

async function capture(page: Page, name: string) {
  const dir = process.env.ALAS_PREVIEW
  if (!dir) return
  await page.evaluate(() => document.fonts.ready)
  await page.screenshot({path: join(dir, 'ALAS-WebUI-' + name + '.png')})
}

test('retained observations reach WebSocket, history and the correct instance only', async ({page}) => {
  await page.goto('/')
  await page.getByRole('tab', {name:'游戏状态'}).click()
  const panel = page.locator('.game-facts')
  await expect(panel).toContainText('持续更新')
  await expect(panel).toContainText('观测到 4 项')
  await expect(panel).toContainText('科研')
  await expect(panel).toContainText(/00:54:\d\d/)
  const cards = page.locator('.resource-grid')
  for (const metric of ['14,115','12,307','3,470']) await expect(cards).toContainText(metric)
  const generation = panel.locator('dl > div').filter({hasText:'状态序号'}).locator('dd')
  const before = await generation.innerText()
  await expect(generation).not.toHaveText(before)
  await capture(page,'replay')
  await page.setViewportSize({width:390,height:844})
  await expect(panel).toContainText('观测到 4 项')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true)
  await capture(page,'replay-phone')
  await page.setViewportSize({width:1440,height:900})
  await page.getByRole('tab',{name:'运行统计'}).click()
  const stats = page.locator('.stats-list')
  await expect(panel).toContainText('23.7 秒')
  await expect(stats.locator('div').nth(1)).toContainText('16.5s')
  await stats.getByRole('button',{name:'已返回'}).click()
  await expect(stats.locator('div').nth(1)).toContainText('委托')
  await capture(page,'statistics')
  await page.getByRole('tab', {name:'游戏状态'}).click()
  await page.getByRole('button',{name:'请求停止'}).click()
  await page.getByRole('dialog').getByRole('button',{name:'确认请求停止'}).click()
  await expect(panel).toContainText('上次观测')
  await expect(cards).toContainText('上次')
  await expect(panel).not.toContainText(/00:54:\d\d/)
  await page.getByRole('link',{name:'空白实例',exact:true}).click()
  await page.getByRole('tab',{name:'游戏状态'}).click()
  await expect(panel).toContainText('暂无数据')
  await expect(cards).not.toContainText('14,115')
})
