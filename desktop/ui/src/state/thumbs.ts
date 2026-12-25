import { create } from 'zustand'
import type { Measure } from '../engine/text'
import type { Scheme } from '../map/colour'

export interface Thumb { src: Record<Scheme, string>; shape: number; relief?: boolean; name: string; measure: Measure; component: string; start: string | null; end: string | null; example: boolean; coarse: boolean; limit: number; at?: number }
export const lookOf = ({ relief, coarse }: Thumb) => relief ? 'relief' : coarse ? 'coarse' : undefined
export const useKept = create(() => ({ times: 0 }))
const slot = (key: string) => `map:${key}`
export function readThumb(key: string): Thumb | null {
  try { return JSON.parse(localStorage.getItem(slot(key)) ?? 'null') as Thumb | null } catch { return null }
}
export function keepThumb(key: string, thumb: Thumb) {
  const text = JSON.stringify({ ...thumb, at: Date.now() }), others = Object.keys(localStorage).filter((name) => name.startsWith(slot('')) && name !== slot(key)).map((name) => name.slice(slot('').length))
  for (const old of [null, ...others.sort((a, b) => (readThumb(a)?.at ?? 0) - (readThumb(b)?.at ?? 0))]) {
    if (old !== null) localStorage.removeItem(slot(old))
    try { localStorage.setItem(slot(key), text); break } catch { continue }
  }
  useKept.setState(({ times }) => ({ times: times + 1 }))
}
