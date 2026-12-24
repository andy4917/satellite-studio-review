import { NETWORK_ORDER, NETWORKS, num, signed, SUPPORT_ORDER, SUPPORTS, unit as unitName, VELOCITY_ORDER, VELOCITY_STATES } from '../engine/text'
import type { LayerName } from '../state/study'
import { NETWORK_COLOURS, STATUS_COLOURS, SUPPORT_COLOURS, type Rgb, type Scheme } from './colour'
import type { GridSource } from './source'

export const LAYERS: Record<LayerName, string> = {
  value: '움직임', support: '값이 없는 이유', samples: '관측일 수', rmse: '직선과의 차이', network: '관측망', status: '값이 없는 이유', std: '표준편차', coherence: '일관성'
}

export interface Category { name: string; colours: Record<Scheme, Rgb> }
const list = (names: string[], colours: Record<Scheme, Rgb[]>): Category[] => names.map((name, index) => ({ name, colours: { light: colours.light[index]!, dark: colours.dark[index]! } }))
/** 크기가 아니라 갈래를 보여주는 층. 색만으로 뜻을 전하지 않도록 이름을 함께 쓴다. */
export const CATEGORIES: Partial<Record<LayerName, Category[]>> = {
  network: list(NETWORK_ORDER.map((name) => NETWORKS[name].name), NETWORK_COLOURS),
  support: list(SUPPORT_ORDER.map((name) => SUPPORTS[name].name), SUPPORT_COLOURS),
  status: list(VELOCITY_ORDER.map((name) => VELOCITY_STATES[name].name), STATUS_COLOURS)
}

/** 값이 없는 칸의 이유. 저장된 지도는 원본에서 이유를 읽기 전이거나 원본이 없으면 아는 만큼만 말한다. */
export function whyEmpty(source: GridSource, row: number, column: number): string | null {
  const support = source.at('support', row, column), status = source.at('status', row, column), network = source.at('network', row, column), samples = source.at('samples', row, column)
  if (support) return SUPPORTS[SUPPORT_ORDER[support]!].name
  if (status !== null) return VELOCITY_STATES[VELOCITY_ORDER[status]!].name
  if (network !== null && !NETWORKS[NETWORK_ORDER[network]!].usable) return NETWORKS[NETWORK_ORDER[network]!].name
  return samples ? `관측일 ${samples}개로 부족` : null
}

/** 층마다 값을 읽는 말. */
export function wording(layer: LayerName, value: number, unit: string): string {
  const category = CATEGORIES[layer]?.[value]
  if (category) return category.name
  if (layer === 'samples') return `관측일 ${value}개`
  if (layer === 'rmse') return `직선과 ${num(value, 2)} mm 차이`
  if (layer === 'std') return `원본 표준편차 ${num(value, 2)} ${unitName(unit)}`
  if (layer === 'coherence') return `일관성 ${num(value, 2)}`
  return `${signed(value, 2)} ${unitName(unit)}`
}
