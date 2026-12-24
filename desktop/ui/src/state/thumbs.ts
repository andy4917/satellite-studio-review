import { create } from 'zustand'
import type { Measure } from '../engine/text'
import type { Scheme } from '../map/colour'

/** 마지막으로 본 지도의 작은 그림. 엔진 값으로 그린 화면을 줄인 것이고, 지워져도 다시 그리면 생긴다. */
export interface Thumb { src: Record<Scheme, string>; shape: number; name: string; measure: Measure; component: string; start: string | null; end: string | null; example: boolean; coarse: boolean; /** 그림을 그린 색 범위와 값이 없던 칸 수. 다시 읽는 동안 그림을 읽을 기준이 된다. */ limit: number; missing: number }
/** 그림이 새로 남을 때마다 오른다. 메뉴가 이것을 보고 다시 읽는다. */
export const useKept = create(() => ({ times: 0 }))
const slot = (key: string) => `map:${key}`
export function readThumb(key: string): Thumb | null {
  try { return JSON.parse(localStorage.getItem(slot(key)) ?? 'null') as Thumb | null } catch { return null }
}
export function keepThumb(key: string, thumb: Thumb) {
  try { localStorage.setItem(slot(key), JSON.stringify(thumb)); useKept.setState(({ times }) => ({ times: times + 1 })) }
  catch { for (const name of Object.keys(localStorage)) if (name.startsWith('map:')) localStorage.removeItem(name) }
}
