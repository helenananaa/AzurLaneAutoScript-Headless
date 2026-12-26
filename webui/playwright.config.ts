import { defineConfig } from '@playwright/test'

const port = process.env.ALAS_TEST_PORT
if (!port || !process.env.ALAS_RESULTS) throw Error('Run python webui/e2e/run.py to start an isolated demo')
export default defineConfig({
  testDir: 'e2e',
  testMatch: process.env.ALAS_TEST_PAIRED ? 'paired.spec.ts' : process.env.ALAS_TEST_SETUP ? 'setup.spec.ts' :
    process.env.ALAS_TEST_NATIVE ? 'native.spec.ts' :
    process.env.ALAS_TEST_REPLAY ? 'replay.spec.ts' : 'console.spec.ts',
  workers: 1,
  outputDir: process.env.ALAS_RESULTS,
  reporter: 'list',
  timeout: 30000,
  expect: { timeout: 6000 },
  use: {
    baseURL: 'http://127.0.0.1:' + port,
    locale: 'zh-CN',
    timezoneId: 'Asia/Shanghai',
    channel: process.env.ALAS_BROWSER || (process.platform === 'win32' ? 'chrome' : undefined),
    viewport: { width: 1440, height: 900 },
    reducedMotion: 'reduce',
    colorScheme: 'light',
  },
})
