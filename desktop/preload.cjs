// Isolated world. The WebUI gets no Node or IPC interface, even when reusing an older local server.
const { ipcRenderer } = require('electron')

window.addEventListener('DOMContentLoaded', () => {
  const root = document.documentElement
  const theme = () => ipcRenderer.send('desktop:theme', root.dataset.theme === 'modern-dark')
  new MutationObserver(theme).observe(root, { attributes: true, attributeFilter: ['data-theme'] })
  theme()

  const menu = document.createElement('button')
  menu.id = 'alas-window-menu'
  menu.type = 'button'
  menu.className = 'icon-button'
  menu.title = '应用菜单 (Alt+M)'
  menu.setAttribute('aria-label', '应用菜单')
  menu.setAttribute('aria-haspopup', 'menu')
  menu.setAttribute('aria-keyshortcuts', 'Alt+M')
  menu.addEventListener('click', event => {
    if (event.isTrusted) ipcRenderer.send('desktop:menu')
  })
  ipcRenderer.on('desktop:update', (_, ready) => {
    menu.toggleAttribute('data-ready', ready)
    menu.title = ready ? '应用菜单 · 新版已下载' : '应用菜单 (Alt+M)'
  })
  document.body.append(menu)
})
