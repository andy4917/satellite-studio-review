export function elbow(scores: Array<{ k: number; sse: number }>): number {
  const first = scores[0]!, last = scores.at(-1)!
  let best = first.k, deepest = 0
  for (const { k, sse } of scores) {
    const depth = (first.sse - sse) * (last.k - first.k) - (first.sse - last.sse) * (k - first.k)
    if (depth > deepest) { deepest = depth; best = k }
  }
  return best
}

export function middle({ height: tall, width: wide }: { height: number; width: number }, most: number) {
  const across = Math.min(wide, Math.max(Math.floor(Math.sqrt(most)), Math.floor(most / tall))), down = Math.min(tall, Math.floor(most / across))
  return { row: Math.floor((tall - down) / 2), column: Math.floor((wide - across) / 2), height: down, width: across }
}

export function monthsBack(date: string, months: number): string {
  const [year, month, day] = date.split('-').map(Number) as [number, number, number], all = year * 12 + month - 1 - months, at = all % 12, back = Math.floor(all / 12)
  return `${back}-${String(at + 1).padStart(2, '0')}-${String(Math.min(day, new Date(Date.UTC(back, at + 1, 0)).getUTCDate())).padStart(2, '0')}`
}
