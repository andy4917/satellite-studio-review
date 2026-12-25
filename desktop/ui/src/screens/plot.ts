export function ticks(low: number, high: number, wanted: number): number[] {
  if (!(high > low)) return [low]
  const rough = (high - low) / Math.max(1, wanted), power = 10 ** Math.floor(Math.log10(rough))
  const step = [1, 2, 5, 10].map((n) => n * power).find((n) => n >= rough) ?? rough
  const list: number[] = []
  for (let value = Math.ceil(low / step - 1e-9) * step; value <= high + step * 1e-6; value += step) list.push(Math.abs(value) < step * 1e-6 ? 0 : value)
  return list
}
export const dayOf = (time: number) => new Date(time).toISOString().slice(0, 10)
export const ms = (date: string) => Date.parse(`${date}T00:00:00Z`)
export function line(points: Array<[number, number] | null>): string {
  let path = '', drawing = false
  for (const point of points) { if (!point) { drawing = false; continue } path += `${drawing ? 'L' : 'M'}${point[0].toFixed(1)} ${point[1].toFixed(1)}`; drawing = true }
  return path
}
