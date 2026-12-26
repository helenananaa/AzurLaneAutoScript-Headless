/* Adapted wess09/AzurPilot frontend/src/components/AutoTextarea.tsx · c8ddc0c6f · GPL-3.0-only · modified 2026-12-22 */
/**
 * @fileoverview 根据内容自动撑开高度的文本输入框组件。
 * 外观由 shadcn/ui 的 Textarea 提供，这里只负责高度跟随内容。
 */

import { useLayoutEffect, useRef } from 'react'
import { Textarea } from './ui/textarea'

/**
 * 自适应高度的文本域。
 *
 * 由页面统一处理草稿、输入法组合及自动保存。
 */
export function AutoTextarea({id, value, disabled, onChange, label, invalid}: {
  id: string; value: string; label?: string; invalid?: boolean; disabled?: boolean; onChange: (value: string) => void
}) {
  const ref = useRef<HTMLTextAreaElement>(null)
  // useLayoutEffect 在首帧绘制前量好高度，避免出现跳动；此时 ref 必已挂到渲染出的 Textarea 上。
  useLayoutEffect(() => {
    const input = ref.current
    if (!input) return
    const resize = () => {
      // 先收起再测量，删除内容时也能缩回一行；scrollHeight 包含自动换行。
      input.style.height = '0px'
      const style = getComputedStyle(input)
      input.style.height = `${input.scrollHeight + parseFloat(style.borderTopWidth) + parseFloat(style.borderBottomWidth)}px`
    }
    resize()
    let width = input.clientWidth
    let frame = 0
    const observer = new ResizeObserver(() => {
      if (input.clientWidth !== width) {
        width = input.clientWidth
        cancelAnimationFrame(frame)
        // 延迟到下一帧写入高度，避免在观察回调中触发浏览器的尺寸反馈循环。
        frame = requestAnimationFrame(resize)
      }
    })
    observer.observe(input)
    return () => {observer.disconnect(); cancelAnimationFrame(frame)}
  }, [value])

  return (
    <Textarea
      aria-label={label}
      aria-invalid={invalid || undefined}
      aria-describedby={invalid ? `${id}-status` : undefined}
      ref={ref}
      id={id}
      className="native-value"
      value={value}
      rows={1}
      disabled={disabled}
      spellCheck={false}
      onChange={event => onChange(event.target.value)}
    />
  )
}
