import { fitIn, roomOf, type Shape } from '../map/grid'
import { clamp } from '../map/spring'

export interface Layout { tight: boolean; merged: boolean; panel: number; side: number; plot: number; dock: number }

/** 메뉴의 이름을 펼치는 폭. 이때 지도에 남는 자리는 폭 1000에서 메뉴를 접었을 때와 같다. */
const WIDE = 1200
const HEAD = 116, LEAST = 0.9
export const BARE = 60
const { floor, max, min } = Math

export const navOf = (width: number, folded: boolean) => width < WIDE || folded ? 56 : 216
export const sideOf = (width: number, merged: boolean) => merged ? clamp(floor(width * 4 / 25) + 104, 264, 296) : max(clamp(floor(width / 5) + 68, 268, 320), min(floor(width / 5), 400))
export const deepOf = (height: number) => clamp(floor(height * 9 / 25) - 156, 96, 208)
export const EDGE = 12
export const insetsOf = (side: number, rise: number, merged: boolean) => ({ left: 8, top: 52, right: side + (merged ? 4 : EDGE), bottom: rise + (rise ? 64 : 56) })
export const chartOf = (free: number) => clamp(free, 80, 224)

export function layoutOf(width: number, height: number, merged: boolean, folded: boolean, shape: Shape | null): Layout {
  const side = sideOf(width, merged), deep = deepOf(height), scale = (rise: number) => shape ? fitIn(roomOf(width - navOf(width, folded), height, insetsOf(side, rise, merged)), shape) : 1
  const plot = (merged ? height >= 640 : width >= WIDE && height >= 700) && scale(deep + HEAD) >= scale(BARE) * LEAST ? deep : 0
  return { tight: width < WIDE, merged, panel: sideOf(width, false), side, plot, dock: plot ? plot + HEAD : BARE }
}
