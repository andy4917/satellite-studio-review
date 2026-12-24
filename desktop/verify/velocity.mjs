// 이미 계산된 속도 파일의 공간 분포. 엔진에 직접 물은 답과 화면이 보인 값을 대조하고, 읽는 중·실패·원본 변경·닫기를 확인한다.
import { copyFileSync } from 'node:fs'
import { join } from 'node:path'
import { discard, fresh } from './assemble.mjs'
import { check, children, clean, finish, plan, folder, launch, sameEngine, sleep } from './app.mjs'
import { engine } from './engine.mjs'
import { hands } from './hands.mjs'
import { inputs } from './inputs.mjs'

const { work, folder: files } = inputs(), file = (name) => join(files, name)
const REPORTS = ['small', 'wide', 'filtered'], POINTS = [[0, 0], [240, 330], [410, 640], [560, 60], [90, 600], [595, 20], [300, 710], [599, 899]]
plan([
  ...REPORTS.flatMap((name) => ['조각의 칸 수 합이 요약과 같음', '최소, 최대, 평균이 요약과 같음', '한 점 조회와 조각의 값이 같음'].map((what) => `${name}: ${what}`)),
  '원본 표준편차가 없는 파일은 배열이 null',
  '화면과 직접 호출이 같은 엔진을 씀',
  '전체 분포를 그리고 파일 이름을 밝힘',
  '화면의 칸 수가 요약과 같음',
  '값이 없는 이유마다 센 칸 수가 요약과 같음',
  ...POINTS.map(([row, column]) => `${row}행 ${column}열이 한 점 조회와 같음`),
  '원본 표준편차를 따로 보여줌',
  '0은 값이 없다고도, 어느 쪽으로 움직였다고도 하지 않음',
  '이유 층이 값, 0, 원본에 없음을 나누고 칸 수가 요약과 같음',
  '시간적 일관성을 고르지 않으면 그 층은 없음',
  '표에 표준편차 열이 있고 값이 한 점 조회와 같음',
  '방향키와 Shift로 칸을 옮김',
  '더하기로 확대하면 화면에 맞춘 상태가 풀림',
  '0으로 전체 보기',
  '조건을 바꾸면 요약과 분포를 다시 읽음',
  '품질로 뺀 칸은 원본에 없는 칸과 다르게 말함',
  '일관성 층이 생김',
  '표준편차가 없는 파일은 그 층과 칸의 표준편차를 보이지 않음',
  '읽는 동안 얼마나 읽었는지 보여줌',
  '읽는 중 닫아도 모든 지도가 정상',
  '요약 뒤에 바뀐 파일을 알림',
  '다시 읽으면 새 요약과 분포',
  '다시 연결하면 분포를 이어서 읽음',
  '화면 오류 없음'
])
const box = fresh('satsonar 속도 대조 '), direct = engine(join(box, 'w'))
const wide = { path: file('넓은 속도.h5') }, filtered = { ...wide, maskPath: file('속도 마스크.h5'), coherencePath: file('속도 일관성.h5'), coherenceThreshold: 0.6 }, small = { path: file('velocity.h5') }

