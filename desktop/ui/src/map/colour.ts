import type { LayerName } from '../state/study'

export type Rgb = [number, number, number]
const rgb = (hex: string): Rgb => [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16)) as Rgb
const ramp = (...stops: string[]) => stops.map(rgb)

/** 0을 옅은 회색에 두는 발산형. 주황이 음수(위성 방향에서는 멀어짐), 파랑이 양수다. 화면 틀은 흑백이라 색은 모두 값이다. 0도 잰 값이므로 비어 있는 흰 바탕과 구별된다. */
const RAMPS = {
  light: {
    diverging: ramp('#7a2600', '#c24a0a', '#ee8434', '#f7c08f', '#ececec', '#a9cdf0', '#559ce0', '#1b67bb', '#0b3873'),
    samples: ramp('#ececec', '#c4c4c4', '#969696', '#606060', '#262626'),
    rmse: ramp('#f2eef5', '#cfc2de', '#a48bbd', '#765496', '#472967')
  },
  dark: {
    diverging: ramp('#ffd0a3', '#fb9a4b', '#c25f1a', '#6e3d1c', '#333333', '#214668', '#2f77bd', '#66acee', '#c4e1fc'),
    samples: ramp('#333333', '#565656', '#808080', '#b0b0b0', '#e8e8e8'),
    rmse: ramp('#332d3d', '#54436b', '#7b61a0', '#a98dcd', '#ddccf2')
  }
}
export type Scheme = keyof typeof RAMPS
/** 색 범위를 넘은 값. 범위의 끝 색과 다른 색을 써서 끝값과 같은 값으로 읽히지 않게 한다. [음수, 양수, 직선과의 차이] */
const OVER = { light: ramp('#380f00', '#04162f', '#1b0c2b'), dark: ramp('#fff3e6', '#eef7ff', '#f8f1ff') }
export const NETWORK_COLOURS: Record<Scheme, Rgb[]> = {
  // unknown, connected, missing, disconnected, notApplicable
  light: ramp('#e5c46a', '#6aa58f', '#8c8c8c', '#8a5a78', '#d4d4d4'),
  dark: ramp('#a5832f', '#4f9079', '#7a7a7a', '#b07aa0', '#555555')
}

// SUPPORT_ORDER와 같은 순서. 색은 원인의 갈래만 나누고 이름은 칸과 범례의 글자로 읽는다.
export const SUPPORT_COLOURS: Record<Scheme, Rgb[]> = {
  light: ramp('#ececec', '#8d7cad', '#bfb2d6', '#8c8c8c', '#8a5a78', '#d9a94a', '#bdbdbd', '#ead9a0'),
  dark: ramp('#333333', '#8a77b3', '#62558a', '#7a7a7a', '#b07aa0', '#c99a3a', '#555555', '#85753f')
}

/** VELOCITY_ORDER와 같은 순서. */
export const STATUS_COLOURS: Record<Scheme, Rgb[]> = {
  light: ramp('#ececec', '#d9a94a', '#bdbdbd', '#8d7cad'),
  dark: ramp('#333333', '#c99a3a', '#555555', '#8a77b3')
}
const CATEGORICAL: Partial<Record<LayerName, Record<Scheme, Rgb[]>>> = { network: NETWORK_COLOURS, support: SUPPORT_COLOURS, status: STATUS_COLOURS }
const rampOf = (layer: LayerName, scheme: Scheme) => RAMPS[scheme][layer === 'value' ? 'diverging' : layer === 'samples' || layer === 'coherence' ? 'samples' : 'rmse']

function sample(stops: Rgb[], at: number): Rgb {
  const position = Math.min(1, Math.max(0, at)) * (stops.length - 1)
  const index = Math.min(stops.length - 2, Math.floor(position))
  const [a, b] = [stops[index]!, stops[index + 1]!]
  const mix = position - index
  return [a[0] + (b[0] - a[0]) * mix, a[1] + (b[1] - a[1]) * mix, a[2] + (b[2] - a[2]) * mix]
}

/** limit이 0이면 아직 읽은 값이 없어 색을 정하지 못한 것이다. */
export interface Scale { layer: LayerName; limit: number; scheme: Scheme }
export function colour(value: number, scale: Scale): Rgb {
  const categories = CATEGORICAL[scale.layer]
  if (categories) return categories[scale.scheme][value] ?? [128, 128, 128]
  if (scale.layer !== 'samples' && Math.abs(value) > scale.limit * (1 + 1e-9)) return OVER[scale.scheme][scale.layer !== 'value' ? 2 : value < 0 ? 0 : 1]!
  if (scale.layer === 'value') return sample(RAMPS[scale.scheme].diverging, 0.5 + value / (2 * scale.limit || 1))
  return sample(rampOf(scale.layer, scale.scheme), value / (scale.limit || 1))
}
/** share: 막대 전체에서 색 범위가 차지하는 몫. 바깥은 범위를 넘은 값의 색이다. */
export function gradient(scale: Scale, share = 1): string {
  const stops = rampOf(scale.layer, scale.scheme), from = scale.layer === 'value' ? (1 - share) / 2 : 0
  const list = stops.map((stop, index) => `rgb(${stop.join(' ')}) ${((from + share * index / (stops.length - 1)) * 100).toFixed(2)}%`)
  const [less, more, rest] = OVER[scale.scheme].map((stop) => `rgb(${stop.join(' ')})`)
  if (share < 1) { list.push(`${scale.layer === 'value' ? more : rest} ${((from + share) * 100).toFixed(2)}%`); if (from) list.unshift(`${less} ${(from * 100).toFixed(2)}%`) }
  return `linear-gradient(90deg, ${list.join(', ')})`
}
/** 칸 안의 글자가 읽히도록 바탕 밝기에 맞춰 고른다. */
export const inkOn = ([r, g, b]: ArrayLike<number> & Iterable<number>) => (r! * 0.299 + g! * 0.587 + b! * 0.114 > 140 ? '#0a0a0a' : '#ffffff')

/** 색 범위 끝값을 읽기 쉬운 수로 올린다. */
export function nice(value: number): number {
  if (!(value > 0)) return 1
  const power = 10 ** Math.floor(Math.log10(value))
  const head = value / power
  return (head <= 1 ? 1 : head <= 1.5 ? 1.5 : head <= 2 ? 2 : head <= 3 ? 3 : head <= 4 ? 4 : head <= 5 ? 5 : head <= 6 ? 6 : head <= 8 ? 8 : 10) * power
}
