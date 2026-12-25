export const TILE = 256

export function atlasOf(rows: number, columns: number, side: number): { across: number; width: number; height: number } | null {
  const tiles = Math.ceil(rows / TILE) * Math.ceil(columns / TILE), across = Math.min(tiles, Math.floor(side / TILE)), down = Math.ceil(tiles / Math.max(1, across))
  if (!across || down * TILE > side) return null
  return { across, width: across === 1 ? Math.min(TILE, columns) : across * TILE, height: down === 1 ? Math.min(TILE, rows) : down * TILE }
}
/** 칸이 놓인 텍스처의 자리. 셰이더의 spot()과 같은 식이다. */
export function texelOf(row: number, column: number, columns: number, across: number): { x: number; y: number } {
  const index = Math.floor(row / TILE) * Math.ceil(columns / TILE) + Math.floor(column / TILE)
  return { x: index % across * TILE + column % TILE, y: Math.floor(index / across) * TILE + row % TILE }
}

export interface Window { row: number; column: number; height: number; width: number }
export function windowsOf(rows: number, columns: number, most: number): Window[] {
  const side = Math.max(1, Math.floor(Math.sqrt(most))), list: Window[] = []
  for (let row = 0; row < rows; row += side) for (let column = 0; column < columns; column += side) list.push({ row, column, height: Math.min(side, rows - row), width: Math.min(side, columns - column) })
  return list
}
