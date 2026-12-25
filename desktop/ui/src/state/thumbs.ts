import { create } from 'zustand'
import type { Measure } from '../engine/text'
import type { Scheme } from '../map/colour'

export interface Thumb { src: Record<Scheme, string>; shape: number; relief?: boolean; name: string; measure: Measure; component: string; start: string | null; end: string | null; example: boolean; coarse: boolean; limit: number; missing: number }
export const lookOf = ({ relief, coarse }: Thumb) => relief ? 'relief' : coarse ? 'coarse' : undefined
export const useKept = create(() => ({ times: 0 }))
const slot = (key: string) => `map:${key}`
export function readThumb(key: string): Thumb | null {
  try { return JSON.parse(localStorage.getItem(slot(key)) ?? 'null') as Thumb | null } catch { return null }
}
export function keepThumb(key: string, thumb: Thumb) {
  try { localStorage.setItem(slot(key), JSON.stringify(thumb)); useKept.setState(({ times }) => ({ times: times + 1 })) }
  catch { for (const name of Object.keys(localStorage)) if (name.startsWith('map:')) localStorage.removeItem(name) }
}
