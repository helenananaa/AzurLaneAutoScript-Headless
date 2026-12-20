/* From wess09/AzurPilot frontend/src/components/official-ui/switch.tsx · c8ddc0c6f · GPL-3.0-only */
import * as React from 'react'
import { Switch as BaseSwitch } from '../ui/switch'

function Switch({size = 'default', ...props}: React.ComponentProps<typeof BaseSwitch>) {
  return <BaseSwitch size={size} {...props}/>
}

export { Switch }
