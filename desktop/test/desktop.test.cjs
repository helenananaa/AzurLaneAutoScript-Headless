const { test } = require('node:test')
const assert = require('node:assert/strict')
const { EventEmitter } = require('node:events')
const { Controller, isConsole } = require('../service.cjs')
const { updates } = require('../updates.cjs')

test('only a standalone, local control console can be reused', () => {
  const control = { version: 1, mode: 'control', standalone: true, labels: [], profileView: 1, session: 'test' }
  assert.equal(isConsole(control), true)
  for (const change of [{ mode: 'demo' }, { mode: 'readonly' }, { linux: true },
    { version: 2 }, { standalone: false }, { profileView: undefined }, { session: undefined }]) {
    assert.equal(isConsole({ ...control, ...change }), false)
  }
})

test('busy exit is refused and a later retry waits for normal process exit', async () => {
  const controller = new Controller('', 25551)
  const child = controller.child = new EventEmitter()
  child.stdin = { write: command => {
    assert.equal(command, 'stop\n')
    child.emit('busy')
  } }
  assert.equal(await controller.stop(), false)
  child.stdin.write = () => setImmediate(() => child.emit('close', 0))
  assert.equal(await controller.stop(), true)
  assert.equal(child.listenerCount('busy'), 0)
})

test('updates only download stable builds and never install on normal quit', async () => {
  const updater = new EventEmitter()
  const states = [], messages = []
  const check = updates(updater, state => states.push(state), message => messages.push(message))
  assert.equal(updater.autoInstallOnAppQuit, false)
  assert.equal(updater.allowPrerelease, false)
  assert.equal(updater.allowDowngrade, false)
  assert.equal(updater.autoDownload, true)
  let requests = 0
  updater.checkForUpdates = async () => {
    requests++
    updater.emit('update-available', { version: '1.2.3' })
    updater.emit('download-progress', { percent: 24.5 })
    return { downloadPromise: Promise.resolve() }
  }
  await check()
  assert.match(states.at(-1).label, /24%/)
  await check()
  assert.equal(requests, 1)
  updater.emit('update-downloaded', { version: '1.2.3' })
  await check()
  assert.equal(requests, 1)
  assert.equal(states.at(-1).ready, '1.2.3')
  assert.equal(messages.length, 1)
})

test('background failures are quiet and manual retry gives feedback', async () => {
  const updater = new EventEmitter()
  const messages = []
  const check = updates(updater, () => {}, message => messages.push(message))
  updater.checkForUpdates = async () => { throw new Error('offline') }
  await check()
  assert.deepEqual(messages, [])
  await check(true)
  assert.deepEqual(messages, ['更新失败'])
  updater.checkForUpdates = async () => {
    updater.emit('update-not-available')
    return {}
  }
  await check(true)
  assert.equal(messages.at(-1), '已是最新版本')
})
