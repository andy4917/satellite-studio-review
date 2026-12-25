import type { AnyGrid } from './grid'
import { isGeographic, metresPerCell } from './grid'
import { windowsOf, type Window } from './atlas'

interface LandPlan { rows: number; columns: number; row: number; column: number; step: number; margin: number }

const AROUND = 0.12, LEAST_AROUND = 6
const WINDOWS = 2

export function detailOf(dem: AnyGrid, grid: AnyGrid): number {
  const own = metresPerCell(dem), cell = metresPerCell(grid)!
  return own ? own / cell : 1
}
export function planOf(grid: AnyGrid, aspect: number, detail: number, most: number): LandPlan {
  const long = Math.max(grid.width, grid.height * aspect), margin = Math.max(long * AROUND, LEAST_AROUND * detail), wide = grid.width + margin * 2, tall = grid.height * aspect + margin * 2
  const step = Math.max(detail, Math.max(wide, tall) / (Math.floor(Math.sqrt(most)) * WINDOWS))
  return { rows: Math.max(2, Math.floor(tall / step)), columns: Math.max(2, Math.floor(wide / step)), row: -margin / aspect, column: -margin, step, margin }
}
export const targetOf = (grid: AnyGrid, { rows, columns, row, column, step }: LandPlan, aspect: number) => ({
  height: rows, width: columns, epsg: grid.epsg!, xFirst: grid.xFirst + column * grid.xStep, yFirst: grid.yFirst + row * grid.yStep, xStep: grid.xStep * step, yStep: grid.yStep * step / aspect
})
export const onEarth = (grid: AnyGrid, target: ReturnType<typeof targetOf>) => !isGeographic(grid) || Math.abs(target.yFirst) <= 90 && Math.abs(target.yFirst + target.yStep * target.height) <= 90 && Math.abs(target.xFirst) <= 180 && Math.abs(target.xFirst + target.xStep * target.width) <= 180

export const EMPHASES = [1, 2, 3, 5] as const
const VISIBLE = 0.06, FOOT = 0.035
const emphasisFor = (relief: number, across: number) => EMPHASES.find((times) => relief * times >= across * VISIBLE) ?? EMPHASES.at(-1)!

export class Land {
  readonly plan: LandPlan
  readonly aspect: number
  readonly metres: number
  readonly heights: Float32Array
  low = Infinity
  high = -Infinity
  holes = 0
  constructor(plan: LandPlan, aspect: number, metres: number) { this.plan = plan; this.aspect = aspect; this.metres = metres; this.heights = new Float32Array(plan.rows * plan.columns).fill(NaN) }
  fill({ row, column, height, width }: Window, values: ArrayLike<number | null>) {
    for (let r = 0; r < height; r++) for (let c = 0; c < width; c++) {
      const value = values[r * width + c]
      if (value == null) { this.holes++; continue }
      this.heights[(row + r) * this.plan.columns + column + c] = value
      if (value < this.low) this.low = value
      if (value > this.high) this.high = value
    }
  }
  covers(rows: number, columns: number) {
    const { plan: { step, margin }, plan } = this, edge = Math.ceil(margin / step), across = Math.floor(columns / step), down = Math.floor(rows * this.aspect / step)
    for (let r = edge; r <= Math.min(plan.rows - 1, edge + down); r++) for (let c = edge; c <= Math.min(plan.columns - 1, edge + across); c++) if (!Number.isNaN(this.heights[r * plan.columns + c]!)) return true
    return false
  }
  get middle() { return (this.low + this.high) / 2 }
  get suggested() { const { rows, columns, step } = this.plan; return emphasisFor(this.high - this.low, Math.min(rows, columns) * step * this.metres) }
  /** 땅 모형의 두께. 가장 낮은 곳에서 바닥까지이고 단위는 칸이다. */
  get foot() { const { rows, columns, step } = this.plan; return Math.max(rows, columns) * step * FOOT }
  /** 칸마다의 기울기. 높이를 모르는 이웃은 제 높이로 본다. */
  slopes(): Float32Array {
    const { heights, metres, plan: { rows, columns, step } } = this, out = new Float32Array(heights.length * 2), per = 1 / (step * metres)
    for (let r = 0, i = 0; r < rows; r++) for (let c = 0; c < columns; c++, i++) {
      const own = heights[i]!
      if (Number.isNaN(own)) continue
      const read = (at: number, inside: boolean) => { const value = inside ? heights[at]! : NaN; return Number.isNaN(value) ? null : value }
      const along = (less: number | null, more: number | null) => less === null ? more === null ? 0 : (more - own) * per : more === null ? (own - less) * per : (more - less) * per / 2
      out[i * 2] = along(read(i - 1, c > 0), read(i + 1, c < columns - 1))
      out[i * 2 + 1] = along(read(i - columns, r > 0), read(i + columns, r < rows - 1))
    }
    return out
  }
  at(column: number, row: number): number | null {
    const { rows, columns, step } = this.plan, x = (column - this.plan.column) / step - 0.5, y = (row - this.plan.row) * this.aspect / step - 0.5
    if (!(x >= 0 && y >= 0 && x <= columns - 1 && y <= rows - 1)) return null
    const c = Math.min(columns - 2, Math.floor(x)), r = Math.min(rows - 2, Math.floor(y)), u = x - c, v = y - r, h = this.heights, i = r * columns + c
    const [a, b, d, e] = [h[i]!, h[i + 1]!, h[i + columns]!, h[i + columns + 1]!]
    // 화면의 면은 삼각형 두 개다. 고르는 자리와 보이는 자리가 같도록 같은 삼각형에서 읽는다.
    const height = u + v <= 1 ? a + (b - a) * u + (d - a) * v : e + (d - e) * (1 - u) + (b - e) * (1 - v)
    return Number.isNaN(height) ? null : height
  }
  static windows = (plan: LandPlan, most: number) => windowsOf(plan.rows, plan.columns, most)
}
