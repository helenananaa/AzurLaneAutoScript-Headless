// Test-only loopback provider. The shipped application only uses app-update.yml.
const { app } = require('electron')
const { NsisUpdater } = require('electron-updater')
const { createServer } = require('node:http')
const { once } = require('node:events')
const fs = require('node:fs')
const path = require('node:path')
const assert = require('node:assert/strict')
const yaml = require('js-yaml')
const { updates } = require('../updates.cjs')

const release = path.resolve(__dirname, '../release', process.env.ALAS_DESKTOP_VERSION || require('../package.json').version)
const metadata = yaml.load(fs.readFileSync(path.join(release, 'latest.yml')))
const source = path.join(release, metadata.files[0].url)
const tmp = app.getPath('temp')
app.setPath('userData', tmp)
let corrupt = true
const server = createServer((req, res) => {
  const url = new URL(req.url, 'http://127.0.0.1')
  if (url.pathname === '/latest.yml') return res.end(yaml.dump({ ...metadata, version: '1234.0.0' }))
  if (url.pathname !== '/' + metadata.files[0].url) return res.writeHead(404).end()
  if (corrupt) return res.end('bad file')
  res.setHeader('Content-Length', fs.statSync(source).size)
  fs.createReadStream(source).pipe(res)
})

async function run() {
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  const config = yaml.load(fs.readFileSync(path.join(release, 'win-unpacked/resources/app-update.yml')))
  const file = path.join(tmp, 'test-update.yml')
  fs.writeFileSync(file, yaml.dump({
    provider: 'generic', url: 'http://127.0.0.1:' + server.address().port,
    updaterCacheDirName: 'test-update-cache', publisherName: config.publisherName,
  }))
  const updater = new NsisUpdater()
  updater.forceDevUpdateConfig = true
  updater.disableDifferentialDownload = true
  updater.updateConfigPath = file
  updater.logger = null
  let state, error
  updater.on('error', err => { error = err })
  const check = updates(updater, next => { state = next }, () => {})
  await check()
  assert.match(String(error), /checksum|sha512/i)
  assert.ok(!state.ready)
  corrupt = false
  await check()
  assert.equal(state.ready, '1234.0.0', String(error))
  assert.equal(fs.statSync(updater.installerPath).size, fs.statSync(source).size)
  console.log('NSIS update passed: corrupt file rejected, real installer downloaded and verified')
}

app.whenReady().then(run).then(() => app.exit(0), err => { console.error(err); app.exit(1) })
