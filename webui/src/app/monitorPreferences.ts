import { useSyncExternalStore } from 'react'
import { prefStore } from './prefStore'

export const resourceLabels = {
  oil: '石油', coins: '物资', gems: '钻石', cubes: '心智魔方', dock: '船坞容量', actionPoints: '行动力',
}
export type ResourceKey = keyof typeof resourceLabels
export const resourceKeys = Object.keys(resourceLabels) as ResourceKey[]
const key = location.pathname.startsWith('/alas/') ? 'autoscript.alas.' : 'alas.'
export const cards = prefStore(key + 'cards', raw => raw ?? 'oil,coins,gems')
export const font = prefStore(key + 'font', raw => raw === 'yahei' || raw === 'system' || raw === 'serif' ? raw : 'default')
export const density = prefStore(key + 'density', raw => raw === 'compact' ? 'compact' : 'normal')
export const queueGroups = prefStore(key + 'queueGroups', raw => raw === 'grouped' ? 'grouped' : 'flat')

export function useCards() {
  const value = useSyncExternalStore(cards.subscribe, cards.read, cards.read)
  return value.split(',').filter((v): v is ResourceKey => resourceKeys.includes(v as ResourceKey))
}

export function applyPreferences() {
  document.documentElement.dataset.alasFont = font.read()
  document.documentElement.dataset.density = density.read()
}
