const fs = require('node:fs')
const path = require('node:path')
const { createHash, randomUUID } = require('node:crypto')
const { spawn } = require('node:child_process')
const { once } = require('node:events')
const { createInterface } = require('node:readline')

function metadata(info) {
  if (!/^(0|[1-9]\d*)(\.(0|[1-9]\d*)){2}$/.test(info.version)) throw new Error('免安装版本号无效')
  const file = info.portable
  if (!file || file.url !== 'ALAS-Headless-' + info.version + '-x64-portable.zip' ||
      !Number.isSafeInteger(file.size) || file.size <= 0 || file.size > 2 ** 31 ||
      !/^[A-Za-z0-9+/]{86}==$/.test(file.sha512)) throw new Error('免安装版更新清单不完整')
  return file
}

async function verifiedDownload(response, file, dest, progress) {
  if (!response.ok || !response.body) throw new Error('无法下载免安装更新')
  const digest = createHash('sha512')
  const tmp = dest + '.' + randomUUID() + '.part'
  const handle = await fs.promises.open(tmp, 'wx')
  let size = 0
  try {
    try {
      for await (const chunk of response.body) {
        size += chunk.length
        if (size > file.size) throw new Error('免安装更新包超过预期大小')
        digest.update(chunk)
        await handle.writeFile(chunk)
        progress(100 * size / file.size)
      }
      if (size !== file.size || digest.digest('base64') !== file.sha512) throw new Error('免安装更新包校验失败')
      await handle.sync()
    } finally {
      await handle.close()
    }
    await fs.promises.rename(tmp, dest)
  } finally {
    await fs.promises.rm(tmp, { force: true })
  }
}

class Portable {
  constructor(root, cache, home) {
    this.root = root
    this.cache = cache
    this.home = home
  }

  async download(info, progress) {
    const file = metadata(info)
    const url = 'https://github.com/helenananaa/AzurLaneAutoScript-Headless/releases/download/v' + info.version + '/' + file.url
    await fs.promises.mkdir(this.cache, { recursive: true })
    const dest = path.join(this.cache, file.url)
    const response = await require('electron').net.fetch(url, { signal: AbortSignal.timeout(30 * 60 * 1000) })
    await verifiedDownload(response, file, dest, progress)
    this.ready = { dest, file, version: info.version }
  }

  async prepare(version, restart) {
    if (this.ready?.version !== version) throw new Error('免安装更新版本不匹配')
    const child = spawn(path.join(this.home, 'runtime/worker/python.exe'), [
      '-I', '-S', '-B', '-X', 'utf8', path.join(this.root, 'resources/controller/scripts/python/portable_update.py'),
      this.root, this.ready.dest, this.ready.file.sha512, version, String(process.pid), restart ? '1' : '0',
    // On Windows a child in Node's kill-on-close job would die while it
    // waits for this parent to release the executable and the app directory.
    ], { cwd: this.cache, detached: true, windowsHide: true, stdio: ['pipe', 'pipe', 'ignore'] })
    child.stdin.on('error', () => {})
    const lines = createInterface({ input: child.stdout })
    const abort = new AbortController()
    const timer = setTimeout(() => abort.abort(), 240000)
    try {
      const [line] = await Promise.race([once(lines, 'line', { signal: abort.signal }),
        once(child, 'close', { signal: abort.signal })])
      if (line !== 'READY') throw new Error('无法准备免安装更新，请检查目录权限、磁盘空间和额外文件。')
    } catch (err) {
      child.stdin.end()
      throw err
    } finally {
      clearTimeout(timer)
      abort.abort()
      lines.close()
    }
    return commit => {
      child.stdin.end(commit ? 'install\n' : 'cancel\n')
      child.unref()
      child.stdout.destroy()
    }
  }
}
module.exports = { Portable, metadata, verifiedDownload }
