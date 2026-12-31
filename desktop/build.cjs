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
run(process.execPath, require.resolve('electron-builder/cli.js'), '--win', 'nsis', '--x64',
  '--publish', 'never', '--config.extraMetadata.version=' + version, '--config.directories.output=release/' + version)
const read = name => fs.readFileSync(path.join(release, name))
const feed = yaml.load(read('latest.yml'))
if (feed.version !== version || feed.files.length !== 1 || feed.files[0].url !== exe ||
    feed.files[0].sha512 !== createHash('sha512').update(read(exe)).digest('base64')) {
  throw new Error('Update metadata does not match this installer')
}
const hashes = [exe, exe + '.blockmap', 'latest.yml'].map(name =>
  createHash('sha256').update(read(name)).digest('hex') + '  ' + name + '\n')
fs.writeFileSync(path.join(release, 'SHA256SUMS'), hashes.join(''))
