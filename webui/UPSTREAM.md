# AzurPilot WebUI 来源

源项目为 [wess09/AzurPilot](https://github.com/wess09/AzurPilot/tree/c8ddc0c6f06b55f054742f5deb782e45a4aec0ea/frontend)，提交 `c8ddc0c6f06b55f054742f5deb782e45a4aec0ea`。版权归原贡献者，许可证为 [GNU GPL v3](../LICENSE)。接入与修改日期为 2026-12-20。路径相对于上游 `frontend/src` 与本地 `webui/src`，对应文件的头注标记了来源。

## 沿用上游实现

以下 19 份文件的实现与上游一致，另加来源头注，忽略换行符和文件结尾空白。

- `app/SidebarResizeHandle.tsx`
- `app/htmlText.ts`
- `app/layout.ts`
- `app/marquee.ts`
- `app/motionPrefs.ts`
- `app/prefStore.ts`
- `app/schedulerPositionPrefs.ts`
- `components/MarqueeText.tsx`
- `components/ModernRailResizeHandle.tsx`
- `components/SegmentedControl.tsx`
- `components/log-card-view/tokens.tsx`
- `components/official-ui/switch.tsx`
- `components/task-ui/switch.tsx`
- `components/ui/input.tsx`
- `components/ui/switch.tsx`
- `lib/utils.ts`
- `styles/log.css`
- `styles/modern-palette.css`
- `styles/rail-panel.css`

## 按 Headless 能力适配

以下 18 份文件沿用上游组件或页面结构、样式与交互设计，按本机服务调整代码或重写相关视图。它们不与上游逐字一致。

- `app/App.tsx`
- `components/FieldInput.tsx`
- `components/InstanceTabs.tsx`
- `components/LogPanel.tsx`
- `components/ModernRail.tsx`
- `components/MonitorPanel.tsx`
- `components/ResourceCards.tsx`
- `components/SchedulerWidget.tsx`
- `components/TaskNavTree.tsx`
- `components/TaskQueue.tsx`
- `components/log-card-view/virtual.ts`
- `components/log-panel/buffer.ts`
- `components/log-panel/log-line.tsx`
- `components/log-panel/prefs.ts`
- `components/useSchedulerControls.ts`
- `pages/Overview.tsx`
- `pages/TaskConfig.tsx`
- `styles/nav-modern.css`

实例页签只切换启动时指定的运行包。任务菜单、输入控件和字段帮助使用已安装 ALAS 的元数据。任务队列保留上游布局过渡，移除了立刻运行和清空 NextRun。监控页以收据详情替代截图预览。摘要卡使用调度事实，日志沿用原版经典视图的跟随、增量合并、虚拟窗口与词法高亮。服务侧使用独立的本机协议，未接入上游账号、远程隧道、插件、交易、图像处理或进程管理逻辑。

`tsconfig.json` 以同一提交的前端配置为基础，增加了 Node 类型、测试和构建配置检查。依赖范围及锁文件独立维护。项目图标为本控制台绘制的几何标记。不分发上游游戏图标、立绘或其他游戏资源。

## 更新核对

对照固定提交的同名路径。更新时先核对日志格式、菜单键、配置类型、React 依赖和样式变量，确认通用组件没有引入其他运行入口、可越权的操作或外部资源请求。更新头注、清单和 [第三方声明](../THIRD_PARTY_NOTICES.md) 后，按[控制台指南](../docs/operator-webui.zh-CN.md)重新构建并运行双端测试。
