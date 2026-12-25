import type { Spot } from './camera'
import { num } from '../engine/text'
import { isGeographic, metresPerCell, type AnyGrid } from './grid'

/** 경도와 위도(도), 그리고 칸 단위의 열과 행 사이를 오간다. */
export interface Earth { toCell: (lon: number, lat: number) => Spot; toEarth: (column: number, row: number) => Spot }
interface Belt { lon: number; lat: number; scale: number; east: number; north: number }
interface Chart { to: (lon: number, lat: number) => Spot; from: (x: number, y: number) => Spot }

const RADIUS = 6378137, FLAT = 1 / 298.257222101, N = FLAT / (2 - FLAT), RAD = Math.PI / 180
const AROUND = RADIUS / (1 + N) * (1 + N ** 2 / 4 + N ** 4 / 64), SHAPE = 2 * Math.sqrt(N) / (1 + N)
const OUT = [N / 2 - 2 * N ** 2 / 3 + 5 * N ** 3 / 16, 13 * N ** 2 / 48 - 3 * N ** 3 / 5, 61 * N ** 3 / 240]
const BACK = [N / 2 - 2 * N ** 2 / 3 + 37 * N ** 3 / 96, N ** 2 / 48 + N ** 3 / 15, 17 * N ** 3 / 480]
const TILT = [2 * N - 2 * N ** 2 / 3 - 2 * N ** 3, 7 * N ** 2 / 3 - 8 * N ** 3 / 5, 56 * N ** 3 / 15]
const { asin, atan, atan2, atanh, cos, cosh, hypot, log, sin, sinh, tan } = Math

/** 가우스-크뤼거 투영(크뤼거 급수). UTM과 한국의 투영 좌표계가 모두 이 식이다. */
function transverse({ lon: lon0, lat: lat0, scale, east, north }: Belt): Chart {
  const reach = scale * AROUND
  const raw = (lon: number, lat: number) => {
    const s = sin(lat * RAD), t = sinh(atanh(s) - SHAPE * atanh(SHAPE * s)), d = (lon - lon0) * RAD, xi = atan2(t, cos(d)), eta = atanh(sin(d) / hypot(1, t))
    return { x: eta + OUT.reduce((sum, a, j) => sum + a * cos(2 * (j + 1) * xi) * sinh(2 * (j + 1) * eta), 0), y: xi + OUT.reduce((sum, a, j) => sum + a * sin(2 * (j + 1) * xi) * cosh(2 * (j + 1) * eta), 0) }
  }
  const zero = raw(lon0, lat0).y
  return {
    to: (lon, lat) => { const { x, y } = raw(lon, lat); return { x: east + reach * x, y: north + reach * (y - zero) } },
    from: (x, y) => {
      const xi = (y - north) / reach + zero, eta = (x - east) / reach
      const u = xi - BACK.reduce((sum, b, j) => sum + b * sin(2 * (j + 1) * xi) * cosh(2 * (j + 1) * eta), 0), v = eta - BACK.reduce((sum, b, j) => sum + b * cos(2 * (j + 1) * xi) * sinh(2 * (j + 1) * eta), 0)
      const chi = asin(sin(u) / cosh(v))
      return { x: lon0 + atan2(sinh(v), cos(u)) / RAD, y: (chi + TILT.reduce((sum, d, j) => sum + d * sin(2 * (j + 1) * chi), 0)) / RAD }
    }
  }
}
const DEGREES: Chart = { to: (x, y) => ({ x, y }), from: (x, y) => ({ x, y }) }
const MERCATOR: Chart = {
  to: (lon, lat) => ({ x: RADIUS * lon * RAD, y: RADIUS * log(tan(Math.PI / 4 + lat * RAD / 2)) }),
  from: (x, y) => ({ x: x / RADIUS / RAD, y: atan(sinh(y / RADIUS)) / RAD })
}
const KOREA: Record<number, Belt> = Object.fromEntries([
  [5179, 127.5, 0.9996, 1e6, 2e6],
  [5180, 125, 1, 2e5, 5e5], [5181, 127, 1, 2e5, 5e5], [5182, 127, 1, 2e5, 5.5e5], [5183, 129, 1, 2e5, 5e5], [5184, 131, 1, 2e5, 5e5],
  [5185, 125, 1, 2e5, 6e5], [5186, 127, 1, 2e5, 6e5], [5187, 129, 1, 2e5, 6e5], [5188, 131, 1, 2e5, 6e5]
].map(([epsg, lon, scale, east, north]) => [epsg, { lon, lat: 38, scale, east, north }]))
const ZONED: Array<{ from: number; to: number; first: number; north: number }> = [
  { from: 32601, to: 32660, first: 1, north: 0 }, { from: 32701, to: 32760, first: 1, north: 1e7 }, { from: 25828, to: 25838, first: 28, north: 0 }
]

function chartOf(grid: AnyGrid): Chart | null {
  if (isGeographic(grid)) return DEGREES
  const { epsg } = grid
  if (!epsg || metresPerCell(grid) === null && epsg !== 3857) return null
  if (epsg === 3857) return MERCATOR
  if (KOREA[epsg]) return transverse(KOREA[epsg])
  const zone = ZONED.find(({ from, to }) => epsg >= from && epsg <= to)
  return zone ? transverse({ lon: (zone.first + epsg - zone.from) * 6 - 183, lat: 0, scale: 0.9996, east: 5e5, north: zone.north }) : null
}
const degrees = ({ x, y }: Spot) => `${num(Math.abs(y), 5)}°${y < 0 ? 'S' : 'N'} ${num(Math.abs(x), 5)}°${x < 0 ? 'W' : 'E'}`
/** 칸의 가운데가 어디인지 위도와 경도로 적는다. 바꾸는 식을 모르는 좌표계는 자료의 좌표를 그대로 적는다. */
export function whereIs(grid: AnyGrid, earth: Earth | null, row: number, column: number): string {
  const { xFirst, yFirst, xStep, yStep } = grid
  return earth ? degrees(earth.toEarth(column + 0.5, row + 0.5)) : `X ${num(xFirst + (column + 0.5) * xStep, 0)} Y ${num(yFirst + (row + 0.5) * yStep, 0)}`
}
export function earthOf(grid: AnyGrid): Earth | null {
  const chart = chartOf(grid), { xFirst, yFirst, xStep, yStep } = grid
  if (!chart) return null
  const earth: Earth = {
    toCell: (lon, lat) => { const { x, y } = chart.to(lon, lat); return { x: (x - xFirst) / xStep, y: (y - yFirst) / yStep } },
    toEarth: (column, row) => chart.from(xFirst + column * xStep, yFirst + row * yStep)
  }
  const middle = earth.toEarth(grid.width / 2, grid.height / 2)
  return Math.abs(middle.x) <= 180 && Math.abs(middle.y) < 85 ? earth : null
}
