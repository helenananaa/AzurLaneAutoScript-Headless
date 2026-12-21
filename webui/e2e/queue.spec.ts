import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import { join } from 'node:path'

test('one busy slot, browser pauses a waiter and Textual admits it again', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', (err) => errors.push(err.message))
  await page.goto('/')
  await expect(page.getByText('演示模式')).toBeVisible()
  const capacity = page.getByLabel('节点容量')
  await expect(capacity).toContainText('槽位 1/1')
  await page.getByRole('link', { name: 'B', exact: true }).click()
  await expect(capacity).toContainText('排队第 1 位')
  if (process.env.ALAS_PREVIEW) {
    await page.screenshot({ path: join(process.env.ALAS_PREVIEW, 'ALAS-Queue.png') })
  }
  await page.getByRole('button', { name: '暂停托管' }).click()
  await page.getByRole('button', { name: '确认暂停托管' }).click()
  await expect(page.getByRole('button', { name: '加入队列' })).toBeEnabled()
  await page.getByRole('button', { name: '关闭消息' }).click()
  execFileSync(process.env.ALAS_TEST_PYTHON!, ['-B', 'e2e/terminal.py'], { timeout: 15000 })
  await expect(page.getByRole('button', { name: '暂停托管' })).toBeEnabled()
  await expect(capacity).toContainText('排队第')
  await expect(capacity).toContainText('槽位 1/1')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: '展开任务计划', exact: false }).click()
  await expect(capacity).toBeVisible()
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy()
  if (process.env.ALAS_PREVIEW) {
    await page.screenshot({ path: join(process.env.ALAS_PREVIEW, 'ALAS-Queue-mobile.png') })
  }
  expect(errors).toEqual([])
})
