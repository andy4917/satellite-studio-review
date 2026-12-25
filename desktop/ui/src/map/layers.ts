import { NETWORK_ORDER, NETWORKS, num, signed, SUPPORT_ORDER, SUPPORTS, unit as unitName, VELOCITY_ORDER, VELOCITY_STATES } from '../engine/text'
import type { LayerName } from '../state/study'
import { NETWORK_COLOURS, STATUS_COLOURS, SUPPORT_COLOURS, type Rgb, type Scheme } from './colour'
import type { GridSource } from './source'

const LAYERS: Record<Exclude<LayerName, 'value'>, string> = {
  support: '값이 없는 이유', samples: '관측일 수', rmse: '추세선 오차', network: '관측일 연결', status: '값이 없는 이유', std: '표준편차', coherence: '긴밀도'
}

export const layerName = (layer: LayerName, unit: string) => layer !== 'value' ? LAYERS[layer] : unit === 'mm/year' ? '속도' : /^(mm|cm|m)$/.test(unit) ? '이동거리' : '값'

interface Category { name: string; colours: Record<Scheme, Rgb> }
const list = (names: string[], colours: Record<Scheme, Rgb[]>): Category[] => names.map((name, index) => ({ name, colours: { light: colours.light[index]!, dark: colours.dark[index]! } }))
export const CATEGORIES: Partial<Record<LayerName, Category[]>> = {
  network: list(NETWORK_ORDER.map((name) => NETWORKS[name].name), NETWORK_COLOURS),
  support: list(SUPPORT_ORDER.map((name) => SUPPORTS[name].name), SUPPORT_COLOURS),
  status: list(VELOCITY_ORDER.map((name) => VELOCITY_STATES[name].name), STATUS_COLOURS)
}

export function whyEmpty(source: GridSource, row: number, column: number): string | null {
  const support = source.at('support', row, column), status = source.at('status', row, column), network = source.at('network', row, column), samples = source.at('samples', row, column)
  if (support) return SUPPORTS[SUPPORT_ORDER[support]!].name
  if (status !== null) return VELOCITY_STATES[VELOCITY_ORDER[status]!].name
  if (network !== null && !NETWORKS[NETWORK_ORDER[network]!].usable) return NETWORKS[NETWORK_ORDER[network]!].name
  return samples ? `관측일 부족 (${samples}일)` : null
}

export function wording(layer: LayerName, value: number, unit: string): string {
  const category = CATEGORIES[layer]?.[value]
  if (category) return category.name
  if (layer === 'samples') return `관측일 ${value}일`
  if (layer === 'rmse') return `추세선 오차 ${num(value, 2)} mm`
  if (layer === 'std') return `원본 표준편차 ${num(value, 2)} ${unitName(unit)}`
  if (layer === 'coherence') return `긴밀도 ${num(value, 2)}`
  return `${signed(value, 2)} ${unitName(unit)}`
}
