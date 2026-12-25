// 창 크기와 보기 방식에 따라 화면이 다시 짜이는지, 그때 조각마다 앞 자리에서 새 자리로 이어지는지 본다. 창은 실제로 키우고 줄인다.
import { check, clean, finish, folder, launch, plan, sleep } from './app.mjs'
import { testInput } from './assemble.mjs'
import { hands } from './hands.mjs'
import { MAXIMIZE, picture, real, RESTORE, size } from './native.mjs'
import { join } from 'node:path'

const MOVES = ['넓게 보기', '오른쪽 펼치기', '최대화', '되돌리기', '칸 고르기', '칸 닫기', '구역 열기', '계산이 끝남', '구역 닫기', '표로 보기', '지도로 보기', '모든 지도로', '지도 펼치기', '설정으로', '위성자료로']
/** 일부러 망가뜨린 전환과 그 방법. 앱이 이렇게 되면 위의 항목이 실패해야 한다. */
const STILL = 'animation-duration: 0s !important; animation-delay: 0s !important', SPOILS = { '건너뛴': '', '도중에 끊긴': '', '움직임이 없는': STILL, '한 번에 튀는': 'animation-timing-function: steps(1) !important' }
const VIEWS = [['1440×900', 1440, 900], ['1920×1080', 1920, 1080]]
plan([
  '세 칸이 얇은 세로 선으로 나뉨', '가로로 가르는 선이 없음', '기간, 조절, 요약이 둥근 조각임',
  '최대화: 날짜별 그래프가 오른쪽에서 기간 위로 내려와 넓어짐', '최대화: 기간과 요약이 나란히 창 바닥까지 참', '되돌리면 앞의 배치와 같음',
  '전체 화면이 모니터를 다 덮고 바닥까지 참', '전체 화면을 끄면 앞의 자리와 크기', '최대화한 창에서 전체 화면을 켰다 끄면 최대화한 그대로', '전체 화면을 켜고 끌 때마다 화면의 크기가 한 번만 바뀜',
  '세로가 모자란 지도: 그래프가 내려오지 않고 카드 안에 남음', '세로가 모자란 지도: 창이 커지면 지도도 커짐', '어둡게 쓰던 앱은 켤 때부터 어두움',
  '넓게 보기: 기간과 그래프가 창 오른쪽 끝까지 넓어짐', '넓게 보기: 결과가 그래프 왼쪽 조각으로 옮겨 감', '넓게 보기: 오른쪽은 선과 바탕 없이 조작만 남음', '넓게 보기: 떠 있는 조작이 지도의 칸을 가리지 않음', '넓게 보기를 끄면 앞의 배치와 같음', '다시 켜도 넓게 보기가 남음',
  '넓게 보기: 결과 조각이 오른쪽에서 왼쪽까지 끊기지 않고 지나감', ...MOVES.map((name) => `${name}: 조각마다 이어서 움직임`), ...Object.keys(SPOILS).map((spoil) => `${spoil} 전환을 찾아냄 (대조군)`), '움직임을 줄이면 전환 없이 바로 바뀜',
  '전환이 도는 동안 지도에서 누른 칸이 골라짐', '전환이 도는 동안 움직이는 단추를 눌러도 눌림', '전환이 도는 동안 기간 손잡이를 끌면 따라옴', '전환이 도는 동안 위성자료의 지도를 눌러도 골라짐',
  ...VIEWS.flatMap(([view]) => [`모든 지도 ${view}: 창 바닥까지 참`, `모든 지도 ${view}: 자료 열기가 지도보다 크지 않음`, `설정 ${view}: 오른쪽 칸이 세로 선으로 나뉘고 바닥까지 참`]), '화면 오류 없음'
])
const data = folder(); let app = await launch({ data }), h = hands(app)
const errors = []
/** 배치를 바꾸는 움직임까지 끝난 다음에 자리를 잰다. */
const rest = async () => { await sleep(900); await h.still() }
const F11 = async () => { await app.page.keyboard.press('F11'); await rest(); return real(app.pid) }, F9 = async () => { await app.page.keyboard.press('F9'); await rest() }
/** 화면에 놓인 조각들의 자리와 테두리. */
const places = () => app.page.evaluate(() => {
  const at = (selector) => { const e = [...document.querySelectorAll(selector)].find((one) => one.checkVisibility()); if (!e) return null; const { left, top, right, bottom } = e.getBoundingClientRect(), s = getComputedStyle(e); return { left: Math.round(left), top: Math.round(top), right: Math.round(right), bottom: Math.round(bottom), radius: parseFloat(s.borderRadius) || 0, lines: [s.borderTopWidth, s.borderRightWidth, s.borderBottomWidth, s.borderLeftWidth].map(parseFloat), colour: s.borderLeftWidth === '1px' ? s.borderLeftColor : s.borderRightColor, ground: s.backgroundColor } }
  return { w: innerWidth, h: innerHeight, nav: at('.nav'), pane: at('.pane'), side: at('.side'), period: at('.period'), chart: at('.dock-plot, .summary .plot'), controls: at('.card.controls'), summary: at('.card.summary'), slot: at('.readout-slot'), zoom: at('.zoom') }
})
const wide = (one) => one ? one.right - one.left : 0
/** 화면이 시작한 전환을 하나씩 적는다. 그려진 장면을 세지 않고, 브라우저가 조각마다 만든 애니메이션의 처음과 끝, 길이, 끝까지 갔는지를 읽는다.
 *  장면이 몇 번 그려지는지는 이 PC에서 다른 프로그램이 GPU를 얼마나 쓰는지에 달려 있어 앱의 결함과 구별되지 않는다.
 *  animationstart가 건네는 animation만 쓴다. 전환 중에 document.getAnimations()를 부르면 이 브라우저(Chromium 159)의 화면 프로세스가 수십 번에 한 번 0xC000001D로 멈춘다. */
