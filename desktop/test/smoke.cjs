const { execFileSync } = require('node:child_process')
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const assert = require('node:assert/strict')
const yaml = require('js-yaml')

const release = path.resolve(__dirname, '../release', process.env.ALAS_DESKTOP_VERSION || require('../package.json').version)
const unpacked = path.join(release, 'win-unpacked')
const config = yaml.load(fs.readFileSync(path.join(unpacked, 'resources/app-update.yml')))
assert.equal(config.provider, 'github')
assert.equal(config.owner + '/' + config.repo, 'helenananaa/AzurLaneAutoScript-Headless')
const version = yaml.load(fs.readFileSync(path.join(release, 'latest.yml'))).version
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'alas-desktop-test-'))
const env = { ...process.env, TMP: tmp, TEMP: tmp, TMPDIR: tmp, LOCALAPPDATA: tmp, APPDATA: tmp }
delete env.ELECTRON_RUN_AS_NODE
try {
  // META combat reads this file relative to the unpacked controller. A
  // workspace-only import would not catch a missing packaged selector set.
  const combat = 'integration/alas/combat-observer-manifest.json'
  const packaged = fs.readFileSync(path.join(unpacked, 'resources/controller', combat))
  assert.deepEqual(packaged, fs.readFileSync(path.resolve(__dirname, '../..', combat)))
  const selectors = new Set(JSON.parse(packaged.toString('utf8')).resources.map(row => row.resource_name))
  assert.ok(selectors.has('PAUSE') && selectors.has('GET_ITEMS_1'), 'Missing packaged combat selectors')
  console.log('Packaged combat manifest verified')
  // Use a real frozen projection and only the shipped Python standard library.
  // Importing the worker adapter here would require ALAS and NumPy.
  const controller = path.join(unpacked, 'resources/controller')
  const fixture = path.resolve(__dirname, '../../tests/fixtures/research-award-after-claim-r143.json')
  execFileSync(path.join(controller, 'host/python.exe'), ['-IBS', '-c', `
import hashlib, json, sys
sys.path.insert(0, sys.argv[1])
from alas_headless.recovery_replay import replay_history
with open(sys.argv[2], encoding="utf8") as source:
    data = json.load(source)
state = {key: data[key] for key in ("snapshot", "buttons")}
digest = hashlib.sha256(json.dumps(state, separators=(",", ":"), sort_keys=True).encode()).hexdigest()
sample = dict(state=state, sha256=digest, generation=state["snapshot"]["generation"],
              scene=state["snapshot"]["scene_handle"], pages=["research"])
assert replay_history(sample) == ["research"]
assert "alas_headless.adapter" not in sys.modules
`, path.join(controller, 'python'), fixture], {env, windowsHide: true, timeout: 20000})
  console.log('Offline recovery replay verified in the packaged host')
  const out = execFileSync(path.join(unpacked, 'ALAS Headless.exe'), ['--smoke-test'], {
    env, encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'], windowsHide: true, timeout: 300000,
  })
  assert.ok(out.includes('ALAS_DESKTOP_SMOKE_OK ' + version), out)
  console.log(out.trim())
  execFileSync(require('electron'), [path.join(__dirname, 'update-feed.cjs')], {
    env, stdio: 'inherit', windowsHide: true, timeout: 240000,
  })
} finally {
  fs.rmSync(tmp, { recursive: true, maxRetries: 6, retryDelay: 300 })
}
