import type { Earth } from './earth'

/** 한 화소가 몇 미터일 때부터 보이는지와 글자의 크기, 이웃한 이름과 두는 간격. 앞에 있는 것이 먼저 자리를 잡는다. */
const KINDS = {
  metro: { from: Infinity, size: 14, weight: 650, gap: 10, quiet: false },
  city: { from: 400, size: 13, weight: 600, gap: 10, quiet: false },
  district: { from: 160, size: 12, weight: 600, gap: 10, quiet: false },
  town: { from: 110, size: 12, weight: 500, gap: 12, quiet: false },
  isle: { from: 80, size: 12, weight: 500, gap: 12, quiet: true },
  river: { from: 45, size: 11.5, weight: 500, gap: 14, quiet: true },
  peak: { from: 45, size: 11.5, weight: 500, gap: 14, quiet: true },
  village: { from: 14, size: 11.5, weight: 500, gap: 14, quiet: true }
}
type Kind = keyof typeof KINDS
type Style = (typeof KINDS)[Kind]
export interface Named { list: Name[]; metres: number; home: boolean }
export interface Name { text: string; x: number; y: number; peak: boolean; style: Style }

/** 이름이 들어 있는 범위. 이 밖의 자료는 파일을 읽지 않는다. */
const KOREA = { west: 124, south: 33, east: 132, north: 38.7 }
const NEAR = 3, AROUND = 10_000

/** 자료 둘레의 한글 이름을 칸의 좌표로 옮긴다. 큰 이름이 앞에 온다. metres는 한 칸의 너비, home은 한글 이름이 있는 땅인지다. */
export async function namesOf(earth: Earth, rows: number, columns: number): Promise<Named> {
  const middle = earth.toEarth(columns / 2, rows / 2), beside = earth.toEarth(columns / 2 + 1, rows / 2), metres = 111_320 * Math.hypot((beside.x - middle.x) * Math.cos(middle.y * Math.PI / 180), beside.y - middle.y)
  if (middle.x < KOREA.west || middle.x > KOREA.east || middle.y < KOREA.south || middle.y > KOREA.north) return { list: [], metres, home: false }
  const { names } = (await import('../data/names.json')).default as unknown as { names: Record<Kind, Array<string | number>> }
  const wide = Math.max(Math.max(columns, rows) * NEAR, AROUND / metres), found: Name[] = []
  for (const kind of Object.keys(KINDS) as Kind[]) {
    const list = names[kind]
    for (let i = 0; i < list.length; i += 3) {
      const { x, y } = earth.toCell(Number(list[i + 1]) / 1e4, Number(list[i + 2]) / 1e4)
      if (x > -wide && x < columns + wide && y > -wide && y < rows + wide) found.push({ text: String(list[i]), x, y, peak: kind === 'peak', style: KINDS[kind] })
    }
  }
  return { list: found, metres, home: true }
}