const listen = () => app.page.evaluate((spoils) => {
  window.__runs = []; window.__spoil = null; const real = Document.prototype.startViewTransition, root = document.documentElement; let run = null
  const style = document.head.appendChild(document.createElement('style'))
  const part = ({ pseudoElement }) => run && /^::view-transition-(group|new|old)\((.+)\)$/.exec(pseudoElement)
  addEventListener('animationstart', (event) => {
    const found = part(event); if (!found) return
    const [pseudo, kind, name] = found, { animation } = event, { delay, duration, endTime } = animation.effect.getComputedTiming(), frames = animation.effect.getKeyframes()
    run.open.push(pseudo); run.total = Math.max(run.total, endTime)
    const says = ({ offset, computedOffset, easing, composite, ...rest }) => JSON.stringify(rest)
    if (kind !== 'old' && duration > 0 && says(frames[0]) !== says(frames.at(-1)) && !frames.some(({ easing }) => easing.startsWith('step'))) run.moving.add(name)
    // 애니메이션의 시각을 1/60초씩 옮겨 지나갈 자리를 읽고 되돌린다. 그사이에 그려지는 장면은 없다.
    if (pseudo === '::view-transition-group(answer)') { const now = animation.currentTime; for (let at = 0; ; at = Math.min(duration, at + 1000 / 60)) { animation.currentTime = delay + at; run.path.push(Math.round(new DOMMatrix(getComputedStyle(root, pseudo).transform).e)); if (at >= duration) break } animation.currentTime = now }
    if (window.__held) { animation.pause(); window.__held.push(animation) }
    if (window.__spoil === '도중에 끊긴') run.turn.skipTransition()
  }, true)
  addEventListener('animationend', (event) => { const found = part(event); if (found && event.elapsedTime * 1000 >= event.animation.effect.getComputedTiming().duration - 1) run.open = run.open.filter((name) => name !== found[0]) }, true)
  document.startViewTransition = function (change) {
    style.textContent = spoils[window.__spoil] ? `::view-transition-group(*), ::view-transition-old(*), ::view-transition-new(*) { ${spoils[window.__spoil]} }` : ''
    const mine = run = { open: [], moving: new Set(), total: 0, path: [], ended: false, failed: null }, turn = mine.turn = real.call(document, change); window.__runs.push(mine)
    turn.ready.catch((error) => { mine.failed = error.name }); turn.finished.finally(() => { mine.ended = true })
    if (window.__spoil === '건너뛴') turn.skipTransition()
    return turn
  }
}, SPOILS)
/** 화면이 시작한 전환이 모두 끝날 때까지 기다렸다가 적은 것을 돌려준다. 전환이 없으면 빈 목록이다. */
const watch = async (act, spoil = null) => {
  await app.page.evaluate((spoil) => { window.__runs = []; window.__spoil = spoil }, spoil); await act()
  await app.page.waitForFunction(() => window.__runs.length, null, { timeout: 5_000 }).catch(() => {}); await sleep(300)
  await app.page.waitForFunction(() => window.__runs.every(({ ended }) => ended), null, { timeout: 15_000 }); await sleep(300)
  return app.page.evaluate(() => { window.__spoil = null; return window.__runs.map(({ turn, moving, ...run }) => ({ ...run, moving: moving.size })) })
}
/** 전환을 도는 채로 세워 두고 누른다. 누름이 전환보다 늦게 닿는 일이 없다. 앱이 누름을 받아 전환을 끝내지 않으면 세운 것을 풀어 준다. */
const press = async (where, act = () => app.page.keyboard.press('F9'), use = (at) => app.page.mouse.click(at.x, at.y)) => {
  const { page } = app; await page.evaluate(() => { window.__held = [] }); await act(); await page.waitForFunction(() => window.__held.length, null, { timeout: 5_000 })
  const at = await where(); await use(at); await page.evaluate(() => { window.__held.forEach((animation) => animation.play()); window.__held = null }); await rest(); return at
}
/** 전환에서 잘못된 점. 없으면 빈 글이다. */
const wrong = (run, least) => !run ? '전환이 없음' : run.failed ? `건너뜀 (${run.failed})` : run.open.length ? `끝까지 가지 않은 조각 ${run.open.length}개` : run.moving < least ? `움직인 조각 ${run.moving}개` : run.total <= 300 || run.total > 900 ? `길이 ${Math.round(run.total)}ms` : ''
const moved = async (name, act, least = 3) => { const runs = await watch(act), last = runs.at(-1), why = wrong(last, least); check(`${name}: 조각마다 이어서 움직임`, !why, why || `${last.moving}조각 ${Math.round(last.total)}ms`) }

