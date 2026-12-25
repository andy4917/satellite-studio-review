// GPU가 그린 지도의 색을 앱의 색 규칙과 견주고, 높이 파일로 땅을 세우고 돌리고 되돌리는 동안 칸과 값이 어긋나지 않는지 본다. 땅은 가상 예제이고 높이의 답은 엔진에 직접 물어 얻는다.
import { randomUUID } from 'node:crypto'
import { explain, signed } from '../ui/src/engine/text.ts'
import { join } from 'node:path'
import { colour } from '../ui/src/map/colour.ts'
import { check, clean, finish, folder, launch, plan, sleep } from './app.mjs'
import { discard, fresh } from './assemble.mjs'
import { engine } from './engine.mjs'
import { hands } from './hands.mjs'
import { inputs } from './inputs.mjs'

const CELL = [420, 560], BARE = '--disable-gpu --disable-software-rasterizer'
plan([
  '평면: 선택 지점의 값과 결측이 엔진과 일치함',
  '평면: 지도의 색이 누른 칸의 값을 색 규칙에 넣은 색과 같음', '평면: 값을 어긋나게 읽으면 다르다고 판정함 (대조군)', '평면: 가리킨 자리의 표시가 누른 자리에 놓임',
  '높이 파일이 없으면 먼저 묻고 지도는 그대로', '다른 곳의 높이 파일은 적용하지 않고 원래 칸과 값을 유지함', '단위가 없는 파일은 단위를 묻고 땅을 세우지 않음', '단위를 고르면 땅이 서고 돌리는 단추가 나옴', '고른 칸의 높이가 엔진 값과 같음', '입체로 봐도 고른 칸의 값이 그대로', '입체: 칸마다 제 값의 색으로 칠해짐', '작은 지도도 입체에서 칸마다 제 값의 색으로 칠해짐', '작은 지도: 칸의 표시를 누르면 그 칸이 골라짐',
  '입체: 칸의 표시를 누르면 그 칸이 골라짐', '돌린 입체: 칸의 표시를 누르면 그 칸이 골라짐', '대괄호로 돌리고 북쪽 단추로 되돌림', '높이 강조를 바꾸면 땅의 모양이 달라짐', 'GPU가 그림을 잃어도 같은 그림으로 돌아옴',
  '창 크기를 바꿔도 복귀한 평면이 유지됨', '작은 지도도 다시 켜면 입체로 복원됨',
  '처음 화면의 그림도 입체', '처음 화면의 입체 그림에 잰 곳과 둘레가 다 담김', '다시 열면 묻지 않고 입체로 열림', '평면으로 되돌리면 처음과 같은 그림', '평면으로 되돌린 지도는 다시 열어도 평면', '다시 켜도 입체로 보던 지도는 입체로 열림',
  '움직임 줄이기: 땅이 바로 섬', '색 범위를 끄는 동안 장면이 끊기지 않음', '입체를 돌리는 동안 장면이 끊기지 않음', '화면 오류 없음', '그릴 수 없는 PC에서는 까닭을 말하고 표를 권함', '그릴 수 없는 PC에서도 표로 값을 읽음'
])
const { work, folder: files } = inputs(), file = (name) => join(files, name), box = fresh('satsonar 높이 대조 '), direct = engine(join(box, 'w'))
const target = { height: 1024, width: 1536, epsg: 32652, xFirst: 500000, yFirst: 4100000, xStep: 20, yStep: -20 }
const remote = { path: file('다른 곳 높이.h5'), unit: 'auto' }
const remoteInfo = await direct.call('terrain.inspect', remote)
const awaySamples = await direct.call('terrain.window', {
  source: { ...remote, sourceVersion: remoteInfo.sourceVersion }, target,
  window: { row: CELL[0], column: CELL[1], height: 2, width: 2 }
})
const outside = remoteInfo.grid.epsg === target.epsg && remoteInfo.grid.xStep > 0 &&
  remoteInfo.grid.xFirst > target.xFirst + target.width * target.xStep && remoteInfo.metresPerUnit === 1 &&
  awaySamples.elevationMetres.length === 4 && awaySamples.elevationMetres.every(z => z === null)
