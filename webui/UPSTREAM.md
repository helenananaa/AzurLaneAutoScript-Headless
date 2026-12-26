# AzurPilot WebUI 来源

源项目为 [wess09/AzurPilot](https://github.com/wess09/AzurPilot/tree/c8ddc0c6f06b55f054742f5deb782e45a4aec0ea/frontend)，提交 `c8ddc0c6f06b55f054742f5deb782e45a4aec0ea`。版权归原贡献者，许可证为 [GNU GPL v3](../LICENSE)。首次接入日期为 2026-12-20，现代主题和任务页于 2026-12-22 更新。路径相对于上游 `frontend/src` 与本地 `webui/src`，对应文件的头注标记了来源。

## 沿用上游实现

以下 51 份文件的实现与上游一致，另加来源头注，忽略换行符和文件结尾空白。

- `app/SidebarResizeHandle.tsx`
- `app/htmlText.ts`
- `app/layout.ts`
- `app/marquee.ts`
- `app/motionPrefs.ts`
- `app/prefStore.ts`
- `app/railPrefs.ts`
- `app/schedulerPositionPrefs.ts`
- `app/scroll.ts`
- `components/FilterEditor.css`
- `components/MarqueeText.tsx`
- `components/ModernRailResizeHandle.tsx`
- `components/SegmentedControl.tsx`
- `components/log-card-view/tokens.tsx`
- `components/official-ui/switch.tsx`
- `components/task-ui/switch.tsx`
- `components/ui/input.tsx`
- `components/ui/page.tsx`
- `components/ui/select.tsx`
- `components/ui/switch.tsx`
- `components/ui/textarea.tsx`
- `lib/utils.ts`
- `styles/a11y-modern.css`
- `styles/buttons.css`
- `styles/config-fields.css`
- `styles/config.css`
- `styles/context-menu.css`
- `styles/feedback.css`
- `styles/forms.css`
- `styles/layout-modern-desktop.css`
- `styles/layout-modern.css`
- `styles/layout.css`
- `styles/log.css`
- `styles/modern-fonts.css`
- `styles/modern-palette.css`
- `styles/motion.css`
- `styles/nav-collapse.css`
- `styles/nav-modern.css`
- `styles/nav-search.css`
- `styles/panels.css`
- `styles/rail-panel-early.css`
- `styles/rail-panel-glass.css`
- `styles/rail-panel.css`
- `styles/resource-card.css`
- `styles/settings-modern.css`
- `styles/shadcn.css`
- `styles/skin-modern.css`
- `styles/theme-material.css`
- `styles/theme-modern.css`
- `styles/theme-primitives.css`
- `styles/topbar.css`

## 按 Headless 能力适配

以下 29 份文件适配了本机服务，或按原有组件结构和交互重写。

- `app/App.tsx`
- `components/AutoTextarea.tsx`
- `components/ContextMenu.tsx`
- `components/FieldInput.tsx`
- `components/FilterEditor.tsx`
- `components/InstanceTabs.tsx`
- `components/LogPanel.tsx`
- `components/ModernRail.tsx`
- `components/MonitorPanel.tsx`
- `components/ResourceCards.tsx`
- `components/RunNowMenu.tsx`
- `components/SchedulerWidget.tsx`
- `components/Select.tsx`
- `components/TaskNavTree.tsx`
- `components/TaskPriorityEditor.tsx`
- `components/TaskQueue.tsx`
- `components/log-card-view/virtual.ts`
- `components/log-panel/buffer.ts`
- `components/log-panel/log-line.tsx`
- `components/log-panel/prefs.ts`
- `components/useSchedulerControls.ts`
- `config/taskPriority.ts`
- `pages/FleetSwitch.tsx`
- `pages/InstanceSetup.tsx`
- `pages/Overview.tsx`
- `pages/TaskConfig.tsx`
- `styles/modern.css`
- `styles/tokens.css`
- `task-priority-i18n.ts`

现代主题按上游加载顺序引入页面布局、材质、导航、表单、配置分组和调度栏等样式。`styles/modern.css` 省去未接入页面的样式，`styles/tokens.css` 使用本机字体。任务页复用 AP 的分栏布局、宽度测量、目录和抽屉键盘操作。`AutoTextarea` 保留原版高度测量，草稿交给 ALAS 自动保存。

标签栏和「新建配置」沿用 AP 的 `InstanceTabs` 与 `app/App.tsx` 中的创建对话框结构，提供默认、导入、复制三种来源。独立实例管理和 ALAS 连接设置用 AP 的面板、输入框、开关与下拉组件。设备库、模拟器启停、安装及登录由本项目的 `pages/InstanceDevice.tsx`、`components/ConnectionSettings.tsx`、`components/ConnectionFields.tsx` 与 `styles/instances.css` 对接本机后端。

独立的任务批量开关页 `pages/TaskCenter.tsx` 及总览中的实例详情由本项目维护。`styles/console.css`、`styles/pages.css` 和 `styles/tasks.css` 为本机页面补充控件和窄屏样式。配置保存、运行时版本合并及调度器命令通过本项目接口完成。

实例页签连接独立实例库。任务菜单、帮助、选择项和原生默认值来自 ALAS。时间控件与批量立刻运行沿用 AP 的清空 NextRun 行为。下拉菜单、右键操作、筛选器的 CodeMirror 编辑器和优先级排序沿用 AP 的交互，接入本机的版本校验和自动保存。后端优先级合并复用同一提交的 `module/config/task_priority.py` 邻位插入逻辑，排序由 ALAS 的原生调度器执行。

舰队页沿用 AP `FleetSwitch` 的分栏入口，改用已有分段选择器和 ALAS 任务字段，支持出击、阵型与自律、潜艇和大世界。没有接入 AP 的舰船扫描、换船或装备数据库。游戏状态和运行统计面板从本机收据与 Unity 语义帧取得数据，日志沿用经典视图的跟随、增量合并、虚拟窗口与高亮。界面偏好和资源卡选择保存在本机浏览器。未引入 AP 的账号、远程隧道、游戏进程管理和图像处理逻辑。

`tsconfig.json` 以同一提交的前端配置为基础，增加了 Node 类型、测试和构建配置检查。依赖范围及锁文件独立维护。

2026-12-23，顶栏和加载页改用观察者零头像，首次配置和空状态页使用像素版看板娘。两款图均为本项目生成的同人图，来源见[第三方声明](../THIRD_PARTY_NOTICES.md#azur-lane-game-accounts-and-trademarks)。仓库未收录参考立绘或 AP 的图标。

## 更新核对

对照固定提交的同名路径。更新时先核对日志格式、菜单键、配置类型、React 依赖和样式变量，确认通用组件没有引入其他运行入口、可越权的操作或外部资源请求。更新头注、清单和 [第三方声明](../THIRD_PARTY_NOTICES.md) 后，按[控制台指南](../docs/operator-webui.zh-CN.md)重新构建并运行双端测试。