try {
  await h.ready(); await app.page.waitForFunction(() => !document.querySelector('.item[aria-disabled]'), null, { timeout: 30_000 }); real(app.pid, size(1343, 690))
  await h.button('가상 자료로 해 보기').click(); await h.settled(); await h.cell(0, 3); await listen(); await rest()
  // 칸을 고르면 요약이 보이게 오른쪽이 굴러가 있을 수 있다. 되돌린 배치와는 맨 위에서 견준다.
  await app.page.evaluate(() => { document.querySelector('.side').scrollTop = 0 })
  const small = await places()
  await h.step('세 칸', async () => {
    const { nav, pane, side, period, controls, summary } = small, thin = (one, edge) => one.lines[edge] === 1
    check('세 칸이 얇은 세로 선으로 나뉨', thin(nav, 1) && thin(side, 3) && nav.colour === side.colour && nav.right === pane.left && side.right === small.w && [nav, side].every((one) => one.top === 0 && one.bottom === small.h), `${nav.right} / ${side.left} / ${small.w}`)
    check('가로로 가르는 선이 없음', [nav, pane, side, period, controls, summary].every((one) => !one.lines[0] && !one.lines[2]))
    check('기간, 조절, 요약이 둥근 조각임', [period, controls, summary].every((one) => one.radius >= 10) && period.left - pane.left >= 8 && side.left - period.right >= 8 && small.h - period.bottom >= 8 && controls.left - side.left >= 8, [period, controls, summary].map((one) => one.radius).join())
  })
  await h.step('최대화', async () => {
    real(app.pid, MAXIMIZE); await rest(); const now = await places(), { period, summary, chart } = now
    check('최대화: 날짜별 그래프가 오른쪽에서 기간 위로 내려와 넓어짐', small.chart.left > small.side.left && chart.right < now.side.left && chart.top >= period.top && wide(chart) > 2 * wide(small.chart), `${wide(small.chart)} → ${wide(chart)}`)
    check('최대화: 기간과 요약이 나란히 창 바닥까지 참', now.h > small.h && Math.abs(period.top - summary.top) <= 1 && Math.abs(period.bottom - summary.bottom) <= 1 && now.h - period.bottom <= 14, `기간 ${period.top}–${period.bottom}, 요약 ${summary.top}–${summary.bottom}, 창 ${now.h}`)
    const full = await F11(), whole = await places(); real(app.pid, picture('layout-전체 화면')); check('전체 화면이 모니터를 다 덮고 바닥까지 참', full.whole && whole.h > now.h && whole.h - whole.period.bottom <= 14 && whole.side.bottom === whole.h, `${full.w}×${full.h}, 기간의 아래 ${whole.period.bottom}/${whole.h}`)
    const back = await F11(); check('최대화한 창에서 전체 화면을 켰다 끄면 최대화한 그대로', back.max && !back.whole && JSON.stringify(await places()) === JSON.stringify(now), `${back.w}×${back.h}`)
    real(app.pid, RESTORE); await rest(); const again = await places(); check('되돌리면 앞의 배치와 같음', JSON.stringify(again) === JSON.stringify(small))
  })
  await h.step('창에서 전체 화면', async () => {
    const before = real(app.pid); await app.page.evaluate(() => { window.__sizes = []; addEventListener('resize', () => window.__sizes.push(`${innerWidth}×${innerHeight}`)) }); await F11(); const after = await F11(), sizes = await app.page.evaluate(() => window.__sizes)
    check('전체 화면을 켜고 끌 때마다 화면의 크기가 한 번만 바뀜', sizes.length === 2, sizes.join(' → '))
    check('전체 화면을 끄면 앞의 자리와 크기', ['x', 'y', 'w', 'h', 'max'].every((key) => before[key] === after[key]), `${before.w}×${before.h} → ${after.w}×${after.h}`)
  })
  await h.step('넓게 보기', async () => {
    real(app.pid, MAXIMIZE); await rest(); const before = await places(), value = await h.flat(h.summary.locator('.big'))
    const run = (await watch(() => app.page.keyboard.press('F9'))).at(-1), steps = [...new Set(run?.path)], now = await places(), { period, slot, side, controls, chart } = now
    check('넓게 보기: 결과 조각이 오른쪽에서 왼쪽까지 끊기지 않고 지나감', !wrong(run, 3) && steps.length >= 10 && steps.every((x, i) => !i || x < steps[i - 1]) && Math.abs(steps.at(-1) - slot.left) <= 3 && Math.max(...steps.slice(1).map((x, i) => steps[i] - x)) < wide(now.pane) / 3, wrong(run, 3) || steps.join(' '))
    check('넓게 보기: 기간과 그래프가 창 오른쪽 끝까지 넓어짐', now.w - period.right <= 14 && chart.right > before.side.left && wide(period) > wide(before.period) - wide(slot), `기간 ${before.period.left}–${before.period.right} → ${period.left}–${period.right}`)
    check('넓게 보기: 결과가 그래프 왼쪽 조각으로 옮겨 감', !now.summary && slot.right < period.left && slot.top === period.top && slot.radius >= 10 && await h.flat(app.page.locator('.readout-slot .big')) === value && before.summary.left > before.period.right, value)
    const text = await h.flat(h.controls)
    check('넓게 보기: 오른쪽은 선과 바탕 없이 조작만 남음', side.lines.every((one) => !one) && side.ground === 'rgba(0, 0, 0, 0)' && wide(controls) < wide(before.controls) && controls.bottom - controls.top < before.controls.bottom - before.controls.top && !/기준점|측정 방향/.test(text) && /연간 속도/.test(text) && await h.button('지도 저장').isVisible(), text)
    const hidden = []; for (let row = 0; row < 2; row++) for (let column = 0; column < 4; column++) { const at = await h.spot(row, column, 2, 4); if (!await app.page.evaluate(([x, y]) => document.elementFromPoint(x, y)?.tagName === 'CANVAS', at)) hidden.push(`${row}행 ${column}열`) }
    check('넓게 보기: 떠 있는 조작이 지도의 칸을 가리지 않음', !hidden.length, hidden.join()); real(app.pid, picture('layout-넓게 보기'))
    await F9(); check('넓게 보기를 끄면 앞의 배치와 같음', JSON.stringify(await places()) === JSON.stringify(before))
  })
  await h.step('움직임', async () => {
    const { page } = app, { button, nav } = h
    await moved('넓게 보기', F9); await moved('오른쪽 펼치기', F9); await moved('되돌리기', async () => real(app.pid, RESTORE)); await moved('최대화', async () => real(app.pid, MAXIMIZE))
    await moved('칸 닫기', () => button('고른 칸 닫기').click(), 2); await moved('칸 고르기', async () => page.mouse.click(...await h.spot(0, 3, 2, 4)), 2)
    await moved('구역 열기', () => nav('구역')); await moved('계산이 끝남', async () => { await button('구역 나누기').click(); await page.locator('.counts').waitFor({ timeout: 30_000 }) }); await moved('구역 닫기', () => button('구역 닫기').click())
    await moved('표로 보기', () => button('표로 보기').click(), 1); await moved('지도로 보기', () => button('지도로 보기').click(), 1)
    await moved('모든 지도로', () => nav('모든 지도')); await moved('지도 펼치기', () => page.locator('.tile:not(.add)').first().click()); await h.settled(); await moved('설정으로', () => nav('설정')); await moved('위성자료로', () => nav('위성자료')); await nav('가상 예제'); await h.settled(); await sleep(700)
  })
  await h.step('망가진 전환', async () => { for (const spoil of Object.keys(SPOILS)) { const why = wrong((await watch(() => app.page.keyboard.press('F9'), spoil)).at(-1), 3); check(`${spoil} 전환을 찾아냄 (대조군)`, !!why, why) } })
  await h.step('전환 중에 누름', async () => {
    await h.cell(0, 3); await rest(); await press(async () => { const [x, y] = await h.spot(1, 2, 2, 4); return { x, y } }); const text = await h.flat(app.page.locator('.readout h2')); check('전환이 도는 동안 지도에서 누른 칸이 골라짐', text.startsWith('1행 2열'), text)
    const table = await h.button('표로 보기').boundingBox(), from = table.x + table.width / 2, { x, covered } = await press(() => app.page.evaluate(() => { const r = document.querySelector('.zoom button[aria-label="표로 보기"]').getBoundingClientRect(), x = r.x + r.width / 2, y = r.y + r.height / 2; return { x, y, covered: !document.elementFromPoint(x, y).closest('.zoom') } }))
    check('전환이 도는 동안 움직이는 단추를 눌러도 눌림', covered && Math.abs(from - x) > 5 && await h.button('지도로 보기').count() === 1, covered ? `${Math.round(from)} → ${Math.round(x)}` : '그때 단추가 움직이고 있지 않음'); await h.button('지도로 보기').click(); await rest()
    const { page } = app, thumb = page.locator('.days [role=slider]').first(), day = () => thumb.getAttribute('aria-valuenow'), before = await day()
    await press(async () => { const { x, y, width, height } = await thumb.boundingBox(), rail = await page.locator('.days').boundingBox(); return { x: x + width / 2, y: y + height / 2, to: rail.x + rail.width * 0.4 } }, undefined, async ({ x, y, to }) => { await page.mouse.move(x, y); await page.mouse.down(); await page.mouse.move(to, y, { steps: 5 }); await page.mouse.up() }); await h.settled(); const after = await day()
    check('전환이 도는 동안 기간 손잡이를 끌면 따라옴', before !== after, `${before} → ${after}`); await thumb.focus(); await page.keyboard.press('Home'); await h.settled(); await page.keyboard.press('F9'); await rest(); await h.nav('설정'); await rest()
    const chosen = () => page.getByLabel('찾을 곳', { exact: true }).evaluate((e) => e.selectedOptions[0].textContent); await press(async () => { const box = await page.locator('.chart').boundingBox(); return { x: box.x + box.width * 0.3, y: box.y + box.height * 0.6 } }, () => h.nav('위성자료')); const spot = await chosen(); check('전환이 도는 동안 위성자료의 지도를 눌러도 골라짐', /^\d+\.\d+, \d+\.\d+$/.test(spot), spot); await h.nav('가상 예제'); await h.settled(); await rest()
  })
  await h.step('움직임 줄이기', async () => {
    const { page } = app; const setting = (value) => page.waitForFunction((value) => (document.documentElement.dataset.motion === 'reduced') === value, value, { timeout: 5_000 }); await page.emulateMedia({ reducedMotion: 'reduce' }); await setting(true); await rest(); await page.evaluate(() => { window.__runs = [] })
    await page.keyboard.press('F9'); await page.locator('.study.merged').waitFor({ timeout: 5_000 }); await sleep(900); const runs = await page.evaluate(() => window.__runs.length)
    check('움직임을 줄이면 전환 없이 바로 바뀜', runs === 0, `전환 ${runs}번`); await page.emulateMedia({ reducedMotion: null }); await setting(false)
  })
  await h.step('세로가 모자란 지도', async () => {
    await F9(); real(app.pid, `${RESTORE}; ${size(1280, 800)}`); await h.openSeries(join(testInput(), '실측 대조', '등간격.h5')); await rest()
    // 축척 막대의 길이와 그 막대가 뜻하는 거리로 지금 그려진 지도의 배율을 읽는다.
    const read = async () => { const { period, chart, side, summary } = await places(), scale = await app.page.evaluate(() => { const [, far, unit] = /([\d.,]+) (k?m)/.exec(document.querySelector('.ruler').ariaLabel); return document.querySelector('.ruler i').getBoundingClientRect().width / Number(far.replace(',', '')) / (unit === 'km' ? 1000 : 1) }); return { scale, low: period.bottom - period.top, inside: !!chart && chart.left > side.left && chart.bottom <= summary.bottom } }
    const small = await read(); real(app.pid, MAXIMIZE); await rest(); const large = await read(); await F11(); const whole = await read(); real(app.pid, picture('layout-세로가 모자란 지도')); await F11(); const all = [small, large, whole], says = all.map(({ scale, low }) => `${(scale * 1000).toFixed(0)}px/km, 기간 ${low}`).join(' → ')
    check('세로가 모자란 지도: 그래프가 내려오지 않고 카드 안에 남음', all.every(({ low, inside }) => low === 60 && inside), says)
    check('세로가 모자란 지도: 창이 커지면 지도도 커짐', large.scale > small.scale * 0.97 && whole.scale > large.scale && whole.scale > small.scale * 1.05, says)
    real(app.pid, RESTORE); await F9()
  })
  for (const [view, w, tall] of VIEWS) await h.step(view, async () => {
    await app.view(w, tall, 1); await h.nav('모든 지도'); await rest(); const low = await app.page.evaluate(() => Math.max(...[...document.querySelectorAll('.tile')].map((e) => e.getBoundingClientRect().bottom))), first = await app.page.locator('.tile img').first().boundingBox()
    check(`모든 지도 ${view}: 창 바닥까지 참`, tall - low >= 0 && tall - low <= 40 && first.width > w / 6, `아래 ${Math.round(low)}/${tall}, 첫 그림 ${Math.round(first.width)}×${Math.round(first.height)}`)
    const [add, map] = await app.page.evaluate(() => ['.tile.add', '.tile:not(.add)'].map((one) => { const { width, height } = document.querySelector(one).getBoundingClientRect(); return Math.round(width * height) })); check(`모든 지도 ${view}: 자료 열기가 지도보다 크지 않음`, add <= map * 1.02, `${add} / ${map}`)
    await h.nav('설정'); await rest(); const right = await app.page.evaluate(() => { const e = document.querySelector('.settings .keyboard'), { left, right, top, bottom } = e.getBoundingClientRect(); return { left, right, top, bottom, line: getComputedStyle(e).borderLeftWidth } })
    check(`설정 ${view}: 오른쪽 칸이 세로 선으로 나뉘고 바닥까지 참`, right.line === '1px' && right.right === w && right.top === 0 && right.bottom >= tall, JSON.stringify(right)); if (w === VIEWS.at(-1)[1]) { await h.nav('가상 예제'); await h.settled() }
  })
  await h.step('다시 켬', async () => { errors.push(...app.errors); await sleep(600); await app.close(); app = await launch({ data }); h = hands(app); await h.ready(); await app.page.locator('.tile:not(.add)').first().click(); await h.settled(); check('다시 켜도 넓게 보기가 남음', await app.page.locator('.study.merged').count() === 1) })
  await h.step('주제', async () => {
    await h.nav('설정'); await h.radio('어둡게').click(); await sleep(900); errors.push(...app.errors); await app.close(); app = await launch({ data }); h = hands(app)
    const now = await app.page.evaluate(() => [location.hash, document.documentElement.dataset.theme]); check('어둡게 쓰던 앱은 켤 때부터 어두움', now.join() === '#dark,dark', now.join())
  })
  errors.push(...app.errors); check('화면 오류 없음', errors.length === 0, errors.join(' | ').slice(0, 300))
} finally { await app.close() }
await clean(data); finish()
