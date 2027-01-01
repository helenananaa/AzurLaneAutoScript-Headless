const { app, BrowserWindow, dialog, Menu, Tray, shell, ipcMain } = require('electron')
const { readFileSync, existsSync } = require('node:fs')
const { join, dirname } = require('node:path')
const { Controller } = require('./service.cjs')
const { updates } = require('./updates.cjs')

const smoke = process.argv.includes('--smoke-test')
const root = join(process.resourcesPath, 'controller')
const icon = join(root, 'webui/dist/favicon.ico')
let window, tray, service, updater, check, quitting = false, stopping = false
let state = { label: '检查更新…' }
let popup, portable

function show() {
  if (!window || window.isDestroyed()) return
  if (window.isMinimized()) window.restore()
  window.show()
  window.focus()
}

function message(message, detail = '') {
  if (smoke) return
  if (!window?.isVisible() && tray) {
    tray.displayBalloon({ title: message, content: detail || 'ALAS Headless' })
  } else {
    dialog.showMessageBox({ title: 'ALAS Headless', message, detail })
  }
}

function fatal(err) {
  if (smoke) console.error(err)
  else dialog.showErrorBox('ALAS Headless', err.message)
  app.exit(1)
}

async function exit(install = false) {
  if (stopping || quitting) return
  stopping = true
  try {
    if (install) {
      if (!state.ready) return
      if (service.external) {
        message('请先关闭独立启动的 Web 服务，然后重新打开桌面版安装更新。')
        return
      }
      const result = await dialog.showMessageBox({
        message: '安装 ALAS Headless ' + state.ready + ' 并重启？',
        detail: '将先检查所有本机模板和主机操作。忙碌时会保留当前版本继续运行。',
        buttons: ['安装并重启', '稍后'], defaultId: 1, cancelId: 1,
      })
      if (result.response !== 0) return
    }
    if (!await service.stop()) {
      if (!install) window.hide()
      message('任务仍在运行或状态待确认', '控制台已保留，请在任务、登录和主机操作结束后再试。')
      return
    }
    // Only this branch has successfully stopped our controller, including
    // every background template and host operation. Never update a shared UI.
    quitting = true
    if (!state.ready || service.external) return app.quit()
    if (portable) {
      const commit = await portable.prepare(state.ready, install)
      commit(true)
      app.quit()
    } else {
      updater.once('error', err => fatal(new Error('更新安装失败，请重新打开桌面版。\n' + err.message)))
      updater.quitAndInstall(true, install)
    }
  } catch (err) {
    if (service.closed) return fatal(err)
    message('无法安全退出', err.message)
  } finally {
    stopping = false
  }
}

function menus(next) {
  state = next
  const info = [
    { label: 'ALAS Headless ' + app.getVersion() + (service.external ? ' · 复用本机 Web 服务' : ''), enabled: false },
    { label: state.label, enabled: !state.checking, click: () => state.ready ? exit(true) : check(true) },
  ]
  const quit = { label: '退出', click: () => exit() }
  tray?.setContextMenu(Menu.buildFromTemplate([
    { label: '打开控制台', click: show }, ...info, { type: 'separator' }, quit,
  ]))
  window.webContents.send('desktop:update', !!state.ready)
  popup = Menu.buildFromTemplate([
    ...info, { type: 'separator' },
    { label: '编辑', submenu: [{ role: 'undo' }, { role: 'redo' }, { role: 'cut' }, { role: 'copy' },
      { role: 'paste' }, { role: 'selectAll' }] },
    { label: '视图', submenu: [{ role: 'reload' }, { role: 'resetZoom' }, { role: 'zoomIn' },
      { role: 'zoomOut' }, { role: 'togglefullscreen' }] },
    { type: 'separator' }, quit,
  ])
}

function titlebar(win) {
  const page = win.webContents
  const css = readFileSync(join(__dirname, 'titlebar.css'), 'utf8')
  const trusted = event => event.sender === page && event.senderFrame === page.mainFrame &&
    new URL(page.getURL()).origin === service.origin
  page.on('dom-ready', () => {
    page.insertCSS(css).catch(err => { if (!win.isDestroyed()) console.error(err.message) })
    page.send('desktop:update', !!state.ready)
  })
  ipcMain.on('desktop:menu', event => {
    if (trusted(event)) popup?.popup({ window: win })
  })
  ipcMain.on('desktop:theme', (event, dark) => {
    if (trusted(event)) win.setTitleBarOverlay({ symbolColor: dark ? '#e2e6ee' : '#343941' })
  })
  page.on('before-input-event', (event, input) => {
    if (input.type !== 'keyDown' || input.isComposing) return
    const key = input.key.toLowerCase()
    if (key === 'f11') win.setFullScreen(!win.isFullScreen())
    else if (input.alt && key === 'm') popup?.popup({ window: win })
    else if (key === 'f5' || (input.control && key === 'r')) page.reload()
    else if (input.control && ['0', '-', '=', '+'].includes(key)) {
      const delta = key === '-' ? -1 : 1
      page.setZoomLevel(key === '0' ? 0 : Math.max(-2, Math.min(3, page.getZoomLevel() + delta)))
    } else return
    event.preventDefault()
  })
}

