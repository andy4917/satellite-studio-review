import { execFile } from 'node:child_process'
import { registerHooks } from 'node:module'
import { extname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { atlasOf, texelOf, TILE, windowsOf } from '../ui/src/map/atlas.ts'
import { elbow, middle, monthsBack } from '../ui/src/state/choose.ts'
import { compareRanks } from './rank.mjs'
import { compareTiles } from './tiles.mjs'
import { compareHistory } from './history.mjs'
import { check, finish, plan } from './checks.mjs'

registerHooks({ resolve: (name, context, next) => next(name.startsWith('.') && !extname(name) ? `${name}.ts` : name, context) })
const { bySize, drawnRows, holding, reach } = await import('../ui/src/screens/rows.ts'), { distinguish } = await import('../ui/src/screens/names.ts'), { chartOf, deepOf, navOf, sideOf } = await import('../ui/src/ui/room.ts')

const tiles = '지도 조각 저장과 정렬이 원래 값과 위치를 보존함'
plan([tiles, '기록의 선택 지점·조건·조회가 모델과 같음', '원본 정밀도와 동률 순서를 보존한 표가 모델과 같음', '증명이 허용한 공리만 씀', '임의의 큰 값에서도 비교한 구역 수 가운데서 고름', '짧은 구역 줄과 작은 격자의 모든 경우가 모델과 같음', '텍스처의 자리와 몇 달 앞의 날짜가 모델과 같음', '임의의 격자에서도 텍스처의 자리가 겹치지 않고 안에 있음', '임의의 격자에서도 창이 모든 칸을 한 번씩 덮고 한도를 넘지 않음', '임의의 큰 격자에서도 자료 안이고 한도를 넘지 않음', '한도가 없으면 전체를 엶', '표의 자리와 창 크기의 규칙을 증명한 공리만 씀', '표의 자리와 창 크기에 따른 자리가 모델과 같음', '큰 값부터의 차례가 하나씩 견준 차례와 같음', '이름과 조건이 다른 기록은 덧붙인 글도 다름'])
const lean = (name) => new Promise((done) => execFile(process.env.LEAN || 'lean', ['--run', fileURLToPath(new URL(`proof/${name}.lean`, import.meta.url))], { encoding: 'utf8', maxBuffer: 1 << 26 }, (error, stdout = '', stderr = '') => done({ error, stdout, said: `${stdout}\n${stderr}` })))
const [{ stdout, said, error }, room] = await Promise.all([lean('Choose'), lean('Room')])
const allowed = ['propext', 'Classical.choice', 'Quot.sound'], proved = (said) => [...said.matchAll(/'\w+\.(\w+)' depends on axioms: \[([^\]]*)\]/g)]
const sound = ({ said, error }, names) => { const axioms = proved(said); return !error && names.every((name) => axioms.some((found) => found[1] === name)) && axioms.every((found) => found[2].split(', ').every((name) => allowed.includes(name))) && !/error|sorry/.test(said) }
check('증명이 허용한 공리만 씀', sound({ said, error }, ['elbow_offered', 'elbow_deepest', 'middle_fits', 'middle_whole', 'texel_unique', 'texel_inside', 'window_once', 'window_fits', 'back_exact']), error?.message ?? proved(said).map((found) => found[1]).join())
check('표의 자리와 창 크기의 규칙을 증명한 공리만 씀', sound(room, ['reach_shows', 'reach_stays', 'reach_inside', 'drawn_covers', 'holding_has', 'middle_least', 'middle_grows', 'steps_small', 'chart_stays', 'shown_apart']), room.error?.message ?? proved(room.said).map((found) => found[1]).join())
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
const RULES = {
  r: (top, room, row, rows) => [reach(top, room, row, rows)], d: (top, room, rows) => Object.values(drawnRows(top, room, rows)), h: (base, rank, total, most) => [holding(base, rank, total, most)],
  w: (width) => [navOf(width, false), navOf(width, true), sideOf(width, false), sideOf(width, true)], g: (height) => [deepOf(height), chartOf(height - 500)]
}
const lines = room.stdout.split(/\r?\n/).filter((text) => /^[rdhwg] /.test(text)), strays = lines.filter((text) => { const [kind, input, want] = text.split(' '); return RULES[kind](...input.split(',').map(Number)).join() !== want })
check('표의 자리와 창 크기에 따른 자리가 모델과 같음', lines.length === 20029 && !strays.length, `${lines.length}줄, 어긋남 ${strays.slice(0, 3).join('; ') || '없음'}`)
let shuffled = 0, alike = 0
for (let i = 0; i < 400; i++) {
  const plane = Float32Array.from({ length: 1 + Math.floor(rand() * 90) }, () => { const kind = rand(); return kind < 0.15 ? NaN : kind < 0.25 ? 0 : kind < 0.3 ? -0 : kind < 0.33 ? -Infinity : Math.round(rand() * 40 - 20) / (rand() < 0.5 ? 1 : 1e30) })
  const size = (at) => Number.isNaN(plane[at]) ? -1 : Math.abs(plane[at]), want = [...plane.keys()].sort((a, b) => size(a) === size(b) ? a - b : size(b) - size(a))
  if (bySize(plane).join() !== want.join()) shuffled++
  const pick = (n) => Math.floor(rand() * n), entries = Array.from({ length: 2 + pick(9) }, (_, id) => ({ id: String(id), name: 'AB'[pick(2)], traits: { point: `기준점 ${pick(3)}`, zero: `날짜 ${pick(2)}`, least: `관측 ${pick(2)}` }, spare: `칸 ${pick(3)}` })), said = distinguish(entries)
  for (const a of entries) for (const b of entries) if (a !== b && a.name === b.name) { const same = said.get(a.id).join() === said.get(b.id).join(), want = JSON.stringify([a.traits, a.spare]) === JSON.stringify([b.traits, b.spare]); if (same !== want) alike++ }
  for (const a of entries) if (entries.filter(({ name }) => name === a.name).length === 1 && said.get(a.id).length) alike++
}
const rankCases = [
  Float64Array.of(10.0049999, -10.0050001, 0, -0, NaN),
  Float64Array.of(1, 1 + Number.EPSILON, -1, NaN, -Number.MIN_VALUE, Infinity, 0, -Infinity, NaN),
  Float32Array.of(0, -0, NaN, 1, -1, -Infinity, NaN, Infinity, 2 ** -149)
]
for (const values of rankCases) {
  const backing = new values.constructor(values.length + 4)
  backing.set(values, 2)
  const view = backing.subarray(2, -2), before = new Uint8Array(backing.buffer).slice()
  const magnitude = (i) => Number.isNaN(view[i]) ? -1 : Math.abs(view[i])
  const expected = [...view.keys()].sort((a, b) => magnitude(b) - magnitude(a) || a - b)
  const ranked = bySize(view)
  if (ranked.join() !== expected.join() || !new Uint8Array(backing.buffer).every((byte, i) => byte === before[i])) shuffled++
}
check('큰 값부터의 차례가 하나씩 견준 차례와 같음', shuffled === 0, `${400 + rankCases.length}번 가운데 ${shuffled}번 다름`); check('이름과 조건이 다른 기록은 덧붙인 글도 다름', alike === 0, `400번 가운데 어긋난 짝 ${alike}개`)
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
const tileCases = await compareTiles()
check(tiles, tileCases > 0, String(tileCases))
const orders = await compareRanks(bySize)
check('원본 정밀도와 동률 순서를 보존한 표가 모델과 같음', orders === 2238, String(orders))
const transitions = await compareHistory()
check('기록의 선택 지점·조건·조회가 모델과 같음', transitions === 7306, String(transitions))
finish()
