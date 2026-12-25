import type { LayerName } from '../state/study'

export type Rgb = [number, number, number]
const rgb = (hex: string): Rgb => [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16)) as Rgb
const ramp = (...stops: string[]) => stops.map(rgb)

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
const OVER = { light: ramp('#380f00', '#04162f', '#1b0c2b'), dark: ramp('#fff3e6', '#eef7ff', '#f8f1ff') }
export const NETWORK_COLOURS: Record<Scheme, Rgb[]> = {
  light: ramp('#e5c46a', '#6aa58f', '#8c8c8c', '#8a5a78', '#d4d4d4'),
  dark: ramp('#a5832f', '#4f9079', '#7a7a7a', '#b07aa0', '#555555')
}

export const SUPPORT_COLOURS: Record<Scheme, Rgb[]> = {
  light: ramp('#ececec', '#8d7cad', '#bfb2d6', '#8c8c8c', '#8a5a78', '#d9a94a', '#bdbdbd', '#ead9a0'),
  dark: ramp('#333333', '#8a77b3', '#62558a', '#7a7a7a', '#b07aa0', '#c99a3a', '#555555', '#85753f')
}

export const STATUS_COLOURS: Record<Scheme, Rgb[]> = {
  light: ramp('#ececec', '#d9a94a', '#bdbdbd', '#8d7cad'),
  dark: ramp('#333333', '#c99a3a', '#555555', '#8a77b3')
}
const CATEGORICAL: Partial<Record<LayerName, Record<Scheme, Rgb[]>>> = { network: NETWORK_COLOURS, support: SUPPORT_COLOURS, status: STATUS_COLOURS }
const rampOf = (layer: LayerName, scheme: Scheme) => RAMPS[scheme][layer === 'value' ? 'diverging' : layer === 'samples' || layer === 'coherence' ? 'samples' : 'rmse']
const UNNAMED: Rgb = [128, 128, 128]

interface Palette { kind: 'centred' | 'rising' | 'named'; stops: Rgb[]; over: [less: Rgb, more: Rgb] | null }
export function paletteOf(layer: LayerName, scheme: Scheme): Palette {
  const named = CATEGORICAL[layer]
  if (named) return { kind: 'named', stops: named[scheme], over: null }
  const [less, more, rest] = OVER[scheme] as [Rgb, Rgb, Rgb]
  return { kind: layer === 'value' ? 'centred' : 'rising', stops: rampOf(layer, scheme), over: layer === 'samples' ? null : layer === 'value' ? [less, more] : [rest, rest] }
}

/** 배경 지도의 땅 색과 선이 짙어지는 정도. 어두운 화면에서는 같은 그림을 눌러 그린다. */
export const GROUND: Record<Scheme, { tone: Rgb; depth: number }> = { light: { tone: rgb('#ffffff'), depth: 0.7 }, dark: { tone: rgb('#3d3d3d'), depth: 2.4 } }
export const RELIEF: Record<Scheme, Rgb[]> = { light: ramp('#8f8f8f', '#dcdcdc', '#ffffff'), dark: ramp('#161616', '#4a4a4a', '#b4b4b4') }
/** 땅 모형의 옆면. 위에서 아래로 바뀐다. */
export const SIDE: Record<Scheme, Rgb[]> = { light: ramp('#c2c2c2', '#dedede'), dark: ramp('#343434', '#202020') }

function sample(stops: Rgb[], at: number): Rgb {
  const position = Math.min(1, Math.max(0, at)) * (stops.length - 1)
  const index = Math.min(stops.length - 2, Math.floor(position))
  const [a, b] = [stops[index]!, stops[index + 1]!]
  const mix = position - index
  return [a[0] + (b[0] - a[0]) * mix, a[1] + (b[1] - a[1]) * mix, a[2] + (b[2] - a[2]) * mix]
}

export interface Scale { layer: LayerName; limit: number; scheme: Scheme }
export function colour(value: number, { layer, limit, scheme }: Scale): Rgb {
  const { kind, stops, over } = paletteOf(layer, scheme)
  if (kind === 'named') return stops[value] ?? UNNAMED
  if (over && Math.abs(value) > limit * (1 + 1e-9)) return over[value < 0 ? 0 : 1]
  return sample(stops, kind === 'centred' ? 0.5 + value / (2 * limit || 1) : value / (limit || 1))
}
export function gradient(scale: Scale, share = 1): string {
  const stops = rampOf(scale.layer, scale.scheme), from = scale.layer === 'value' ? (1 - share) / 2 : 0
  const list = stops.map((stop, index) => `rgb(${stop.join(' ')}) ${((from + share * index / (stops.length - 1)) * 100).toFixed(2)}%`)
  const [less, more, rest] = OVER[scale.scheme].map((stop) => `rgb(${stop.join(' ')})`)
  if (share < 1) { list.push(`${scale.layer === 'value' ? more : rest} ${((from + share) * 100).toFixed(2)}%`); if (from) list.unshift(`${less} ${(from * 100).toFixed(2)}%`) }
  return `linear-gradient(90deg, ${list.join(', ')})`
}
export const inkOn = ([r, g, b]: ArrayLike<number> & Iterable<number>) => (r! * 0.299 + g! * 0.587 + b! * 0.114 > 140 ? '#0a0a0a' : '#ffffff')

export function nice(value: number): number {
  if (!(value > 0)) return 1
  const power = 10 ** Math.floor(Math.log10(value))
  const head = value / power
  return (head <= 1 ? 1 : head <= 1.5 ? 1.5 : head <= 2 ? 2 : head <= 3 ? 3 : head <= 4 ? 4 : head <= 5 ? 5 : head <= 6 ? 6 : head <= 8 ? 8 : 10) * power
}