// 1. 조각을 모두 더한 수와 값이 요약, 한 점 조회와 같다.
const truth = {}
for (const [name, input] of Object.entries({ small, wide, filtered })) {
  const report = await direct.call('raster.velocity', input), { height, width } = report.grid
  const windows = []; for (let row = 0; row < height; row += 256) for (let column = 0; column < width; column += 256) windows.push({ row, column, height: Math.min(256, height - row), width: Math.min(256, width - column) })
  const tiles = []; for (let i = 0; i < windows.length; i += 8) tiles.push(...await direct.call('raster.velocityWindows', { input, sources: report.sources, windows: windows.slice(i, i + 8) }))
  const count = { numeric: 0, zero: 0, noData: 0, filtered: 0 }; let low = Infinity, high = -Infinity, sum = 0, odd = 0
  tiles.forEach((tile, t) => { if (JSON.stringify(tile.window) !== JSON.stringify(windows[t])) odd++; tile.support.forEach((state, i) => { const value = tile.values[i]; count[state]++; if ((state === 'numeric') !== (value !== null)) odd++; if (value !== null) { if (value === 0) count.zero++; low = Math.min(low, value); high = Math.max(high, value); sum += value } }) })
  check(`${name}: 조각의 칸 수 합이 요약과 같음`, odd === 0 && count.numeric === report.numericCells && count.zero === report.zeroCells && count.noData === report.noDataCells && count.filtered === report.filteredCells, JSON.stringify(count))
  check(`${name}: 최소, 최대, 평균이 요약과 같음`, low === report.minimum && high === report.maximum && Math.abs(sum / count.numeric - report.mean) < 1e-6)
  const read = (row, column) => { const t = windows.findIndex((w) => row >= w.row && row < w.row + w.height && column >= w.column && column < w.column + w.width), w = windows[t], i = (row - w.row) * w.width + column - w.column, tile = tiles[t]; return [tile.support[i], tile.values[i], tile.sourceStd?.[i] ?? null, tile.temporalCoherence?.[i] ?? null] }
  let equal = true; const points = []
  for (const [row, column] of POINTS.filter(([r, c]) => r < height && c < width)) { const { point } = await direct.call('raster.velocity', { ...input, row, column }), tile = read(row, column); points.push(point); equal &&= JSON.stringify(tile) === JSON.stringify([point.status, point.millimetresPerYear, point.sourceStdMillimetresPerYear, point.temporalCoherence]) }
  check(`${name}: 한 점 조회와 조각의 값이 같음`, equal && points.length > 0, `${points.length}곳`)
  truth[name] = { report, points }
}
check('원본 표준편차가 없는 파일은 배열이 null', truth.small.report.hasSourceStd === false && (await direct.call('raster.velocityWindows', { input: small, sources: truth.small.report.sources, windows: [{ row: 0, column: 0, height: 1, width: 1 }] }))[0].sourceStd === null)