async function launch() {
  let port = 25551
  if (smoke) {
    const listener = require('node:net').createServer()
    await new Promise(resolve => listener.listen(0, '127.0.0.1', resolve))
    port = listener.address().port
    await new Promise(resolve => listener.close(resolve))
  }
  service = new Controller(root, port, () => fatal(new Error('本机控制服务已退出，请重新启动桌面版。')))
  Menu.setApplicationMenu(null)
  let loading
  if (!smoke) {
    loading = new BrowserWindow({ width: 398, height: 166, frame: false, resizable: false, icon,
      show: false, backgroundColor: '#f6f8fc', webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false } })
    await loading.loadFile(join(__dirname, 'starting.html'))
    loading.showInactive()
  }
  const url = await service.start()
  window = new BrowserWindow({
    width: 1460, height: 940, minWidth: 860, minHeight: 600, icon,
    show: false, backgroundColor: '#f5f8fc',
    titleBarStyle: 'hidden',
    titleBarOverlay: { color: '#00000000', symbolColor: '#343941', height: 46 },
    webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false,
      preload: join(__dirname, 'preload.cjs') },
  })
  titlebar(window)
  const page = window.webContents
  page.session.setPermissionRequestHandler((_contents, _permission, callback) => callback(false))
  page.session.setPermissionCheckHandler(() => false)
  for (const event of ['will-navigate', 'will-redirect', 'will-frame-navigate']) {
    page.on(event, (e, target) => {
      if (new URL(e.url || target).origin !== service.origin) e.preventDefault()
    })
  }
  page.setWindowOpenHandler(({ url }) => {
    if (['https://developer.android.com/studio/terms',
      'https://play.google.com/store/apps/details?id=com.YoStarEN.AzurLane'].includes(url)) {
      shell.openExternal(url)
    }
    return { action: 'deny' }
  })
  window.on('close', e => {
    if (!quitting) { e.preventDefault(); exit() }
  })
  await window.loadURL(url)
  loading?.destroy()
  updater = require('electron-updater').autoUpdater
  if (smoke) {
    menus(state)
    const ok = await page.executeJavaScript(`new Promise(resolve => {
      let n = 0
      const timer = setInterval(() => {
        const loaded = document.querySelector(".topbar .top-actions") && document.body.innerText.includes("实例")
        if (loaded || ++n >= 120) {
          clearInterval(timer)
          resolve(!!loaded)
        }
      }, 100)
    })`)
    if (!ok || service.external || Menu.getApplicationMenu()) throw new Error('Packaged controller/renderer smoke test failed')
    for (const width of [1410, 1100, 860]) {
      window.setSize(width, 760)
      const valid = await page.executeJavaScript(`new Promise(resolve => {
        const timer = setInterval(() => {
          if (Math.abs(innerWidth - ${width}) > 2) return
          clearInterval(timer)
          const menu = document.querySelector('#alas-window-menu')
          const bar = document.querySelector('.topbar')
          const controls = navigator.windowControlsOverlay.getTitlebarAreaRect()
          const tools = bar.querySelector('.top-actions').getBoundingClientRect()
          const box = menu.getBoundingClientRect()
          resolve(controls.height > 0 && Math.abs(bar.offsetHeight - controls.height) <= 2 &&
            getComputedStyle(bar).webkitAppRegion === 'drag' &&
            getComputedStyle(menu).webkitAppRegion === 'no-drag' &&
            tools.right <= box.left && box.right <= controls.right)
        }, 60)
        setTimeout(() => { clearInterval(timer); resolve(false) }, 3500)
      })`)
      if (!valid) throw new Error('Title bar layout failed at width ' + width)
    }
    if (!await service.stop()) throw new Error('Controller shutdown failed')
    console.log('ALAS_DESKTOP_SMOKE_OK ' + app.getVersion())
    app.exit(0)
    return
  }
  tray = new Tray(icon)
  tray.setToolTip('ALAS Headless')
  tray.on('click', show)
  if (existsSync(join(process.resourcesPath, 'portable.json'))) {
    const { Portable } = require('./portable.cjs')
    const home = process.env.ALAS_HOME || join(process.env.LOCALAPPDATA, 'ALAS-Headless')
    portable = new Portable(dirname(process.resourcesPath), join(app.getPath('userData'), 'portable-updates'), home)
  }
  check = updates(updater, menus, message, portable)
  menus(state)
  show()
  if (!service.external) {
    check()
    setInterval(() => check(), 6 * 60 * 60 * 1000).unref()
  }
}

if (smoke) {
  const dir = require('node:fs').mkdtempSync(join(app.getPath('temp'), 'alas-smoke-'))
  app.setPath('userData', dir)
  process.env.ALAS_HOME = join(dir, 'home')
}
if (!app.requestSingleInstanceLock()) {
  app.quit()
} else {
  app.on('second-instance', show)
  app.on('before-quit', event => {
    if (!quitting && service) { event.preventDefault(); exit() }
  })
  app.whenReady().then(launch).catch(fatal)
}
