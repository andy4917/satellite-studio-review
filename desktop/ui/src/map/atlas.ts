export const TILE = 256
export const TILE_CELLS = TILE * TILE

export function atlasOf(rows: number, columns: number, side: number): { across: number; width: number; height: number } | null {
  const tiles = Math.ceil(rows / TILE) * Math.ceil(columns / TILE), across = Math.min(tiles, Math.floor(side / TILE)), down = Math.ceil(tiles / Math.max(1, across))
  if (!across || down * TILE > side) return null
  return { across, width: across === 1 ? Math.min(TILE, columns) : across * TILE, height: down === 1 ? Math.min(TILE, rows) : down * TILE }
}

export function slotOrigin(index: number, across: number) {
  return { x: index % across * TILE, y: Math.floor(index / across) * TILE }
}

export function texelOf(row: number, column: number, columns: number, across: number): { x: number; y: number } {
  const index = Math.floor(row / TILE) * Math.ceil(columns / TILE) + Math.floor(column / TILE)
  const { x, y } = slotOrigin(index, across)
  return { x: x + column % TILE, y: y + row % TILE }
}

export interface Window { row: number; column: number; height: number; width: number }
export function windowsOf(rows: number, columns: number, most: number): Window[] {
  const side = Math.max(1, Math.floor(Math.sqrt(most))), list: Window[] = []
  for (let row = 0; row < rows; row += side) for (let column = 0; column < columns; column += side) list.push({ row, column, height: Math.min(side, rows - row), width: Math.min(side, columns - column) })
  return list
}

export class TileSlots {
  readonly address: Int32Array
  readonly fixed: Float32Array
  get count() { return this.next }
  private next = 0

  constructor(count: number) {
    this.address = new Int32Array(count).fill(-1)
    this.fixed = new Float32Array(count).fill(NaN)
  }

  assign(index: number): number {
    this.fixed[index] = NaN
    if (this.address[index] === -1) this.address[index] = this.next++
    return this.address[index]!
  }
}

export function sheetSize(across: number, width: number, height: number, slots: number) {
  return { width: Math.min(width, slots * TILE), height: Math.min(height, Math.ceil(slots / across) * TILE) }
}
