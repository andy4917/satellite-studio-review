// 화면마다 제목과 글의 줄이 맞는지, 눈금과 축척과 조작이 지도의 끝에 맞는지 본다. 자리는 그려진 화소와 글자에서 읽는다.
import { join } from 'node:path'
import { check, clean, finish, folder, launch, plan, sleep } from './app.mjs'
import { discard } from './assemble.mjs'
import { hands } from './hands.mjs'
import { inputs } from './inputs.mjs'

const VIEWS = [[1000, 700], [1341, 765], [1920, 1080]], NEAR = 1.01
plan([
  ...VIEWS.flatMap(([w, t]) => [`${w}×${t}: 제목이 화면마다 같은 자리, 같은 크기`, `${w}×${t}: 지도의 오른쪽 끝이 조작, 기간과 같은 줄`, `${w}×${t}: 축척이 지도의 왼쪽 끝에서 시작함`, `${w}×${t}: 위쪽 눈금이 지도 바로 위에 붙음`, `${w}×${t}: 땅 이름이 지도의 끝에 걸치지 않음`]),
  '넓게 보기: 지도의 오른쪽 끝이 지도 단추와 같은 줄', '넓게 보기: 카드 아래로 내려간 지도의 오른쪽 끝이 기간과 같은 줄', '넓은 지도의 네 모서리가 둥금', '지도의 제목, 그래프의 제목, 시작일이 같은 줄에서 시작함', '쓸 수 없는 지도 단추가 고른 단추처럼 보이지 않음', '그래프 옆의 요약이 큰 숫자와 위치를 보임', '자료 열기 칸이 지도 칸과 같은 높이에서 끝남', '화면 오류 없음'
])
const { work, folder: files } = inputs(), data = folder(), app = await launch({ data }), h = hands(app), { page } = app
const near = (list) => list.every((one) => Number.isFinite(one)) && Math.max(...list) - Math.min(...list) <= NEAR, says = (list) => list.map((one) => typeof one === 'number' ? one.toFixed(1) : one).join(', ')
/** 요소 안의 글자가 시작하는 자리. 단추의 여백은 빼고 잰다. */
const text = (selector) => page.evaluate((selector) => {
  const e = [...document.querySelectorAll(selector)].find((one) => one.checkVisibility()); if (!e) return null
  const walk = document.createTreeWalker(e, NodeFilter.SHOW_TEXT); let node = walk.nextNode(); while (node && !node.data.trim()) node = walk.nextNode()
  const range = document.createRange(); range.selectNodeContents(node); const { left, top, bottom } = range.getBoundingClientRect(), pane = document.querySelector('.pane').getBoundingClientRect()
  return { left: left - pane.left, middle: (top + bottom) / 2, size: parseFloat(getComputedStyle(node.parentElement).fontSize) }
}, selector)
const edge = (selector, side, last = false) => page.evaluate(([selector, side, last]) => { const all = [...document.querySelectorAll(selector)].filter((one) => one.checkVisibility()); return (last ? all.at(-1) : all[0])?.getBoundingClientRect()[side] ?? null }, [selector, side, last])
/** 자료가 그려진 네모와 모서리의 화소. */
const sheet = () => page.evaluate(() => {
  const [c] = window.__layers(), box = document.querySelector('.map-canvas').getBoundingClientRect(), { data, width, height } = c.getContext('2d').getImageData(0, 0, c.width, c.height), k = box.width / width, solid = (x, y) => data[(y * width + x) * 4 + 3] > 200
  let left = width, right = 0, top = height, bottom = 0
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) if (solid(x, y)) { if (x < left) left = x; if (x > right) right = x; if (y < top) top = y; if (y > bottom) bottom = y }
  const corners = [[left, top], [right, top], [right, bottom], [left, bottom]].map(([x, y]) => solid(x, y)), sides = [[(left + right) >> 1, top], [right, (top + bottom) >> 1], [(left + right) >> 1, bottom], [left, (top + bottom) >> 1]].map(([x, y]) => solid(x, y))
  return { left: box.left + left * k, right: box.left + (right + 1) * k, top: box.top + top * k, bottom: box.top + (bottom + 1) * k, corners, sides }
})
/** 마지막 장면에 적힌 글자와 그 자리. */
const written = () => page.evaluate(() => { const box = document.querySelector('.map-canvas').getBoundingClientRect(); return window.__written.map(({ x, y, ...one }) => ({ ...one, x: x + box.left, y: y + box.top })) })
await page.evaluate(() => {
  const pen = CanvasRenderingContext2D.prototype, { clearRect, fillText } = pen, own = (g) => g.canvas.matches?.('.map-canvas canvas'); window.__written = []
  pen.clearRect = function (...box) { if (own(this)) window.__written = []; return clearRect.apply(this, box) }
  pen.fillText = function (text, x, y, ...rest) { if (own(this) && this.globalAlpha > 0.9) { const { a, b, c, d, e, f } = this.getTransform(), ratio = devicePixelRatio; window.__written.push({ text: String(text), x: (a * x + c * y + e) / ratio, y: (b * x + d * y + f) / ratio, half: this.measureText(text).width / 2, size: parseFloat(/([\d.]+)px/.exec(this.font)[1]) }) } return fillText.call(this, text, x, y, ...rest) }
})

