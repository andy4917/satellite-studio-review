import { execFile } from 'node:child_process'
import { registerHooks } from 'node:module'
import { extname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { atlasOf, texelOf, TILE, windowsOf } from '../ui/src/map/atlas.ts'
import { answered, asked, exited, lost, NONE } from '../ui/src/engine/epoch.ts'
import { hold, phaseOf } from '../ui/src/map/hold.ts'
import { apart as apartOf, fitting } from '../ui/src/map/lay.ts'
import { elbow, middle, monthsBack } from '../ui/src/state/choose.ts'
import { compareRanks } from './rank.mjs'
import { compareTiles } from './tiles.mjs'
import { compareGround } from './ground-permission.mjs'
import { compareHistory } from './history.mjs'
import { check, finish, plan } from './checks.mjs'

registerHooks({ resolve: (name, context, next) => next(name.startsWith('.') && !extname(name) ? `${name}.ts` : name, context) })
const { Land } = await import('../ui/src/map/land.ts'), { bySize, drawnRows, holding, reach } = await import('../ui/src/screens/rows.ts'), { distinguish } = await import('../ui/src/screens/names.ts'), { chartOf, deepOf, navOf, sideOf } = await import('../ui/src/ui/room.ts')

const permissions = '배경 지도 허용과 철회 및 늦게 도착한 저장 결과가 모델과 같음'
const tileCheck = '지도 조각 저장과 정렬이 원래 값과 위치를 보존함'
plan([permissions, tileCheck, '기록의 선택 지점·조건·조회가 모델과 같음', '원본 정밀도와 동률 순서를 보존한 표가 모델과 같음', '증명이 허용한 공리만 씀', '땅의 기울기를 증명한 공리만 씀', '세 높이의 모든 경우에서 땅의 기울기가 모델과 같음', '임의의 고른 비탈에 빈 칸이 있어도 기울기가 그대로임', '앞 엔진의 끝을 가려내는 규칙을 증명한 공리만 씀', '답과 알림 다섯 개까지의 모든 차례가 모델과 같음', '다 읽은 것만 보인다는 규칙을 증명한 공리만 씀', '읽는 차례 다섯 번까지의 모든 경우가 모델과 같음', '임의의 큰 값에서도 비교한 구역 수 가운데서 고름', '짧은 구역 줄과 작은 격자의 모든 경우가 모델과 같음', '텍스처의 자리와 몇 달 앞의 날짜가 모델과 같음', '임의의 격자에서도 텍스처의 자리가 겹치지 않고 안에 있음', '임의의 격자에서도 창이 모든 칸을 한 번씩 덮고 한도를 넘지 않음', '임의의 큰 격자에서도 자료 안이고 한도를 넘지 않음', '한도가 없으면 전체를 엶', '표의 자리와 창 크기의 규칙을 증명한 공리만 씀', '표의 자리와 창 크기에 따른 자리가 모델과 같음', '큰 값부터의 차례가 하나씩 견준 차례와 같음', '이름과 조건이 다른 기록은 덧붙인 글도 다름', '땅 이름과 지도 조각의 규칙을 증명한 공리만 씀', '지도 조각의 모든 경우와 땅 이름의 자리가 모델과 같음'])
const lean = (name, input = '') => new Promise((done, reject) => {
  const child = execFile(process.env.LEAN || 'lean', ['--run', fileURLToPath(new URL(`proof/${name}.lean`, import.meta.url))], { encoding: 'utf8', maxBuffer: 1 << 26, windowsHide: true }, (error, stdout = '', stderr = '') => done({ error, stdout, said: `${stdout}\n${stderr}` }))
  child.stdin.on('error', reject)
  child.stdin.end(input)
})
const [{ stdout, said, error }, room, lay, whole, epoch, slope] = await Promise.all([lean('Choose'), lean('Room'), lean('Lay'), lean('Whole'), lean('Epoch'), lean('Slope')])
const allowed = ['propext', 'Classical.choice', 'Quot.sound'], proved = (said) => [...said.matchAll(/'\w+\.(\w+)' (?:depends on axioms: \[([^\]]*)\]|does not depend on any axioms)/g)]
const sound = ({ said, error }, names) => { const axioms = proved(said); return !error && names.every((name) => axioms.some((found) => found[1] === name)) && axioms.every((found) => (found[2]?.split(', ') ?? []).every((name) => allowed.includes(name))) && !/error|sorry/.test(said) }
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
check('땅의 기울기를 증명한 공리만 씀', sound(slope, ['even', 'lifted', 'bounded']), slope.error?.message ?? proved(slope.said).map((found) => found[1]).join())
const landOf = (rows, columns, step, metres, values) => { const land = new Land({ rows, columns, row: 0, column: 0, step, margin: 0 }, 1, metres); land.fill({ row: 0, column: 0, height: rows, width: columns }, values); return land.slopes() }
const slants = slope.stdout.split(/\r?\n/).filter((text) => text.startsWith('s ')), tilted = slants.filter((text) => { const [, input, want] = text.split(' '), three = input.split(',').map((part) => part === 'x' ? null : Number(part)); return landOf(1, 3, 2, 5, three)[2] !== Math.fround(want / 20) || landOf(3, 1, 2, 5, three)[3] !== Math.fround(want / 20) })
check('세 높이의 모든 경우에서 땅의 기울기가 모델과 같음', slants.length === 5 * 4 * 5 && !tilted.length, `${slants.length}줄, 어긋남 ${tilted.slice(0, 3).join('; ') || '없음'}`)
let bent = 0, slanted = 0
for (let i = 0; i < 300; i++) {
  const rows = 2 + Math.floor(rand() * 20), columns = 2 + Math.floor(rand() * 20), step = 1 + Math.floor(rand() * 9), metres = 1 + rand() * 90, x = Math.floor(rand() * 21) - 10, y = Math.floor(rand() * 21) - 10, values = Array.from({ length: rows * columns }, (_, at) => rand() < 0.2 ? null : 500 + at % columns * x + Math.floor(at / columns) * y), got = landOf(rows, columns, step, metres, values), per = 1 / (step * metres)
  values.forEach((value, at) => { if (value === null) return; const c = at % columns, r = Math.floor(at / columns), beside = c > 0 && values[at - 1] !== null || c < columns - 1 && values[at + 1] !== null, above = r > 0 && values[at - columns] !== null || r < rows - 1 && values[at + columns] !== null; slanted++; if (Math.abs(got[at * 2] - (beside ? x * per : 0)) > 1e-5 || Math.abs(got[at * 2 + 1] - (above ? y * per : 0)) > 1e-5) bent++ })
}
check('임의의 고른 비탈에 빈 칸이 있어도 기울기가 그대로임', slanted > 10_000 && !bent, `${slanted}칸 가운데 ${bent}칸 벗어남`)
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
check('큰 값부터의 차례가 하나씩 견준 차례와 같음', shuffled === 0, `400번 가운데 ${shuffled}번 다름`); check('이름과 조건이 다른 기록은 덧붙인 글도 다름', alike === 0, `400번 가운데 어긋난 짝 ${alike}개`)
check('땅 이름과 지도 조각의 규칙을 증명한 공리만 씀', sound(lay, ['fitting_few', 'fitting_covers', 'apart_clear', 'apart_keeps', 'apart_full']), lay.error?.message ?? proved(lay.said).map((found) => found[1]).join())
const roomsOf = (text) => text ? text.split(';').map((one) => { const [left, top, right, bottom, gap] = one.split(':').map(Number); return { left, top, right, bottom, gap } }) : [], tiles = [], names = []
for (const text of lay.stdout.split(/\r?\n/)) {
  const [kind, input = '', want = ''] = text.split(' ')
  if (kind === 'f') { const [z, x0, x1, y0, y1, most] = input.split(',').map(Number), t = fitting({ z, x0, x1, y0, y1 }, most); tiles.push([t.z, t.x0, t.x1, t.y0, t.y1].join() === want) }
  if (kind === 'p') names.push(JSON.stringify(apartOf(roomsOf(input))) === JSON.stringify(roomsOf(want)))
}
check('지도 조각의 모든 경우와 땅 이름의 자리가 모델과 같음', tiles.length === 4 * (1 + 3 ** 2 + 10 ** 2 + 36 ** 2) && names.length === 9 * 20 && [...tiles, ...names].every(Boolean), `조각 ${tiles.length}번, 이름 ${names.length}번, 어긋남 ${[...tiles, ...names].filter((same) => !same).length}`)
check('앞 엔진의 끝을 가려내는 규칙을 증명한 공리만 씀', sound(epoch, ['asked_waits', 'lost_only_running']), epoch.error?.message ?? proved(epoch.said).map((found) => found[1]).join())
const ends = [], EVENTS = { q: asked, a: answered, x: exited }
for (const text of epoch.stdout.split(/\r?\n/)) { const [kind, input = '', want = ''] = text.split(' '); if (kind === 'p') ends.push(lost(input.split(',').reduce((now, one) => EVENTS[one[0]](now, Number(one.slice(1))), NONE)) === (want === '1')) }
check('답과 알림 다섯 개까지의 모든 차례가 모델과 같음', ends.length === 7 + 7 ** 2 + 7 ** 3 + 7 ** 4 + 7 ** 5 && ends.every(Boolean), `${ends.length}번, 어긋남 ${ends.filter((same) => !same).length}번`)
check('다 읽은 것만 보인다는 규칙을 증명한 공리만 씀', sound(whole, ['shown_whole', 'shown_stays', 'whole_current', 'failed_rests', 'first_empty']), whole.error?.message ?? proved(whole.said).map((found) => found[1]).join())
const turns = []
for (const text of whole.stdout.split(/\r?\n/)) {
  const [kind, input = '', want = ''] = text.split(' ')
  if (kind === 's') turns.push(String(input.split(',').reduce((shown, turn) => hold(shown, Number(turn[0]) || null, turn[1] === 'r'), null) ?? 0) === want)
  if (kind === 'q') turns.push(phaseOf(...input.split(',').map((bit) => bit === '1')) === want)
}
check('읽는 차례 다섯 번까지의 모든 경우가 모델과 같음', turns.length === 6 + 6 ** 2 + 6 ** 3 + 6 ** 4 + 6 ** 5 + 8 && turns.every(Boolean), `${turns.length}번, 어긋남 ${turns.filter((same) => !same).length}번`)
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
check(tileCheck, tileCases > 0, String(tileCases))
const orders = await compareRanks(bySize)
check('원본 정밀도와 동률 순서를 보존한 표가 모델과 같음', orders === 2238, String(orders))
const transitions = await compareHistory()
check('기록의 선택 지점·조건·조회가 모델과 같음', transitions === 7306, String(transitions))
const answers = await compareGround(lean, sound)
check(permissions, answers === 6 + 2 * 6 ** 2 + 3 * 6 ** 3 + 4 * 6 ** 4 + 5 * 6 ** 5 + 4 * 1024, String(answers))
finish()