const key = { projectId: randomUUID(), datasetId: randomUUID() }
await direct.call('project.create', { projectId: key.projectId, name: '지도 색 대조' })
await direct.call('dataset.attach', { ...key, expectedRevision: 1, input: { path: file('넓은 시계열.h5') } })
const known = await direct.call('terrain.inspect', { path: file('높이.h5'), unit: 'auto' })
const { elevationMetres: [truth] } = await direct.call('terrain.window', { source: { path: file('높이.h5'), unit: 'auto', sourceVersion: known.sourceVersion }, target, window: { row: CELL[0], column: CELL[1], height: 1, width: 1 } })


const data = folder(); let app = await launch({ data }), h = hands(app)
const number = (text) => { const [found] = /^[+−-]?\d[\d,.]*/.exec(text) ?? []; return found ? Number(found.replace('−', '-').replaceAll(',', '')) : null }
/** 지도 그림을 8화소 네모의 평균으로 적는다. */
const keep = () => app.page.evaluate(() => { const [c] = window.__layers(), w = Math.ceil(c.width / 8), t = Math.ceil(c.height / 8), g = Object.assign(document.createElement('canvas'), { width: w, height: t }).getContext('2d', { willReadFrequently: true }); g.imageSmoothingQuality = 'high'; g.drawImage(c, 0, 0, w, t); return [...g.getImageData(0, 0, w, t).data] })
const apart = (a, b) => { if (a.length !== b.length) throw new Error(`크기가 다른 그림입니다. ${a.length}, ${b.length}`); return a.reduce((most, value, i) => Math.max(most, Math.abs(value - b[i])), 0) }
const calm = async () => {
  await h.settled()
  const started = performance.now()
  for (let before = await keep(), same = 0; same < 3;) {
    if (performance.now() - started > 30000) throw Error('FRAME_NOT_SETTLED')
    await sleep(150)
    const now = await keep()
    same = before.length === now.length && apart(before, now) < 2 ? same + 1 : 0
    before = now
  }
}
/** 고른 칸의 고리를 마지막으로 그린 자리. */
const ringed = async () => { const { left, top } = await app.page.evaluate(() => { const r = document.querySelector('.map-canvas').getBoundingClientRect(); return { left: r.left, top: r.top } }), at = await app.page.evaluate(() => window.__ring); return [left + at[0], top + at[1]] }
const hook = () => app.page.evaluate(() => { const pen = CanvasRenderingContext2D.prototype, real = pen.arc; pen.arc = function (x, y, r, ...rest) { if (Math.abs(r - 7) < 0.01) window.__ring = [x, y]; return real.call(this, x, y, r, ...rest) } })
const here = async () => { const text = await h.flat(h.summary.locator('h2').first()), [, row, column] = /(\d+)행 (\d+)열/.exec(text) ?? []; return [Number(row), Number(column)] }
const values = async () => { const said = await h.flat(h.summary.locator('.reading')); return said.split(' 관측')[0] }
/** 고른 칸의 자리에 칠해진 색이 그 칸의 색에 그늘만 진 것인지 본다. 표시는 다른 캔버스에 그려져 색을 가리지 않는다. */
const shaded = async (cells) => {
  const limit = Number(await app.page.locator('.track [role=slider]').last().getAttribute('aria-valuenow')), wrong = []
  for (const cell of cells) {
    await h.cell(...cell); await calm(); const at = await app.page.evaluate(() => window.__ring), value = number(await values()), seen = await app.page.evaluate(([x, y]) => { const [c] = window.__layers(), ratio = c.width / document.querySelector('.map-canvas').getBoundingClientRect().width; return [...c.getContext('2d').getImageData(Math.round(x * ratio), Math.round(y * ratio), 1, 1).data] }, at)
    if (value === null || !Number.isFinite(value)) { wrong.push(`missing value at ${cell}`); continue }
    const expected = colour(value, { layer: 'value', limit, scheme: 'light' })
    const shares = expected.map((part, i) => [part, seen[i] / part]).filter(([part]) => part > 40).map(([, share]) => share)
    const factor = seen[expected.indexOf(Math.max(...expected))] / Math.max(...expected)
    if (seen[3] < 250 || !shares.length || Math.max(...shares) - Math.min(...shares) > 0.12 ||
      Math.min(...shares) < 0.6 || Math.max(...shares) > 1.1 || expected.some((a, i) => a <= 40 && Math.abs(a * factor - seen[i]) > 6))
      wrong.push(`${cell}: ${value} ${seen}`)
  }
  return wrong
}
const near = ([a, b], [c, d]) => Math.abs(a - c) <= 1 && Math.abs(b - d) <= 1
const pace = async (act) => { await app.page.evaluate(() => { const all = window.__pace = []; let last = performance.now(); const next = (at) => { if (window.__pace !== all) return; all.push(at - last); last = at; requestAnimationFrame(next) }; requestAnimationFrame(next) }); await act(); const all = (await app.page.evaluate(() => { const all = window.__pace; window.__pace = null; return all })).slice(1).sort((a, b) => a - b); return { n: all.length, middle: all[Math.floor(all.length / 2)], late: all[Math.floor(all.length * 0.95)] } }
const say = ({ n, middle, late }) => `장면 ${n}개, 간격 가운데값 ${middle.toFixed(1)}ms, 95% ${late.toFixed(1)}ms`
const errors = []; let flatPicture, value
try {
  const { button, step } = h
  await h.ready(); await sleep(800); await app.view(1440, 900, 1)
  await step('평면의 색', async () => {
    const { page } = app; await h.openSeries(file('넓은 시계열.h5')); await hook(); await page.mouse.move(2, 2); await calm(); flatPicture = await keep()
    const area = await page.locator('.map-canvas').boundingBox(), limit = Number(await page.locator('.track [role=slider]').last().getAttribute('aria-valuenow')), spots = [[0.2, 0.42], [0.26, 0.45], [0.33, 0.5], [0.24, 0.6], [0.5, 0.62], [0.55, 0.68], [0.15, 0.65]].map(([x, y]) => [Math.round(area.x + area.width * x), Math.round(area.y + area.height * y)])
    const seen = await page.evaluate((spots) => { const [c] = window.__layers(), r = document.querySelector('.map-canvas').getBoundingClientRect(), g = c.getContext('2d'); return spots.map(([x, y]) => [...g.getImageData(x - r.left, y - r.top, 1, 1).data]) }, spots), read = [], off = []
    const selected = []
    for (const at of spots) {
      await page.mouse.click(...at)
      await sleep(250)
      await h.settled()
      const [row, column] = await here()
      const big = h.summary.locator('.reading .big')
      selected.push({ row, column, text: (await big.locator('strong').innerText()).trim(), empty: await big.evaluate(e => e.classList.contains('void')) })
      const ring = await ringed()
      off.push(Math.hypot(ring[0] - at[0], ring[1] - at[1]))
    }
    const tiles = await direct.call('analysis.previewBatch', {
      ...key, period: { measure: 'velocity' }, windows: selected.map(({ row, column }) => ({ row, column, height: 1, width: 1 }))
    })
    const same = tiles.length === spots.length && tiles.every((tile, i) => {
      const v = tile.values[0], cell = selected[i]
      return v === null ? cell.empty && tile.support[0] !== 'observed'
        : !cell.empty && cell.text === signed(v, 1) && tile.support[0] === 'observed'
    })
    read.push(...tiles.map(tile => tile.values[0]))
    check('평면: 선택 지점의 값과 결측이 엔진과 일치함', same && read.some(v => v === null) && read.some(v => v > 0) && read.some(v => v < 0), JSON.stringify({ selected, read }))
    const gap = (shift) => read.map((v, i) => v === null ? null : Math.max(...colour(v + shift, { layer: 'value', limit, scheme: 'light' }).map((part, n) => Math.abs(part - seen[i][n])))).filter((v) => v !== null), gaps = gap(0)
    check('평면: 지도의 색이 누른 칸의 값을 색 규칙에 넣은 색과 같음', gaps.length >= 5 && Math.max(...gaps) <= 6, `한도 ${limit}, 값 ${read.join(', ')}, 차이 ${gaps.map((g) => g.toFixed(1)).join(', ')}`); check('평면: 값을 어긋나게 읽으면 다르다고 판정함 (대조군)', Math.max(...gap(8)) > 6)
    check('평면: 가리킨 자리의 표시가 누른 자리에 놓임', Math.max(...off) <= 2, off.map((far) => far.toFixed(1)).join(', ')); await button('고른 칸 닫기').click(); await page.mouse.move(2, 2)
  })
  await step('높이 파일', async () => {
    const previous = await h.cell(...CELL)
    await button('입체로 보기').click(); await button('높이 파일 고르기').waitFor(); await calm(); check('높이 파일이 없으면 먼저 묻고 지도는 그대로', apart(flatPicture, await keep()) < 24)
    const ask = app.page.getByRole('region', { name: '높이 파일' }), text = () => h.flat(ask)
    await h.dialog(() => button('높이 파일 고르기').click(), file('다른 곳 높이.h5'))
    const alert = ask.getByRole('alert')
    await alert.waitFor()
    const away = await h.flat(alert), error = explain({ code: 'terrain_no_overlap', message: '' })
    const reason = error.detail || error.action
    const correct = outside && error.title.trim() && reason.trim() && away.includes(error.title) && away.includes(reason) && h.plain(away)
    const preserved = await button('북쪽을 위로').count() === 0 && await button('입체로 보기').getAttribute('aria-pressed') === 'false' &&
      await button('높이 파일 고르기').isEnabled() && (await here()).every((v, i) => v === CELL[i]) && await h.flat(h.summary.locator('.reading')) === previous
    check('다른 곳의 높이 파일은 적용하지 않고 원래 칸과 값을 유지함', correct && preserved, JSON.stringify({ outside, away, preserved }))
    await h.dialog(() => button('높이 파일 고르기').click(), file('단위 없는 높이.h5')); await button('적용하기').waitFor(); const unit = await text(); check('단위가 없는 파일은 단위를 묻고 땅을 세우지 않음', await ask.getByRole('combobox').isVisible() && await button('적용하기').isEnabled() && await h.flat(h.summary.locator('.reading')) === previous && await button('북쪽을 위로').count() === 0, unit)
    value = await h.cell(...CELL); await button('적용하기').click(); await button('북쪽을 위로').waitFor(); await calm(); check('단위를 고르면 땅이 서고 돌리는 단추가 나옴', await button('평면으로 보기').getAttribute('aria-pressed') === 'true' && apart(flatPicture, await keep()) > 60); await app.shot('입체')
    const elevation = await h.summary.locator('h2 small').filter({ hasText: /[\d,.]\s*m$/ }).innerText()
    const height = number(elevation.match(/[+−-]?\d[\d,.]*(?=\s*m$)/)?.[0] ?? '')
    check('고른 칸의 높이가 엔진 값과 같음', Number.isFinite(height) && Number.isFinite(truth) && Math.abs(height - truth) <= 2, `화면 ${height} m, 엔진 ${truth.toFixed(1)} m`); check('입체로 봐도 고른 칸의 값이 그대로', await h.flat(h.summary.locator('.reading')) === value, value); const off = await shaded([CELL, [500, 640], [700, 1240], [300, 300]]); check('입체: 칸마다 제 값의 색으로 칠해짐', !off.length, off.join(' / '))
  })
  await step('입체에서 고르기', async () => {
    const { page } = app, again = async (name) => { const wrong = []; for (const cell of [CELL, [700, 1160], [300, 300], [900, 1400]]) { await h.cell(...cell); await calm(); const at = await ringed(); await h.cell(...cell.map((n) => n - 60)); await page.mouse.click(...at); await sleep(400); const got = await here(); if (!near(got, cell)) wrong.push(`${cell} → ${got}`) } check(name, !wrong.length, wrong.join(' / ')) }
    await again('입체: 칸의 표시를 누르면 그 칸이 골라짐'); await button('오른쪽으로 돌리기 (])').click(); await button('오른쪽으로 돌리기 (])').click(); await calm(); await again('돌린 입체: 칸의 표시를 누르면 그 칸이 골라짐'); await app.shot('입체-돌림')
    const turned = () => button('북쪽을 위로').locator('span').evaluate((e) => Math.round(parseFloat(e.style.rotate || '0') * 180 / Math.PI)); const first = await turned(); await page.locator('.map-canvas').focus(); await page.keyboard.press(']'); await calm(); const second = await turned(); await button('북쪽을 위로').click(); await calm(); const third = await turned(); check('대괄호로 돌리고 북쪽 단추로 되돌림', Math.abs(first) === 60 && Math.abs(second) > Math.abs(first) && third === 0, `${first}° → ${second}° → ${third}°`)
    await page.mouse.move(2, 2); const before = await keep(); await button('땅의 높이').click(); const field = page.getByLabel('높이 강조'), automatic = await field.inputValue(), named = await field.evaluate((e) => e.selectedOptions[0].textContent)
    const [chosen] = await field.selectOption('1'); await page.keyboard.press('Escape'); await calm(); const plainLand = await keep(); check('높이 강조를 바꾸면 땅의 모양이 달라짐', automatic === '0' && chosen === '1' && /[1-9]\d*/.test(named) && apart(before, plainLand) > 40, named); await button('땅의 높이').click(); await field.selectOption('0'); await page.keyboard.press('Escape'); await calm()
    const held = await keep(); await page.evaluate(async () => { const more = document.querySelector('.map-canvas canvas').getContext('webgl2').getExtension('WEBGL_lose_context'); more.loseContext(); await new Promise((done) => setTimeout(done, 400)); more.restoreContext() }); await sleep(600); await calm(); const gap = apart(held, await keep()); check('GPU가 그림을 잃어도 같은 그림으로 돌아옴', gap < 6, `차이 ${gap}`)
  })
  await step('빠르기', async () => {
    const { page } = app, thumb = await page.locator('.track [role=slider]').last().boundingBox(), x = thumb.x + thumb.width / 2, y = thumb.y + thumb.height / 2; await page.mouse.move(x, y); await page.mouse.down(); const drag = await pace(async () => { for (let i = 0; i < 60; i++) { await page.mouse.move(x - 40 * Math.sin(i / 8) ** 2, y); await sleep(16) } }); await page.mouse.move(x, y); await page.mouse.up(); check('색 범위를 끄는 동안 장면이 끊기지 않음', drag.n > 30 && drag.middle < 25 && drag.late < 50, say(drag)); await page.mouse.move(2, 2)
    const area = await page.locator('.map-canvas').boundingBox(), [cx, cy] = [area.x + area.width * 0.4, area.y + area.height * 0.5]; await page.mouse.move(cx, cy); await page.mouse.down({ button: 'right' }); const turn = await pace(async () => { for (let i = 0; i < 60; i++) { await page.mouse.move(cx + i * 4, cy + Math.sin(i / 10) * 30); await sleep(16) } }); await page.mouse.up({ button: 'right' }); check('입체를 돌리는 동안 장면이 끊기지 않음', turn.n > 30 && turn.middle < 25 && turn.late < 50, say(turn)); await button('화면에 맞추기').click(); await button('북쪽을 위로').click(); await calm()
  })
  await step('처음 화면과 다시 열기', async () => {
    const { page } = app; await sleep(900); const tile = page.locator('.tile:not(.add)').first(), shape = async () => { await sleep(500); return tile.locator('img').evaluate((img) => { const c = Object.assign(document.createElement('canvas'), { width: 60, height: 40 }), g = c.getContext('2d'); g.drawImage(img, 0, 0, 60, 40); const { data } = g.getImageData(0, 0, 60, 40), at = (x, y) => data[(y * 60 + x) * 4 + 3], tinted = [...Array(2400).keys()].filter((i) => { const [r, g, b, a] = data.subarray(i * 4, i * 4 + 4); return a > 200 && Math.max(r, g, b) - Math.min(r, g, b) > 40 }), xs = tinted.map((i) => i % 60), ys = tinted.map((i) => Math.floor(i / 60)); return { corner: at(0, 0), middle: at(30, 20), tinted: tinted.length, box: [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)] } }) }
    await h.nav('모든 지도'); const raised = await shape(); check('처음 화면의 그림도 입체', raised.corner < 40 && raised.middle > 200, JSON.stringify(raised)); check('처음 화면의 입체 그림에 잰 곳과 둘레가 다 담김', raised.tinted > 40 && raised.box[0] >= 3 && raised.box[2] <= 56 && raised.box[1] >= 1 && raised.box[3] <= 37, JSON.stringify(raised)); await app.shot('입체-처음'); await tile.click(); await button('북쪽을 위로').waitFor({ timeout: 15_000 }); await calm(); check('다시 열면 묻지 않고 입체로 열림', await page.getByRole('region', { name: '높이 파일' }).count() === 0 && await button('평면으로 보기').isVisible())
    if (await button('고른 칸 닫기').count()) await button('고른 칸 닫기').click()
    await button('평면으로 보기').click()
    await page.mouse.move(2, 2)
    await sleep(600)
    await calm()
    const restored = await keep()
    const gap = flatPicture.length === restored.length ? apart(flatPicture, restored) : Infinity
    check('평면으로 되돌리면 처음과 같은 그림', gap < 6, `차이 ${gap} 그림 길이 ${restored.length}`)
    await app.view(1441, 900, 1)
    await app.view(1440, 900, 1)
    await sleep(400)
    await calm()
    const last = await keep()
    const resized = flatPicture.length === last.length ? apart(flatPicture, last) : Infinity
    check('창 크기를 바꿔도 복귀한 평면이 유지됨', resized < 6, `차이 ${resized}`)
    await sleep(900)
    await h.nav('모든 지도'); await sleep(500); await tile.click(); await calm(); check('평면으로 되돌린 지도는 다시 열어도 평면', await button('입체로 보기').isVisible() && await button('북쪽을 위로').count() === 0)
    await page.emulateMedia({ reducedMotion: 'reduce' }); await button('입체로 보기').click(); await button('북쪽을 위로').waitFor(); await sleep(250); const early = await keep(); await sleep(900); const settledGap = apart(early, await keep()); check('움직임 줄이기: 땅이 바로 섬', settledGap < 6, `차이 ${settledGap}`); await page.emulateMedia({ reducedMotion: 'no-preference' }); await sleep(900)
  })
  await step('작은 지도', async () => {
    await h.drop(file('velocity.h5')); await app.page.locator('.name', { hasText: 'velocity' }).waitFor({ timeout: 20_000 }); await calm(); await hook(); await button('입체로 보기').click(); await button('북쪽을 위로').waitFor({ timeout: 15_000 }); await calm(); await app.shot('입체-작은-지도')
    const off = await shaded([[15, 22], [15, 34], [4, 37], [26, 36], [20, 12]]); check('작은 지도도 입체에서 칸마다 제 값의 색으로 칠해짐', !off.length, off.join(' / ')); await h.cell(20, 30); await calm(); const at = await ringed(); await h.cell(5, 10); await app.page.mouse.click(...at); await sleep(400); const got = await here(); check('작은 지도: 칸의 표시를 누르면 그 칸이 골라짐', got.join() === '20,30', got.join())
  })
  errors.push(...app.errors); await app.close()
  app = await launch({ data }); h = hands(app)
  await h.step('다시 켜기', async () => {
    await h.ready()
    await sleep(800)
    for (const [name, rule] of [['넓은 시계열', '다시 켜도 입체로 보던 지도는 입체로 열림'], ['velocity', '작은 지도도 다시 켜면 입체로 복원됨']]) {
      const tile = app.page.locator('.tile:not(.add)').filter({ hasText: name })
      await tile.click()
      await h.button('북쪽을 위로').waitFor({ timeout: 20_000 })
      check(rule, await h.button('평면으로 보기').isVisible() && (await h.flat(app.page.locator('.name').first())).includes(name))
      await h.nav('모든 지도')
      await sleep(800)
    }
  })
  errors.push(...app.errors); await app.close(); check('화면 오류 없음', errors.length === 0, errors.join(' | ').slice(0, 300))
  app = await launch({ data, flags: BARE }); h = hands(app)
  await h.step('그릴 수 없는 PC', async () => {
    await h.ready(); await sleep(800); await app.page.locator('.tile:not(.add)').first().click(); const card = app.page.locator('.on-map .trouble'); await card.waitFor({ timeout: 20_000 }); const text = await h.flat(card); await app.shot('그릴-수-없는-PC'); check('그릴 수 없는 PC에서는 까닭을 말하고 표를 권함', h.plain(text) && await h.button('표로 보기', card).isVisible() && await h.button('입체로 보기').or(h.button('평면으로 보기')).count() === 1, text)
    await h.button('표로 보기', card).click(); const table = app.page.getByRole('table', { name: /표$/ }); await table.waitFor(); await app.page.waitForFunction(() => /\d행 \d+열/.test(document.querySelector('table tbody')?.textContent ?? ''), null, { timeout: 30_000 }); check('그릴 수 없는 PC에서도 표로 값을 읽음', /[+−]\d/.test(await h.flat(table)), (await h.flat(table)).slice(0, 90))
  })
} finally { await direct.close(); discard(box); await app.close() }
await clean(data); await sleep(300); discard(work); finish()
