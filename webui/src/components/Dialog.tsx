import * as DialogUI from '@radix-ui/react-dialog'
import type { ReactNode } from 'react'
import { X } from 'lucide-react'

export function Dialog({
  title,
  children,
  close,
  footer,
  busy = false,
  className = '',
}: {
  title: ReactNode
  children: ReactNode
  close: () => void
  footer?: ReactNode
  busy?: boolean
  className?: string
}) {
  return (
    <DialogUI.Root
      open
      onOpenChange={(open) => {
        if (!open && !busy) close()
      }}
    >
      <DialogUI.Portal>
        <DialogUI.Overlay className="overlay" />
        <DialogUI.Content data-slot="dialog-content" aria-describedby={undefined}
          className={['dialog', className].join(' ')}>
          <div className="dialog-heading">
            <DialogUI.Title>{title}</DialogUI.Title>
            <DialogUI.Close disabled={busy} className="icon-button" aria-label="关闭">
              <X size={18} />
            </DialogUI.Close>
          </div>
          <div className="dialog-body">{children}</div>
          {footer && <div className="dialog-footer">{footer}</div>}
        </DialogUI.Content>
      </DialogUI.Portal>
    </DialogUI.Root>
  )
}
