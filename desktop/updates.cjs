function updates(updater, render, message) {
  updater.autoDownload = true
  updater.autoInstallOnAppQuit = false
  updater.disableWebInstaller = true
  updater.allowPrerelease = false
  updater.allowDowngrade = false
  let manual = false
  let checking = false
  let ready = ''
  let last = -1
  function status(label) {
    render({ label, ready, checking })
  }
  function failure(err) {
    if (!checking) return
    checking = false
    status('更新检查或下载失败，点击重试')
    if (manual) message('更新失败', '请检查网络和 GitHub 上的稳定版发布文件。\n' + err.message.slice(0, 300))
    manual = false
  }
  updater.on('error', failure)
  updater.on('update-not-available', () => {
    checking = false
    status('检查更新…')
    if (manual) message('已是最新版本')
    manual = false
  })
  updater.on('update-available', info => {
    last = -1
    status('正在下载 ' + info.version)
  })
  updater.on('download-progress', info => {
    const progress = Math.floor(info.percent)
    if (progress !== last) status('正在下载更新 ' + progress + '%')
    last = progress
  })
  updater.on('update-downloaded', info => {
    checking = false
    ready = info.version
    status('安装 ' + ready + ' 并重启…')
    message('新版 ' + ready + ' 已下载', '停止本机任务后，可从应用菜单或托盘选择安装并重启。')
  })
  return async function check(requested = false) {
    if (ready || checking) return
    manual = requested
    checking = true
    status('正在检查更新…')
    try {
      const result = await updater.checkForUpdates()
      if (!result) throw new Error('更新服务未启用。')
      await result.downloadPromise
    } catch (err) {
      failure(err)
    }
  }
}

module.exports = { updates }
