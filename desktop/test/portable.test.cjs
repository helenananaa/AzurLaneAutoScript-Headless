const { test } = require('node:test')
const assert = require('node:assert/strict')
const { createHash } = require('node:crypto')
const { EventEmitter } = require('node:events')
const path = require('node:path')
const os = require('node:os')
const fs = require('node:fs')
const { metadata, verifiedDownload } = require('../portable.cjs')
const { updates } = require('../updates.cjs')

const data = Buffer.from('portable')
const file = {
  url: 'ALAS-Headless-1.2.3-x64-portable.zip', size: data.length,
  sha512: createHash('sha512').update(data).digest('base64'),
}
const info = { version: '1.2.3', portable: file }

test('portable releases use a version-bound artifact, never the NSIS download', async () => {
  assert.equal(metadata(info), file)
  for (const override of [{ url: '../bin.zip' }, { size: -1 }, { sha512: 'truncated' }]) {
    assert.throws(() => metadata({ ...info, portable: { ...file, ...override } }))
  }
  const updater = new EventEmitter()
  const states = []
  const portable = { async download(update, progress) { assert.equal(update, info); progress(50) } }
  updater.checkForUpdates = async () => ({ isUpdateAvailable: true, updateInfo: info })
  const check = updates(updater, state => states.push(state), () => {}, portable)
  assert.equal(updater.autoDownload, false)
  await check()
  assert.equal(states.at(-1).ready, '1.2.3')
})

test('partial and corrupt portable downloads cannot replace a known-good file', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'alas-download-'))
  const dest = path.join(dir, file.url)
  try {
    await verifiedDownload(new Response(data), file, dest, () => {})
    for (const bad of [Buffer.from('corrupt!'), data.subarray(1), Buffer.concat([data, data])]) {
      await assert.rejects(verifiedDownload(new Response(bad), file, dest, () => {}))
      assert.deepEqual(fs.readdirSync(dir), [file.url])
      assert.deepEqual(fs.readFileSync(dest), data)
    }
  } finally {
    fs.rmSync(dir, { recursive: true, force: true })
  }
})
