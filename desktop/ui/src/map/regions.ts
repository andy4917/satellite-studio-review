export interface Outline { labels: Int32Array; edges: number[]; tags: Array<{ label: number; cell: number }> }

export function outlineOf(labels: Int32Array, rows: number, columns: number): Outline {
  const edges: number[] = [], sums = new Map<number, { row: number; column: number; n: number; best: number; distance: number }>()
  for (let row = 1; row < rows; row++) for (let column = 0, from = -1; column <= columns; column++) {
    const split = column < columns && labels[(row - 1) * columns + column] !== labels[row * columns + column]
    if (split && from < 0) from = column
    else if (!split && from >= 0) { edges.push(from, row, column, row); from = -1 }
  }
  for (let column = 1; column < columns; column++) for (let row = 0, from = -1; row <= rows; row++) {
    const split = row < rows && labels[row * columns + column - 1] !== labels[row * columns + column]
    if (split && from < 0) from = row
    else if (!split && from >= 0) { edges.push(column, from, column, row); from = -1 }
  }
  for (let i = 0; i < labels.length; i++) if (labels[i]) {
    const sum = sums.get(labels[i]!) ?? { row: 0, column: 0, n: 0, best: -1, distance: Infinity }
    sum.row += Math.floor(i / columns); sum.column += i % columns; sum.n++
    sums.set(labels[i]!, sum)
  }
  for (let i = 0; i < labels.length; i++) if (labels[i]) {
    const sum = sums.get(labels[i]!)!, distance = (Math.floor(i / columns) - sum.row / sum.n) ** 2 + (i % columns - sum.column / sum.n) ** 2
    if (distance < sum.distance) { sum.distance = distance; sum.best = i }
  }
  return { labels, edges, tags: [...sums].map(([label, sum]) => ({ label, cell: sum.best })) }
}

export function notesOf(grid: string[], across: number, need: (text: string) => number): Array<{ column: number; row: number; text: string }> {
  const seen = new Uint8Array(grid.length), list: Array<{ column: number; row: number; text: string }> = []
  for (let i = 0; i < grid.length; i++) {
    if (!grid[i] || seen[i]) continue
    const text = grid[i]!, stack = [i], part: number[] = [], wide = need(text)
    seen[i] = 1
    while (stack.length) {
      const at = stack.pop()!, c = at % across
      part.push(at)
      for (const next of [c ? at - 1 : -1, c < across - 1 ? at + 1 : -1, at - across, at + across]) if (next >= 0 && next < grid.length && !seen[next] && grid[next] === text) { seen[next] = 1; stack.push(next) }
    }
    if (part.length < wide * 3) continue
    const middle = part.reduce((sum, at) => sum + Math.floor(at / across), 0) / part.length, inside = new Set(part)
    let best: { column: number; row: number; far: number } | null = null
    for (const from of part) {
      if (from % across && inside.has(from - 1)) continue
      let to = from
      while ((to + 1) % across && inside.has(to + 1)) to++
      const at = Math.floor((from + to) / 2), row = Math.floor(from / across), far = Math.abs(row - middle)
      if (to - from + 1 >= wide && inside.has(at - across) && inside.has(at + across) && (!best || far < best.far)) best = { column: (from % across + to % across + 1) / 2, row: row + 0.5, far }
    }
    if (best) list.push({ column: best.column, row: best.row, text })
  }
  return list
}
