// 화면이 값을 어떻게 읽히게 하는지 확인한다. 숫자와 색의 일치, 유지되는 색 범위, 범위를 넘은 칸, 저장한 지도의 기준 문구를 실제 화면의 화소와 글자로 본다.
import { join } from 'node:path'
import { check, clean, finish, folder, launch, plan, sleep } from './app.mjs'
import { discard } from './assemble.mjs'
import { engine } from './engine.mjs'
import { hands } from './hands.mjs'
import { inputs } from './inputs.mjs'

plan([
  '밝은 화면: 칸마다 숫자 둘레의 색이 범례에서 그 값의 색과 같음', '어두운 화면: 칸마다 숫자 둘레의 색이 범례에서 그 값의 색과 같음', '범례의 색을 어긋나게 읽으면 다르다고 판정함 (대조군)',
  '기간을 끄는 동안 그린 모든 장면에서 숫자와 색이 맞음', '기간을 끄는 동안 값이 실제로 바뀜', '기간을 끄는 동안 요약의 값이 비지 않음', '끌기를 놓으면 화면 값이 엔진 값과 같음', '기간을 바꿔도 색 범위가 그대로', '되돌려도 색 범위가 그대로',
  '색 범위를 좁히면 넘은 칸 수를 알림', '넘은 칸은 범례 바깥의 색이고 범위의 끝 색과 다름', '넘지 않은 칸은 범위 안의 색', '넓은 지도에서 센 넘은 칸 수가 엔진 값으로 센 수와 같음', '범위를 넓히면 넘은 칸이 없어짐',
  '저장한 지도: 원본 기준점을 원본에 적힌 것으로 말함', '저장한 지도: 고른 기준점과 기준일을 그대로 말함', '저장한 지도: 고른 기준을 빠졌다고 하지 않음', '다시 켠 뒤에도 같은 기준점과 기준일', '저장된 조건의 기준이 화면과 같음',
  '날짜별 그래프의 점 수가 관측일 수와 같음', '어디에도 −0이 없음', '화면 오류 없음'
])
/** 숫자를 적기 직전에 그 둘레의 색을 읽는다. 그림은 앱이 그린 그대로이고 여기서는 보기만 한다. */
const watch = (page) => page.evaluate(() => {
  if (window.__ink) { window.__ink.length = 0; window.__words.clear(); return }
  const ink = window.__ink = [], words = window.__words = new Set(), draw = CanvasRenderingContext2D.prototype.fillText
  CanvasRenderingContext2D.prototype.fillText = function (text, x, y, ...rest) {
    words.add(String(text))
    if (/^550 /.test(this.font) && /^[+−]?[\d,.]+$/.test(text)) {
      const at = this.getTransform(), half = this.measureText(text).width / 2 + 7, height = parseFloat(this.font.slice(4)) * 0.4, seen = [[-half, 0], [half, 0], [0, -height - 6], [0, height + 6]].map(([dx, dy]) => { const point = at.transformPoint({ x: x + dx, y: y + dy }); return [...window.__layers()[0].getContext('2d').getImageData(Math.round(point.x), Math.round(point.y), 1, 1).data] })
      const track = document.querySelector('.track'), thumb = document.querySelector('.track [role=slider]:last-of-type')
      ink.push({ text, seen, frame: document.timeline.currentTime, legend: track && getComputedStyle(track).backgroundImage, far: Number(thumb?.getAttribute('aria-valuemax')), limit: Number(thumb?.getAttribute('aria-valuenow')) })
    }
    return draw.call(this, text, x, y, ...rest)
  }
})
const number = (text) => Number(text.replace('−', '-').replace('+', '').replaceAll(',', ''))
const stops = (legend) => [...legend.matchAll(/rgb\((\d+), (\d+), (\d+)\) ([\d.]+)%/g)].map(([, r, g, b, at]) => ({ at: Number(at) / 100, colour: [r, g, b].map(Number) }))
/** 사람이 범례에서 읽는 방법 그대로, 값의 자리에 있는 색을 찾는다. 같은 자리에 두 색이 있으면 범위 안쪽이 먼저다. */
function legendAt({ legend, far }, value) {
  const list = stops(legend), at = (value / far + 1) / 2, exact = list.filter((stop) => Math.abs(stop.at - at) < 1e-4)
  if (exact.length) return exact[value < 0 ? exact.length - 1 : 0].colour
  if (at < list[0].at) return list[0].colour; if (at > list.at(-1).at) return list.at(-1).colour
  const after = list.findIndex((stop) => stop.at > at), a = list[after - 1], b = list[after], t = (at - a.at) / (b.at - a.at); return a.colour.map((part, i) => part + (b.colour[i] - part) * t)
}
/** 적힌 숫자는 반올림한 값이라 그만큼의 색 차이는 허용한다. */
const matches = (entry, shift = 0) => { const value = number(entry.text), rounding = (entry.text.includes('.') ? 0.05 : 0.5) + 1e-9, near = [-rounding, 0, rounding].map((more) => legendAt(entry, value + more + shift)); return entry.seen.every((pixel) => pixel[3] === 255 && [0, 1, 2].every((i) => { const all = near.map((colour) => colour[i]); return pixel[i] >= Math.min(...all) - 3 && pixel[i] <= Math.max(...all) + 3 })) }
const { work, folder: files } = inputs(), wide = join(files, '넓은 속도.h5'), data = folder()
let app = await launch({ data }), h = hands(app)
const inks = () => app.page.evaluate(() => window.__ink.slice()), limit = () => app.page.locator('.track [role=slider]').last().getAttribute('aria-valuenow')
const shown = {}
/** 지금 화면을 다시 그리게 하고 마지막 장면의 숫자만 읽는다. */
const still = async () => { await app.page.mouse.move(700, 60); await sleep(400); await watch(app.page); await app.page.mouse.move(...await h.spot(0, 1, 2, 4)); await sleep(500); await app.page.evaluate(() => window.__ink.length = 0); await app.page.evaluate(() => dispatchEvent(new Event('resize'))); await app.page.keyboard.press('+'); await sleep(600); await app.page.keyboard.press('0'); await sleep(900); const all = await inks(), last = all.at(-1)?.frame; return all.filter((entry) => entry.frame === last) }
const words = new Set(), collect = async () => { for (const word of await app.page.evaluate(() => [...(window.__words ?? []), ...document.body.innerText.split(/\s+/)])) words.add(word) }
try {
  const { button, radio, controls, summary, flat, step, cell } = h
  await h.ready(); await app.page.waitForFunction(() => !document.querySelector('.item[aria-disabled]'), null, { timeout: 30_000 })
  await step('숫자와 색', async () => {
    const { page } = app; await page.emulateMedia({ colorScheme: 'light' }); await button('가상 자료로 해 보기').click(); await h.settled(); await page.focus('.map-canvas'); const light = await still(); check('밝은 화면: 칸마다 숫자 둘레의 색이 범례에서 그 값의 색과 같음', light.length === 4 && light.every((entry) => matches(entry)), light.map((entry) => `${entry.text} ${entry.seen[0].slice(0, 3)} / ${legendAt(entry, number(entry.text)).map(Math.round)}`).join(' | '))
    check('범례의 색을 어긋나게 읽으면 다르다고 판정함 (대조군)', light.filter((entry) => matches(entry, 40)).length === 0)
    await page.emulateMedia({ colorScheme: 'dark' }); await sleep(500); await page.focus('.map-canvas'); const dark = await still(); check('어두운 화면: 칸마다 숫자 둘레의 색이 범례에서 그 값의 색과 같음', dark.length === 4 && dark.every((entry) => matches(entry)) && dark[0].legend !== light[0].legend, dark.map((entry) => `${entry.text} ${entry.seen[0].slice(0, 3)}`).join(' | ')); await collect(); await page.emulateMedia({ colorScheme: 'light' }); await sleep(400)
  })
  await step('기간 끌기', async () => {
    const { page } = app; await radio('기간 변화').click(); await h.settled(); await cell(0, 3); const before = await limit(); await watch(page)
    await page.evaluate(() => { window.__big = []; const look = () => { if (window.__big) { window.__big.push(document.querySelector('.summary .big strong')?.textContent.trim() ?? ''); requestAnimationFrame(look) } }; look() })
    const thumb = page.getByRole('slider', { name: '종료일' }), box = await thumb.boundingBox(), rail = await page.locator('.days').boundingBox(), x = box.x + box.width / 2, y = box.y + box.height / 2; await page.mouse.move(x, y); await page.mouse.down(); const limits = new Set()
    for (let round = 0; round < 2; round++) for (const to of [0.35, 0.99]) for (let i = 1; i <= 24; i++) { const from = to === 0.35 ? 1 : 0.35; await page.mouse.move(rail.x + rail.width * (from + (to - from) * i / 24), y); await sleep(24); if (i % 8 === 0) limits.add(await limit()) }
    await page.mouse.up(); await h.settled(); await sleep(500); const all = await inks(), frames = new Set(all.map((entry) => entry.frame)), wrong = all.filter((entry) => !matches(entry)), big = await page.evaluate(() => { const seen = window.__big; window.__big = null; return seen })
    check('기간을 끄는 동안 그린 모든 장면에서 숫자와 색이 맞음', frames.size > 30 && wrong.length === 0, `장면 ${frames.size}개, 숫자 ${all.length}개, 어긋남 ${wrong.length}개 ${wrong.slice(0, 2).map((entry) => `${entry.text} ${entry.seen.map((p) => p.join()).join(' ')} / ${legendAt(entry, number(entry.text)).map(Math.round)}`).join(' | ')}`)
    const values = new Set(all.map((entry) => entry.text)); check('기간을 끄는 동안 값이 실제로 바뀜', values.size >= 5, [...values].join(' ')); check('기간을 끄는 동안 요약의 값이 비지 않음', big.length > 30 && big.every((text) => text !== ''), `${big.length}번, ${[...new Set(big)].join(' ')}`)
    shown.end = await page.getByRole('slider', { name: '종료일' }).getAttribute('aria-valuetext'); shown.value = await cell(0, 3); await page.getByRole('slider', { name: '종료일' }).focus(); for (const key of ['ArrowLeft', 'ArrowLeft']) { await page.keyboard.press(key); await h.settled(); limits.add(await limit()) }
    check('기간을 바꿔도 색 범위가 그대로', limits.size === 1 && limits.has(before), `${before} → ${[...limits].join()}`); for (let i = 0; i < 8; i++) await page.keyboard.press('Control+z'); await h.settled(); await radio('기간 변화').click(); await h.settled(); check('되돌려도 색 범위가 그대로', await limit() === before, await limit()); await collect()
  })
  await step('범위 밖', async () => {
    const { page } = app; await radio('연간 속도').click(); await h.settled(); const set = async (value) => { await page.getByRole('button', { name: '색 범위', exact: true }).click(); const box = page.getByLabel(/^끝값/); await box.fill(String(value)); await page.keyboard.press('Escape'); await sleep(500) }
    await set(400); const told = page.getByRole('button', { name: /^범위 밖/ }); check('색 범위를 좁히면 넘은 칸 수를 알림', (await flat(told)) === '범위 밖 1칸', await flat(told)); await page.focus('.map-canvas'); const now = await still(), [over, ...rest] = now.sort((a, b) => number(a.text) - number(b.text)), end = stops(over.legend)[1].colour, outside = stops(over.legend)[0].colour
    check('넘은 칸은 범례 바깥의 색이고 범위의 끝 색과 다름', over.text === '−517' && over.seen.every((pixel) => outside.every((part, i) => Math.abs(pixel[i] - part) <= 3)) && outside.some((part, i) => Math.abs(part - end[i]) > 20), `${over.text} ${over.seen[0].slice(0, 3)}, 바깥 ${outside}, 끝 ${end}`); check('넘지 않은 칸은 범위 안의 색', rest.length === 3 && rest.every((entry) => matches(entry)), rest.map((entry) => entry.text).join(' '))
    await h.drop(wide); await page.locator('.name', { hasText: '넓은 속도.h5' }).waitFor(); await h.settled(); await set(20); shown.beyond = await flat(told); await told.click(); await sleep(500); check('범위를 넓히면 넘은 칸이 없어짐', await told.count() === 0 && Number(await limit()) > 20, await limit()); await collect()
  })
  await step('저장한 기준', async () => {
    const { page } = app, line = controls.locator('.line', { hasText: '기준점' }); await h.nav('모든 지도'); await page.locator('.tile:not(.add)', { hasText: '가상 예제' }).click(); await h.settled(); await h.save(); await h.settled(); const first = await h.popup(line, '기준'), saved = await h.popup(page.locator('.save button[aria-label=내보내기]'), '내보내기')
    check('저장한 지도: 원본 기준점을 원본에 적힌 것으로 말함', (await h.line('기준점')).startsWith('0행 0열') && first.includes('지금은 원본에 적힌 기준점입니다') && !first.includes('직접 고른'), `${await h.line('기준점')} / ${saved.slice(0, 160)}`)
    await line.click(); await page.getByLabel('0으로 볼 날짜').selectOption('2024-01-13'); await page.keyboard.press('Escape'); await line.click(); await button('지도에서 기준점 고르기').click(); await page.locator('.picking-bar').waitFor(); await page.mouse.click(...await h.spot(0, 3, 2, 4)); await h.settled(); await h.save(); await h.settled()
    shown.line = await h.line('기준점'); const second = await h.popup(line, '기준'), told = await h.popup(page.locator('.save button[aria-label=내보내기]'), '내보내기'); check('저장한 지도: 고른 기준점과 기준일을 그대로 말함', shown.line === '0행 3열, 2024-01-13' && second.includes('지금은 직접 고른 기준점입니다'), shown.line); check('저장한 지도: 고른 기준을 빠졌다고 하지 않음', !/기준점이 (빠져|없)|기준일이 (빠져|없)|기준 정보가 빠져/.test(told), told.slice(0, 200))
    await cell(0, 3); check('날짜별 그래프의 점 수가 관측일 수와 같음', await page.locator('.dock-plot .sample, .summary .plot .sample').count() === 4, await page.locator('.dock-plot .sample, .summary .plot .sample').count()); await collect()
  })
  check('어디에도 −0이 없음', words.size > 40 && ![...words].some((word) => /^[−-]0([.,]0+)?$/.test(word)), `글자 ${words.size}가지`)
  const errors = [...app.errors]; await app.close(); app = await launch({ data }); h = hands(app)
  await h.step('다시 켜기', async () => { await app.page.locator('.tile:not(.add)', { hasText: '가상 예제' }).click({ timeout: 30_000 }); await h.settled(); check('다시 켠 뒤에도 같은 기준점과 기준일', await h.line('기준점') === shown.line && await app.page.locator('[aria-label=저장됨]').isVisible(), await h.line('기준점')) })
  errors.push(...app.errors); check('화면 오류 없음', errors.length === 0, errors.join(' | ').slice(0, 300))
} finally { await app.close() }
await h.step('엔진과 대조', async () => {
  const e = engine(join(data, 'workspace')), { call } = e
  try {
    const input = { path: wide }, report = await call('raster.velocity', input); let cells = 0
    for (let row = 0; row < report.grid.height; row += 200) for (let column = 0; column < report.grid.width; column += 300) for (const value of (await call('raster.velocityWindows', { input, sources: report.sources, windows: [{ row, column, height: 200, width: 300 }] }))[0].values) if (value !== null && Math.abs(value) > 20) cells++
    check('넓은 지도에서 센 넘은 칸 수가 엔진 값으로 센 수와 같음', shown.beyond === `범위 밖 ${cells.toLocaleString('ko-KR')}칸`, `${shown.beyond}, 엔진 ${cells}`)
    const project = (await call('project.list')).projects[0], { jobs } = await call('job.list', { projectId: project.id }), { relativeTo } = jobs[0].parameters.draft; check('저장된 조건의 기준이 화면과 같음', relativeTo.point.row === 0 && relativeTo.point.column === 3 && relativeTo.date === '2024-01-13', JSON.stringify(relativeTo))
    const detail = await call('project.open', { projectId: project.id }), item = detail.project.datasets[0], [tile] = await call('analysis.previewBatch', { projectId: project.id, datasetId: item.id, period: { measure: 'change', start: item.dates[0], end: shown.end }, windows: [{ row: 0, column: 3, height: 1, width: 1 }] }).then((answer) => answer.tiles ?? answer)
    const value = tile.values[0]; check('끌기를 놓으면 화면 값이 엔진 값과 같음', shown.value.startsWith(`${value < 0 ? '−' : value > 0 ? '+' : ''}${Math.abs(value).toFixed(1)} mm`), `${shown.end} ${shown.value}, 엔진 ${value}`)
  } finally { await e.close() }
})
await clean(data); await sleep(300); discard(work); finish()
