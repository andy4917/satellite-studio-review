import { TILE, type Window } from './atlas'

export interface Tile extends Window { index: number }
export type Plane = Float32Array | Float64Array
export type Chunk = Plane | Uint8Array | Uint16Array
export type Samples = ArrayLike<number | null>

interface Histogram { far: number; centred: boolean; bins: number[] }

function accumulate({ bins, far, centred }: Histogram, value: number, count: number) {
  if (Number.isNaN(value)) return
  const part = centred ? (value / far + 1) / 2 : value / far
  bins[Math.max(0, Math.min(bins.length - 1, Math.floor(part * bins.length)))]! += count
}

const EMPTY = Float32Array.of(NaN)
const FLOAT64_CELLS = 1_000_000
const SAMPLE_TARGET = 40_000

export function tileAt(index: number, rows: number, columns: number): Tile {
  const across = Math.ceil(columns / TILE)
  const row = Math.floor(index / across) * TILE, column = index % across * TILE
  return { index, row, column, height: Math.min(TILE, rows - row), width: Math.min(TILE, columns - column) }
}

export class TilePlane {
  readonly length: number
  readonly blocks: (Chunk | undefined)[] = []
  private readonly across: number
  private readonly precision: Float32ArrayConstructor | Float64ArrayConstructor
  private sampled: number | undefined
  private populated = 0
  private revision = 0
  private readonly maxima: number[] = []
  private distribution: Histogram | undefined
  private readonly height: number
  private readonly width: number

  get peak() { return this.maxima.reduce((peak, v) => Math.max(peak, v), -1) }
  get count() { return this.populated }
  get version() { return this.revision }
  get complete() { return this.count === this.across * Math.ceil(this.height / TILE) }
  get singlePrecision() { return this.precision === Float32Array }

  constructor(height: number, width: number) {
    this.height = height
    this.width = width
    this.length = width * height
    this.across = Math.ceil(width / TILE)
    this.precision = this.length > FLOAT64_CELLS ? Float32Array : Float64Array
  }

  store(tile: Tile, values: Samples) {
    const n = values.length, first = values[0] ?? NaN
    let same = true, unsigned = true, max = -1
    for (let i = 0; i < n; i++) {
      const value = values[i] ?? NaN
      if (!Object.is(value, first)) same = false
      if (!Number.isInteger(value) || value < 0 || Object.is(value, -0)) unsigned = false
      if (Math.abs(value) > max) max = Math.abs(value)
    }
    const Storage = !unsigned ? this.precision : max <= 0xff ? Uint8Array : max <= 0xffff ? Uint16Array : this.precision
    const size = same ? 1 : n
    if (this.blocks[tile.index]) this.distribution = undefined
    else this.populated++
    if (values instanceof Storage && size === n) this.blocks[tile.index] = values
    else {
      const data = new Storage(size)
      for (let i = 0; i < size; i++) data[i] = values[i] ?? NaN
      this.blocks[tile.index] = data
    }
    this.maxima[tile.index] = max
    this.revision++
    if (this.distribution) this.visitBlock(tile.index, this.blocks[tile.index]!, (value, count) => accumulate(this.distribution!, value, count))
    this.sampled = undefined
  }

  get(row: number, column: number): number {
    if (row < 0 || column < 0 || row >= this.height || column >= this.width) return NaN
    const block = this.blocks[Math.floor(row / TILE) * this.across + Math.floor(column / TILE)]
    if (!block) return NaN
    if (block.length === 1) return block[0]!
    const stride = Math.min(TILE, this.width - (column - column % TILE))
    return block[row % TILE * stride + column % TILE]!
  }

  private visitBlock(index: number, block: Chunk, take: (value: number, count: number) => void) {
    if (block.length === 1) {
      const { width, height } = tileAt(index, this.height, this.width)
      take(block[0]!, width * height)
    } else for (let j = 0; j < block.length; j++) take(block[j]!, 1)
  }

  visit(take: (value: number, count: number) => void) {
    this.blocks.forEach((block, i) => { if (block) this.visitBlock(i, block, take) })
  }

  histogram(size: number, far: number, centred: boolean) {
    const cached = this.distribution
    if (cached && cached.bins.length === size && cached.far === far && cached.centred === centred) return cached.bins.slice()
    const distribution = { far, centred, bins: new Array<number>(size).fill(0) }
    this.visit((value, count) => accumulate(distribution, value, count))
    this.distribution = distribution
    return distribution.bins.slice()
  }

  rows(write: (data: Chunk, index: number, from: number, size: number) => void) {
    for (let row = 0; row < this.height; row++) {
      const start = Math.floor(row / TILE) * this.across
      for (let column = 0, tile = start; column < this.width; column += TILE, tile++) {
        const size = Math.min(TILE, this.width - column)
        write(this.blocks[tile] ?? EMPTY, row * this.width + column, row % TILE * size, size)
      }
    }
  }

  magnitude(): number {
    if (this.sampled !== undefined) return this.sampled
    const step = Math.max(1, Math.floor(this.length / SAMPLE_TARGET)), sizes: number[] = []
    for (let i = 0; i < this.length; i += step) {
      const value = this.get(Math.floor(i / this.width), i % this.width)
      if (!Number.isNaN(value)) sizes.push(Math.abs(value))
    }
    sizes.sort((a, b) => a - b)
    return this.sampled = (sizes.length < 200 ? sizes.at(-1) : sizes[Math.floor(sizes.length * 0.98)]) ?? 0
  }

  extremes(): [number, number] {
    let low = -1, high = -1, min = 0, max = 0
    this.blocks.forEach((block, i) => {
      if (!block) return
      const tile = tileAt(i, this.height, this.width)
      for (let j = 0; j < block.length; j++) {
        const v = block[j]!
        if (!(v < 0 && v <= min || v > 0 && v >= max)) continue
        const index = (tile.row + Math.floor(j / tile.width)) * this.width + tile.column + j % tile.width
        if (v < min || v === min && index < low) { min = v; low = index }
        if (v > max || v === max && index < high) { max = v; high = index }
      }
    })
    return [low, high]
  }

  dense(): Plane {
    const out = new this.precision(this.length)
    this.rows((data, at, from, size) => {
      if (data.length === 1) out.fill(data[0]!, at, at + size)
      else out.set(data.subarray(from, from + size), at)
    })
    return out
  }
}
