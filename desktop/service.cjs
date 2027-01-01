const { spawn } = require('node:child_process')
const { once } = require('node:events')
const { join } = require('node:path')
const { createInterface } = require('node:readline')
const { setTimeout: sleep } = require('node:timers/promises')

function isConsole(data) {
  return data?.version === 1 && data.mode === 'control' && data.standalone === true &&
    data.profileView === 1 && !data.linux && Array.isArray(data.labels) && typeof data.session === 'string'
}

async function probe(origin) {
  let response
  try {
    response = await fetch(origin + '/api/bootstrap', {
      headers: { 'X-ALAS-Client': '1' }, redirect: 'error', signal: AbortSignal.timeout(5000),
    })
  } catch (err) {
    if (err.cause?.code === 'ECONNREFUSED') return null
    throw new Error('本机控制服务没有响应，请检查端口占用。')
  }
  const data = response.ok && await response.json().catch(() => null)
  if (!isConsole(data)) throw new Error('端口已被其他程序或旧版控制台占用，请关闭后重试。')
  return data
}

class Controller {
  constructor(root, port, unexpectedExit) {
    this.root = root
    this.port = port
    this.origin = 'http://127.0.0.1:' + port
    this.unexpectedExit = unexpectedExit
  }

  async start() {
    let info = await probe(this.origin)
    if (info) {
      if (process.env.ALAS_HOME) throw new Error('指定了独立实例库，无法复用已经运行的服务。')
      this.external = true
    } else {
      const env = { ...process.env, PYTHONUTF8: '1', PYTHONNOUSERSITE: '1' }
      for (const name of ['ALAS_NODE_FILE', 'PYTHONHOME', 'PYTHONPATH']) delete env[name]
      const child = this.child = spawn(join(this.root, 'host/python.exe'), [
        '-I', '-X', 'utf8', '-Bu', 'scripts/python/run_alas_webui.py',
        '--control', '--desktop', '--port', String(this.port),
      ], { cwd: this.root, env, windowsHide: true, stdio: 'pipe' })
      child.on('error', err => { this.failure = err.message })
      child.stdin.on('error', () => {}) // close handles broken pipes
      child.stderr.setEncoding('utf8').on('data', data => { this.tail = ((this.tail || '') + data).slice(-800) })
      createInterface({ input: child.stdout }).on('line', line => {
        if (line === 'ALAS_DESKTOP_READY') this.ready = true
        if (line === 'ALAS_DESKTOP_BUSY') child.emit('busy')
      })
      child.once('close', code => {
        this.closed = true
        this.failure ||= this.tail || '控制服务退出，退出码 ' + code
        if (this.started && !this.stopping) this.unexpectedExit()
      })
      const deadline = Date.now() + 240000
      while (!info) {
        if (this.closed || this.failure) throw new Error(this.failure)
        if (Date.now() > deadline) throw new Error('本机控制服务启动超时。')
        if (this.ready) info = await probe(this.origin)
        if (!info) await sleep(150)
      }
      this.started = true
    }
    return this.origin + (info.labels.length ? '/#/i/0/overview' : '/#/setup')
  }

  async stop() {
    if (!this.child || this.closed) return true
    this.stopping = true
    const controller = new AbortController()
    const options = { signal: controller.signal }
    try {
      const result = Promise.race([
        once(this.child, 'busy', options).then(() => false),
        once(this.child, 'close', options).then(([code]) => {
          if (code !== 0) throw new Error(this.failure)
          return true
        }),
        sleep(30000, false, options).then(() => { throw new Error('控制服务尚未退出，请检查任务状态。') }),
      ])
      this.child.stdin.write('stop\n')
      return await result
    } finally {
      controller.abort()
      this.stopping = false
    }
  }
}
module.exports = { Controller, isConsole }
