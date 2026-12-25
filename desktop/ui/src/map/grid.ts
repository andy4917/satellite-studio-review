import { num } from '../engine/text'

export interface AnyGrid { height: number; width: number; epsg?: number | null; xFirst: number; yFirst: number; xStep: number; yStep: number; xUnit?: string | null; yUnit?: string | null }
export const isGeographic = (grid: AnyGrid) => grid.epsg === 4326 || grid.epsg === 4979 || /^deg/i.test(grid.xUnit ?? '')
const middle = (grid: AnyGrid) => grid.yFirst + grid.yStep * grid.height / 2
const squeeze = (grid: AnyGrid) => isGeographic(grid) ? Math.max(0.05, Math.cos(middle(grid) * Math.PI / 180)) : 1
export const aspectOf = (grid: AnyGrid) => Math.abs(grid.yStep / (grid.xStep * squeeze(grid)))
export const RULER = { top: 22, left: 38 }
export interface Insets { left: number; top: number; right: number; bottom: number }
export const roomOf = (width: number, height: number, { left, top, right, bottom }: Insets) => ({ x: left + RULER.left, y: top + RULER.top, w: Math.max(80, width - left - right - RULER.left), h: Math.max(80, height - top - bottom - RULER.top) })
export interface Shape { rows: number; columns: number; aspect: number }
export const shapeOf = (grid: AnyGrid): Shape => ({ rows: grid.height, columns: grid.width, aspect: aspectOf(grid) })
export const fitIn = ({ w, h }: { w: number; h: number }, { rows, columns, aspect }: Shape) => Math.min(w / columns, h / (rows * aspect), Math.min(260, Math.max(148, Math.min(w, h) * 0.5)) / Math.max(1, aspect))
/** 좌표가 미터라고 확실히 아는 좌표계. UTM, 한국의 투영 좌표계, 유럽 UTM, 극지방이다. 피트를 쓰는 좌표계도 있어 모르는 번호는 넘겨짚지 않는다. */
const METRES: Array<[number, number]> = [[32601, 32660], [32701, 32760], [5167, 5188], [2096, 2098], [25828, 25838], [3031, 3031], [3413, 3413]]
export function metresPerCell(grid: AnyGrid): number | null {
  if (isGeographic(grid)) return Math.abs(grid.xStep) * 111_320 * squeeze(grid)
  const { epsg, xUnit } = grid
  return /^m(et|$)/i.test(xUnit ?? '') || !xUnit && !!epsg && METRES.some(([from, to]) => epsg >= from && epsg <= to) ? Math.abs(grid.xStep) : null
}
export const distance = (metres: number) => metres >= 1000 ? `${num(metres / 1000, metres % 1000 ? 1 : 0)} km` : metres >= 1 ? `${num(metres, 0)} m` : `${num(metres * 100, 0)} cm`
export const coordinates = (x: number, y: number, geographic: boolean) => geographic ? `${num(Math.abs(y), 5)}°${y < 0 ? 'S' : 'N'} ${num(Math.abs(x), 5)}°${x < 0 ? 'W' : 'E'}` : `X ${num(x, 0)} Y ${num(y, 0)}`
export const centre = (grid: AnyGrid, row: number, column: number) => coordinates(grid.xFirst + (column + 0.5) * grid.xStep, grid.yFirst + (row + 0.5) * grid.yStep, isGeographic(grid))
