/* Adapted wess09/AzurPilot frontend/src/task-priority-i18n.ts · c8ddc0c6f · GPL-3.0-only · modified 2026-12-22 */
/**
 * @fileoverview 任务优先级块状拖拽组件多语言词条。
 */

export const priorityZhCN = {
  'priority.help': '按从上到下的顺序排列任务，越靠前越先执行；可直接拖动任务块、拖至顶部置顶/置底栏、点击置顶/置底按钮或输入序号快速调整，也可切换文本编辑。新增任务会按内置默认优先级自动插入。',
  'priority.search': '搜索任务',
  'priority.searchPlaceholder': '搜索任务名称或分类…',
  'priority.clearSearch': '清空搜索',
  'priority.count': '共 {total} 项',
  'priority.filteredCount': '{matched} / {total} 项',
  'priority.scrollTop': '滚到顶部',
  'priority.scrollBottom': '滚到底部',
  'priority.resetDefault': '恢复默认',
  'priority.textMode': '文本模式',
  'priority.visualMode': '块状拖动',
  'priority.dropToTop': '拖到此处直接置顶（第 1 位）',
  'priority.dropToBottom': '拖到此处直接置底（第 {total} 位）',
  'priority.dragHandle': '拖动排序 {name}（第 {rank} 位）',
  'priority.rankInput': '{name} 优先级序号',
  'priority.moveTop': '{name} 置顶',
  'priority.moveUp': '{name} 上移',
  'priority.moveDown': '{name} 下移',
  'priority.moveBottom': '{name} 置底',
  'priority.locateInList': '在完整列表中定位 {name}',
  'priority.noMatch': '没有匹配的任务',
  'priority.keyHintIdle': '空格抓取',
  'priority.keyHintGrabbed': '↑↓ 移动 · Home/End 首尾 · 空格放下 · Esc 取消',
  'priority.announcedGrab': '已选中 {name}，当前第 {rank} / {total} 位。按上下方向键或 Home/End 调整位置，空格确认，Esc 取消。',
  'priority.announcedMoved': '已将 {name} 移至第 {rank} 位（共 {total} 项）',
  'priority.announcedCancelled': '已取消移动 {name}，保持在第 {rank} 位',
  'priority.announcedReset': '已恢复默认任务优先级（共 {total} 项）',
}

export function ui(key: keyof typeof priorityZhCN, args: Record<string, number | string> = {}) {
  return priorityZhCN[key].replace(/\{(\w+)\}/g, (_, name: string) => String(args[name] ?? ''))
}