// 2. 실제 앱
const data = folder(), app = await launch({ data }), h = hands(app), { page, button, radio, summary, controls, flat, cell, step } = h
const say = (value, digits) => value !== 0 && Math.abs(value) < 0.5 * 10 ** -digits ? null : value.toLocaleString('ko-KR', { minimumFractionDigits: digits, maximumFractionDigits: digits }).replace('-', '−')
const n = (value) => value.toLocaleString('ko-KR'), fact = (label) => summary.locator('dl.facts > div', { has: page.locator('dt', { hasText: new RegExp(`^${label}$`) }) }).locator('dd').innerText()
const empty = async () => (await flat(controls.locator('.line', { hasText: '값 없는 칸' }).locator('b')))
const layer = async (name) => { await controls.locator('.scale-head .opener').first().click(); await button(name).click(); await h.settled() }
const layers = async () => { const text = await h.popup(controls.locator('.scale-head .opener').first(), '지도에 표시할 내용'); return text }
/** 화면이 엔진에 보내는 속도 조각 요청을 처음 몇 개만 보내고 잠시 붙잡는다. 답을 꾸미지 않고 시점만 늦춘다. */
const hold = (pass = 0) => page.evaluate((pass) => { const view = window.chrome.webview, send = view.postMessage.bind(view); let on = true, left = pass; window.__held = []; view.postMessage = (message) => { if (on && JSON.stringify(message).includes('raster.velocityWindows') && left-- <= 0) window.__held.push(message); else send(message) }; window.__release = () => { on = false; window.__held.splice(0).forEach((message) => send(message)); view.postMessage = send } }, pass)
try {
  await h.ready(); await page.waitForFunction(() => !document.querySelector('.item[aria-disabled]'), null, { timeout: 30_000 })
  check('화면과 직접 호출이 같은 엔진을 씀', sameEngine(app.pid))
  await step('분포', async () => {
    const r = truth.wide.report; await h.drop(wide.path); await h.settled(); await app.shot('속도-지도')
    check('전체 분포를 그리고 파일 이름을 밝힘', (await flat(page.locator('.name'))).includes('넓은 속도.h5') && (await flat(controls)).includes('연간 속도'))
    check('화면의 칸 수가 요약과 같음', await empty() === n(r.noDataCells + r.filteredCells), await empty())
    const why = await h.popup(controls.locator('.line', { hasText: '값 없는 칸' }), '값이 없는 이유'); check('값이 없는 이유마다 센 칸 수가 요약과 같음', why.includes(`원본에 없음 ${n(r.noDataCells)}`) && !why.includes('품질 부족'), why)
    for (const point of truth.wide.points) { const seen = await cell(point.row, point.column), wanted = point.status === 'numeric' ? say(point.millimetresPerYear, 1) : '값 없음'; check(`${point.row}행 ${point.column}열이 한 점 조회와 같음`, wanted === null || seen.replace('+', '').startsWith(wanted), seen) }
    await cell(410, 640); check('원본 표준편차를 따로 보여줌', (await fact('표준편차')).startsWith(say(truth.wide.points[2].sourceStdMillimetresPerYear, 2)), await fact('표준편차'))
    const zero = await cell(595, 20); check('0은 값이 없다고도, 어느 쪽으로 움직였다고도 하지 않음', zero.startsWith('0.0 mm/년') && !/값 없음|멀어|가까|움직이지 않/.test(zero), zero)
  })
  await step('층과 표', async () => {
    const r = truth.wide.report, names = await layers(); check('시간적 일관성을 고르지 않으면 그 층은 없음', names.includes('표준편차') && !names.includes('일관성'), names)
    await layer('값이 없는 이유'); const keys = await flat(controls.locator('.keys')); check('이유 층이 값, 0, 원본에 없음을 나누고 칸 수가 요약과 같음', keys === `값 있음${n(r.numericCells - r.zeroCells)} 값이 0${n(r.zeroCells)} 원본에 없음${n(r.noDataCells)}` || keys.replace(/\s/g, '') === `값있음${n(r.numericCells - r.zeroCells)}값이0${n(r.zeroCells)}원본에없음${n(r.noDataCells)}`, keys); await app.shot('속도-이유')
    await layer('표준편차'); await layer('움직임'); await cell(410, 640); await button('표로 보기').click(); const table = page.getByRole('table'); await table.waitFor(); await radio('크기 순').click()
    const head = await flat(table.locator('thead')), row = await flat(table.locator('tbody tr').first()), [, r1, c1] = /(\d+)행 (\d+)열/.exec(row), { point } = await direct.call('raster.velocity', { ...wide, row: Number(r1), column: Number(c1) })
    check('표에 표준편차 열이 있고 값이 한 점 조회와 같음', head.includes('표준편차 (mm/년)') && row === `${r1}행 ${c1}열 ${point.millimetresPerYear > 0 ? '+' : ''}${say(point.millimetresPerYear, 2)} ${say(point.sourceStdMillimetresPerYear, 2)}`, `${head} / ${row}`); await button('지도로 보기').click(); await sleep(300)
  })
  await step('키보드', async () => {
    await cell(100, 100); await page.focus('.map-canvas'); for (const key of ['ArrowRight', 'ArrowRight', 'ArrowDown', 'Shift+ArrowDown']) { await page.keyboard.press(key); await sleep(60) }
    await sleep(300); check('방향키와 Shift로 칸을 옮김', (await flat(summary.locator('h2'))).startsWith('111행 102열'), await flat(summary.locator('h2')))
    const ruler = () => flat(page.locator('.ruler')).catch(() => ''), look = () => page.evaluate(() => { const c = document.querySelector('.map-canvas canvas'); return c.toDataURL().length + c.toDataURL().slice(2000, 2200) })
    const before = [await look(), await ruler()]; for (let i = 0; i < 5; i++) { await page.keyboard.press('+'); await sleep(120) } await h.settled(); await sleep(500); const near = [await look(), await ruler()]; await app.shot('속도-확대'); check('더하기로 확대하면 화면에 맞춘 상태가 풀림', near[0] !== before[0], `${before[1]} → ${near[1]}`)
    await page.keyboard.press('0'); await h.settled(); await sleep(700); check('0으로 전체 보기', await look() === before[0], await ruler())
  })
  await step('품질 조건', async () => {
    const r = truth.filtered.report; await controls.locator('.line', { hasText: '품질 조건' }).click(); await page.getByLabel('마스크 파일', { exact: true }).fill(filtered.maskPath); await page.getByLabel('일관성 파일', { exact: true }).fill(filtered.coherencePath); await page.getByLabel('이 값보다 낮은 칸 빼기').fill('0.6'); await button('적용하기').click()
    await page.waitForFunction((wanted) => [...document.querySelectorAll('.controls .line')].some((line) => line.innerText.includes('값 없는 칸') && line.innerText.includes(wanted)), n(r.noDataCells + r.filteredCells), { timeout: 20_000 }); await page.keyboard.press('Escape'); await h.settled()
    const why = await h.popup(controls.locator('.line', { hasText: '값 없는 칸' }), '값이 없는 이유'); check('조건을 바꾸면 요약과 분포를 다시 읽음', why.includes(`품질 부족 ${n(r.filteredCells)}`) && why.includes(`원본에 없음 ${n(r.noDataCells)}`), why)
    const [out, none] = [await cell(90, 600), await cell(300, 710)]; check('품질로 뺀 칸은 원본에 없는 칸과 다르게 말함', out.startsWith('값 없음') && out.includes('일관성 기준에 맞지 않아 뺐습니다') && none.startsWith('값 없음') && none.includes('적혀 있지 않'), `${out} / ${none}`)
    const names = await layers(); check('일관성 층이 생김', names.includes('일관성'), names); await layer('값이 없는 이유'); await app.shot('속도-품질-제외'); await layer('움직임')
  })
  await step('표준편차 없는 파일', async () => { await h.drop(small.path); await page.locator('.name', { hasText: 'velocity.h5' }).waitFor(); await h.settled(); await cell(10, 10); const names = await layers(); check('표준편차가 없는 파일은 그 층과 칸의 표준편차를 보이지 않음', !names.includes('표준편차') && !(await flat(summary)).includes('표준편차'), names) })
  await step('읽는 중 닫기', async () => {
    await h.nav('모든 지도'); await hold(1); await h.drop(wide.path); const bar = page.locator('.name .busy progress'); await bar.waitFor({ timeout: 15_000 }); await sleep(1200); const [value, max] = await bar.evaluate((e) => [e.value, e.max]); await app.shot('속도-읽는-중'); check('읽는 동안 얼마나 읽었는지 보여줌', value > 0 && value < max && max === 12, `${value}/${max}`)
    await h.nav('모든 지도'); await sleep(300); await page.evaluate(() => window.__release()); await sleep(1500); check('읽는 중 닫아도 모든 지도가 정상', await page.locator('.tile:not(.add)').count() === 2 && await page.locator('.toast, .trouble').count() === 0)
  })
  await step('원본이 바뀜', async () => {
    const copy = join(data, '바뀔 속도.h5'); copyFileSync(wide.path, copy); await hold(); await h.drop(copy); await page.locator('.name .busy').waitFor({ timeout: 15_000 }); copyFileSync(small.path, copy); await page.evaluate(() => window.__release())
    const box = page.locator('.on-map .trouble'); await box.waitFor({ timeout: 15_000 }); await sleep(300); await app.shot('속도-바뀜'); const text = await flat(box); check('요약 뒤에 바뀐 파일을 알림', text.includes('읽는 사이에 파일이 바뀌었습니다') && h.plain(text), text)
    await button('다시 읽기').click(); await box.waitFor({ state: 'hidden', timeout: 15_000 }); await h.settled(); const grid = await flat(controls), r = truth.small.report; await cell(29, 39); check('다시 읽으면 새 요약과 분포', await empty() === (r.noDataCells + r.filteredCells ? n(r.noDataCells + r.filteredCells) : '없음') && (await page.locator('.map-canvas').getAttribute('aria-label')).includes('30행 40열'), `${await empty()} ${await page.locator('.map-canvas').getAttribute('aria-label')}`)
  })
  await step('읽는 중 엔진이 끊김', async () => {
    await h.nav('모든 지도'); await hold(); await h.drop(wide.path); await page.locator('.name .busy').waitFor({ timeout: 15_000 }); process.kill(children(app.pid).find((item) => item.name === 'SatSonar.Engine.exe').pid); const cut = page.locator('.cut'); await cut.waitFor({ timeout: 10_000 }); await page.evaluate(() => window.__release()); await sleep(600)
    await button('다시 연결').click(); await cut.waitFor({ state: 'hidden', timeout: 30_000 }); await h.settled(); const seen = await cell(240, 330); check('다시 연결하면 분포를 이어서 읽음', seen.startsWith(say(truth.wide.points[1].millimetresPerYear, 1)), seen)
  })
  check('화면 오류 없음', app.errors.length === 0, app.errors.join(' | ').slice(0, 300))
} finally { await app.close(); await direct.close(); discard(box) }
await clean(data); await sleep(300); discard(work); finish()