try {
  await h.ready()
  await h.button('예제 열기').click(); await h.settled(); await h.nav('모든 지도'); await sleep(900)
  await h.openSeries(join(files, '넓은 시계열.h5')); await sleep(900)
  for (const [w, t] of VIEWS) {
    const name = `${w}×${t}`; await app.view(w, t, 2); await sleep(1100); await h.still()
    const title = [await text('.name h1, .name .title')], map = await sheet(), words = await written(), of = (test) => words.filter(({ text }) => test.test(text))
    const right = [map.right, await edge('.zoom', 'right', true), await edge('.period', 'right')]; check(`${name}: 지도의 오른쪽 끝이 조작, 기간과 같은 줄`, near(right), says(right))
    const left = [map.left, await edge('.ruler i', 'left')]; check(`${name}: 축척이 지도의 왼쪽 끝에서 시작함`, near(left), says(left))
    const above = of(/^1\d\d\.\d+°$/), gaps = above.map(({ y }) => map.top - y); check(`${name}: 위쪽 눈금이 지도 바로 위에 붙음`, above.length > 0 && gaps.every((gap) => gap > 8 && gap < 18) && above.every(({ x }) => x >= map.left && x <= map.right), says(gaps))
    const names = of(/^[가-힣]{2,}[시군구읍면동리산]$/), over = names.filter(({ x, y, half, size }) => x - half < map.left || x + half > map.right || y - size / 2 < map.top || y + size / 2 > map.bottom); check(`${name}: 땅 이름이 지도의 끝에 걸치지 않음`, names.length > 1 && !over.length, over.length ? over.map(({ text }) => text).join() : names.map(({ text }) => text).join())
    if (w === 1920) check('넓은 지도의 네 모서리가 둥금', map.corners.every((one) => !one) && map.sides.every(Boolean), `모서리 ${map.corners.filter(Boolean).length}개, 변 ${map.sides.filter(Boolean).length}개`)
    for (const where of ['모든 지도', '위성자료', '설정']) { await h.nav(where); await sleep(700); await h.still(); title.push(await text('.pane h1')) }
    check(`${name}: 제목이 화면마다 같은 자리, 같은 크기`, title.every(Boolean) && near(title.map(({ left }) => left)) && near(title.map(({ middle }) => middle)) && new Set(title.map(({ size }) => size)).size === 1, title.map((one) => one && `${one.left.toFixed(1)} ${one.middle.toFixed(1)} ${one.size}px`).join(' / '))
    if (w === 1920) { await h.nav('모든 지도'); await sleep(700); await h.still(); const ends = await page.locator('.cards').evaluate((e) => { const add = e.querySelector('.tile.add .picture').getBoundingClientRect().bottom, maps = [...e.querySelectorAll('.tile:not(.add) .picture')].map((one) => one.getBoundingClientRect().bottom); return [add, Math.max(...maps)] }); check('자료 열기 칸이 지도 칸과 같은 높이에서 끝남', near(ends), says(ends)) }
    else await h.nav('모든 지도')
    await sleep(500); await page.locator('.tile', { hasText: w === 1920 ? '가상 예제' : '넓은 시계열' }).click(); await h.settled(); await sleep(700)
  }
  await h.nav('모든 지도'); await sleep(500); await page.locator('.tile', { hasText: '넓은 시계열' }).click(); await h.settled(); await page.keyboard.press('F9')
  const beside = async (w, t) => { await app.view(w, t, 2); await sleep(1300); await h.still(); return { map: await sheet(), card: await edge('.side .card', 'bottom'), zoom: await edge('.zoom', 'right', true), period: await edge('.period', 'right') } }
  const open = await beside(1341, 765), under = await beside(1000, 1300)
  check('넓게 보기: 지도의 오른쪽 끝이 지도 단추와 같은 줄', open.map.top < open.card && near([open.map.right, open.zoom]), says([open.map.right, open.zoom]))
  check('넓게 보기: 카드 아래로 내려간 지도의 오른쪽 끝이 기간과 같은 줄', under.map.top > under.card && near([under.map.right, under.period]), `${says([under.map.right, under.period])}, 지도 위 ${under.map.top.toFixed(0)} 카드 아래 ${under.card?.toFixed(0)}`)
  await page.keyboard.press('F9'); await app.view(1920, 1080, 2); await h.nav('모든 지도'); await sleep(700); await page.locator('.tile', { hasText: '가상 예제' }).click(); await h.settled(); await sleep(900)
  const starts = [await text('.name .title'), await text('.dock-plot .axis-name strong'), await text('.stamp')]; check('지도의 제목, 그래프의 제목, 시작일이 같은 줄에서 시작함', starts.every(Boolean) && near(starts.map(({ left }) => left)), says(starts.map((one) => one?.left)))
  const plain = await page.locator('.zoom .button[aria-disabled]').evaluateAll((all) => all.map((e) => getComputedStyle(e).backgroundColor)); check('쓸 수 없는 지도 단추가 고른 단추처럼 보이지 않음', plain.length > 0 && plain.every((one) => /, 0\)$|transparent/.test(one)), plain.join())
  const top = await page.locator('.overview button').first().evaluate((e) => ({ size: parseFloat(getComputedStyle(e.querySelector('b')).fontSize), place: e.querySelector('.spot')?.checkVisibility() ? e.querySelector('.spot').textContent : '' })); check('그래프 옆의 요약이 큰 숫자와 위치를 보임', top.size >= 28 && /^\d+행 \d+열$/.test(top.place), `${top.size}px ${top.place}`)
  check('화면 오류 없음', app.errors.length === 0, app.errors.join(' / '))
} finally { await app.close(); await clean(data); discard(work) }
finish()
