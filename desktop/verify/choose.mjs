// 앱이 스스로 고르는 값(나눌 구역 수, 열 영역, 몇 달 앞의 날짜)과 지도의 칸을 텍스처와 창에 나누는 규칙을 Lean 모델과 견준다. LEAN에 lean 실행 파일을 적거나 PATH에 둔다. 없으면 실패로 끝난다.
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { atlasOf, texelOf, TILE, windowsOf } from '../ui/src/map/atlas.ts'
import { elbow, middle, monthsBack } from '../ui/src/state/choose.ts'
import { check, finish, plan } from './checks.mjs'

plan(['증명이 허용한 공리만 씀', '임의의 큰 값에서도 비교한 구역 수 가운데서 고름', '짧은 구역 줄과 작은 격자의 모든 경우가 모델과 같음', '텍스처의 자리와 몇 달 앞의 날짜가 모델과 같음', '임의의 격자에서도 텍스처의 자리가 겹치지 않고 안에 있음', '임의의 격자에서도 창이 모든 칸을 한 번씩 덮고 한도를 넘지 않음', '임의의 큰 격자에서도 자료 안이고 한도를 넘지 않음', '한도가 없으면 전체를 엶'])
const { stdout = '', stderr = '', error } = spawnSync(process.env.LEAN || 'lean', ['--run', fileURLToPath(new URL('proof/Choose.lean', import.meta.url))], { encoding: 'utf8', maxBuffer: 1 << 26 }), said = `${stdout}\n${stderr}`
const axioms = [...said.matchAll(/'Choose\.(\w+)' depends on axioms: \[([^\]]*)\]/g)], allowed = ['propext', 'Classical.choice', 'Quot.sound']
check('증명이 허용한 공리만 씀', ['elbow_offered', 'elbow_deepest', 'middle_fits', 'middle_whole', 'texel_unique', 'texel_inside', 'window_once', 'window_fits', 'back_exact'].every((name) => axioms.some((found) => found[1] === name)) && axioms.every((found) => found[2].split(', ').every((name) => allowed.includes(name))) && !/error|sorry/.test(said), error?.message ?? axioms.map((found) => found[1]).join())
let seen = 0, others = 0; const wrong = [], apart = []
for (const text of stdout.split(/\r?\n/)) {
  const [kind, input, want] = text.split(' ')
  if (kind === 't' || kind === 'b') {
    const [a, b, c, d] = input.split(',').map(Number), two = (value) => String(value).padStart(2, '0'), at = kind === 't' ? texelOf(c, d, a * TILE, b) : null
    others++; if ((at ? [at.x, at.y].join() : monthsBack(`${a}-${two(b)}-${two(c)}`, d).split('-').map(Number).join()) !== want) apart.push(text)
  }
  if (kind !== 'e' && kind !== 'm') continue
  const [height, width, most] = input.split(',').map(Number), { row, column, ...size } = kind === 'm' ? middle({ height, width }, most) : {}
  const got = kind === 'm' ? [row, column, size.height, size.width].join() : String(elbow(input.split(',').map((sse, i) => ({ k: i + 2, sse: Number(sse) }))))
  seen++; if (got !== want) wrong.push(`${text} / ${got}`)
}
check('짧은 구역 줄과 작은 격자의 모든 경우가 모델과 같음', seen === 3905 + 14 * 14 * 60 && !wrong.length, `${seen}줄, 어긋남 ${wrong.slice(0, 3).join('; ') || '없음'}`)
check('텍스처의 자리와 몇 달 앞의 날짜가 모델과 같음', others === 8 * 4 * 21 + 8 * (4 * 12 * 5 - 4 * 4 - 2 * 3 - 2 * 2) && !apart.length, `${others}줄, 어긋남 ${apart.slice(0, 3).join('; ') || '없음'}`)
let seed = 7, picks = 0, spills = 0; const rand = () => (seed = seed * 48271 % 2147483647) / 2147483647
for (let i = 0; i < 20000; i++) {
  const scores = Array.from({ length: 1 + Math.floor(rand() * 49) }, () => rand() * 10 ** (rand() * 12)).sort((a, b) => b - a).map((sse, at) => ({ k: at + 2, sse })), k = elbow(scores)
  if (!scores.some((score) => score.k === k)) picks++
  const height = 1 + Math.floor(rand() * 40000), width = 1 + Math.floor(rand() * 40000), most = 1 + Math.floor(rand() * 5e7), w = middle({ height, width }, most)
  if (!(w.height > 0 && w.width > 0 && w.row >= 0 && w.column >= 0 && w.row + w.height <= height && w.column + w.width <= width && w.height * w.width <= most)) spills++
}
check('임의의 큰 값에서도 비교한 구역 수 가운데서 고름', picks === 0, `20000번 가운데 ${picks}번 벗어남`); check('임의의 큰 격자에서도 자료 안이고 한도를 넘지 않음', spills === 0, `20000번 가운데 ${spills}번 벗어남`)
const all = middle({ height: 5, width: 4 }, Infinity); check('한도가 없으면 전체를 엶', all.row === 0 && all.column === 0 && all.height === 5 && all.width === 4, JSON.stringify(all))
let overlaps = 0, gaps = 0
for (let i = 0; i < 300; i++) {
  const rows = 1 + Math.floor(rand() * 1400), columns = 1 + Math.floor(rand() * 1400), side = TILE * (3 + Math.floor(rand() * 9)), atlas = atlasOf(rows, columns, side), used = new Set()
  if (!atlas) { if (Math.ceil(rows / TILE) * Math.ceil(columns / TILE) <= (side / TILE) ** 2) overlaps++; continue }
  if (atlas.width > side || atlas.height > side) overlaps++
  for (let r = 0; r < rows; r += 37) for (let c = 0; c < columns; c += 41) { const { x, y } = texelOf(r, c, columns, atlas.across), key = y * 65536 + x; if (used.has(key) || x >= atlas.width || y >= atlas.height) overlaps++; used.add(key) }
  const most = 1 + Math.floor(rand() * 65536), tall = 1 + Math.floor(rand() * 300), wide = 1 + Math.floor(rand() * 300), hits = new Uint8Array(tall * wide), windows = most < 40 ? [] : windowsOf(tall, wide, most)
  for (const { row, column, height, width } of windows) { if (height * width > most) gaps++; for (let r = row; r < row + height; r++) for (let c = column; c < column + width; c++) hits[r * wide + c]++ }
  if (windows.length && hits.some((times) => times !== 1)) gaps++
}
check('임의의 격자에서도 텍스처의 자리가 겹치지 않고 안에 있음', overlaps === 0, `300번 가운데 ${overlaps}번 벗어남`); check('임의의 격자에서도 창이 모든 칸을 한 번씩 덮고 한도를 넘지 않음', gaps === 0, `300번 가운데 ${gaps}번 벗어남`)
finish()
