const { execFileSync } = require('node:child_process')
const { createHash } = require('node:crypto')
const fs = require('node:fs')
const path = require('node:path')
const yaml = require('js-yaml')
const pkg = require('./package.json')
const version = process.env.ALAS_DESKTOP_VERSION || pkg.version
if (!/^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$/.test(version)) throw new Error('Expected a stable X.Y.Z version')
if (process.platform !== 'win32' || process.arch !== 'x64') throw new Error('Use Windows x64')
const exe = 'ALAS-Headless-' + version + '-x64.exe'
const release = path.join(__dirname, 'release', version)
function run(command, ...args) {
  execFileSync(command, args, { cwd: __dirname, stdio: 'inherit' })
}

run(process.execPath, process.env.npm_execpath, '--prefix', '../webui', 'run', 'build')
run('python', '-B', '../scripts/python/build_desktop.py')
const host = path.join(__dirname, 'stage/host/python.exe')
run(host, '-I', '-X', 'utf8', '-B', '../scripts/python/build_desktop_components.py')
run(process.execPath, require.resolve('electron-builder/cli.js'), '--win', 'nsis', '--x64',
  '--publish', 'never', '--config.extraMetadata.version=' + version, '--config.directories.output=release/' + version)
const read = name => fs.readFileSync(path.join(release, name))
const feed = yaml.load(read('latest.yml'))
if (feed.version !== version || feed.files.length !== 1 || feed.files[0].url !== exe ||
    feed.files[0].sha512 !== createHash('sha512').update(read(exe)).digest('base64')) {
  throw new Error('Update metadata does not match this installer')
}
run(host, '-I', '-X', 'utf8', '-B', '../scripts/python/build_desktop_components.py', '--export')

const portable = 'ALAS-Headless-' + version + '-x64-portable.zip'
feed.portable = {
  url: portable,
  size: fs.statSync(path.join(release, portable)).size,
  sha512: createHash('sha512').update(read(portable)).digest('base64'),
}
fs.writeFileSync(path.join(release, 'latest.yml'), yaml.dump(feed, { lineWidth: -1 }))
const sums = read('SHA256SUMS').toString('ascii').replace(/^[a-f0-9]{64}  latest\.yml$/m,
  createHash('sha256').update(read('latest.yml')).digest('hex') + '  latest.yml')
fs.writeFileSync(path.join(release, 'SHA256SUMS'), sums)
