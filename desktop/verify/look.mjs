// 배율, 좁은 창, 어두운 화면, 넓은 창, 움직임 줄이기, 전환의 중간 장면, 넓은 지도의 읽기 순서, 바뀐 원본 안내를 실제 앱에서 본다.
// 배율과 창 크기는 WebView2의 화면 지표를 바꿔 만든다. 실제 모니터 배율을 바꾸지는 않는다.
import { copyFileSync } from 'node:fs'
import { join } from 'node:path'
import { check, clean, finish, folder, launch, plan, sleep } from './app.mjs'
import { discard, testInput } from './assemble.mjs'
import { audit as inspect } from './audit.mjs'
import { hands } from './hands.mjs'
import { badCopy, longCopy } from '../ui/scripts/copy.mjs'
import { lengthy } from '../ui/scripts/words.mjs'
import { inputs } from './inputs.mjs'

const VIEWS = [['150%', 1280, 720, 1.5, 'light'], ['좁은 창', 760, 560, 1.5, 'light'], ['어두운 화면', 1343, 795, 2, 'dark'], ['넓은 창', 1920, 1080, 1, 'light']]
const SCREENS = ['모든 지도', '지도', '고른 칸', '작은 창들', '칸 비교', '표', '현장 대조', '대조 결과', '비탈면', '구역', '방향별 이동거리', '기록', '검색', '자료 열기', '위성자료', '시계열 만들기', '설정', '속도 지도', 'GeoTIFF', 'ZIP']
plan([
  ...VIEWS.flatMap(([view]) => [...SCREENS.map((screen) => `${view}, ${screen}: 잘리거나 겹치거나 창 밖으로 나간 것 없음`), `${view}: 조절 카드가 스크롤 없이 보임`]),
  '첫 화면: 잘리거나 겹치거나 창 밖으로 나간 것 없음', '일부러 어긋낸 배치를 찾아냄', '일부러 어색하게 나눈 줄과 쓰지 않는 말을 찾아냄', '소스의 모든 글에 쓰지 않는 말과 긴 설명이 없음', '일부러 적은 두 문장과 긴 설명을 찾아냄 (대조군)', '확대해도 이름, 번호, 축척이 지도 색 위에 얹히지 않음', '1440×900에서 넓은 지도가 창 너비의 절반을 넘음',
  '처음 화면의 그림에서 지도가 펼쳐짐', '지도가 처음 화면의 그림 자리로 접힘', '메뉴가 중간 너비를 거쳐 접힘', '한 번에 튀는 메뉴를 찾아냄 (대조군)', '접히는 도중 다시 누르면 그 자리에서 되돌아감', '고른 항목 표시가 이동하며 바뀜', '작은 창이 이전 화면 위에서 나타남', '새 값을 읽는 동안 앞 지도를 앞 조건의 것이라고 표시',
  '움직임 줄이기: 메뉴가 바로 접힘', '움직임 줄이기: 고른 항목 표시가 바로 바뀜', '움직임 줄이기: 확대가 바로 끝남', '움직임 줄이기: 지도가 바로 열림',
  '넓은 지도에서 기준을 바꿔도 값과 날짜별 그래프가 함께 나옴', '바뀐 원본을 고른 칸에서 알림', '화면 오류 없음'
])
const provided = testInput('실측 대조/등간격.h5', '실측 대조/상행.h5', '실측 대조/하행.h5'), survey = (name) => join(provided, '실측 대조', name), { work, folder: files } = inputs()
const data = folder(), app = await launch({ data }), h = hands(app), { page, button, radio, nav, summary, controls, flat, cell, step } = h, audit = () => inspect(page)
/** 앱의 시계만 느리게 돌린다. 앱이 하는 일과 거치는 장면은 그대로다. 제 속도로 세면 PC가 바빠 장면 몇 개를 놓친 것과 앱이 움직임을 건너뛴 것이 구별되지 않는다. */
const SLOW = 8, pace = async (slow) => {
  const session = app.session ??= await page.context().newCDPSession(page); await session.send('Animation.enable'); await session.send('Animation.setPlaybackRate', { playbackRate: 1 / slow })
  await page.evaluate((slow) => { const real = window.__clock ??= { now: performance.now.bind(performance), frame: requestAnimationFrame.bind(window) }, from = real.now(), at = (t) => from + (t - from) / slow; performance.now = slow === 1 ? real.now : () => at(real.now()); window.requestAnimationFrame = slow === 1 ? real.frame : (draw) => real.frame(() => draw(at(real.now()))) }, slow)
}
const slowly = async (act) => { await pace(SLOW); try { return await act() } finally { await pace(1) } }
/** 요소의 위치와 너비와 투명도를 화면 갱신마다 적는다. */
const watch = (selector, ms) => page.evaluate(([selector, ms]) => { const seen = []; window.__seen = new Promise((done) => { const from = performance.now(); const next = () => { const e = document.querySelector(selector), r = e?.getBoundingClientRect(), t = performance.now() - from; seen.push(e ? { t, x: r.left, w: r.width, o: Number(getComputedStyle(e).opacity) } : { t, x: null, w: null }); if (t < ms) requestAnimationFrame(next); else done(seen) }; next() }) }, [selector, ms])
const seen = () => page.evaluate(() => window.__seen)
const between = (frames, key, a, b) => frames.filter((frame) => frame[key] !== null && frame[key] > Math.min(a, b) + 1.5 && frame[key] < Math.max(a, b) - 1.5).length
/** 미끄러지는 흰 조각은 의사 요소라 계산된 이동 값을 읽는다. */
const slide = (ms) => page.evaluate((ms) => { const e = document.querySelector('.controls .segmented'), all = []; window.__seen = new Promise((done) => { const from = performance.now(); const next = () => { const { translate, width } = getComputedStyle(e, '::before'); all.push(translate.includes('%') ? parseFloat(translate) / 100 * parseFloat(width) : parseFloat(translate) || 0); if (performance.now() - from < ms) requestAnimationFrame(next); else done(all) }; next() }) }, ms)
/** 지도가 장면마다 스스로 그린 폭을 적는다. 화소를 읽어 재면 읽는 일이 장면을 빼앗아, 재는 쪽이 움직임을 끊는다. */
const drawn = async (act) => { await page.evaluate(() => {
  const all = [], strip = Object.assign(document.createElement('canvas'), { height: 24 }), g = strip.getContext('2d', { willReadFrequently: true })
  window.__painted = (canvas) => {
    if (strip.width !== canvas.width) strip.width = canvas.width; else g.clearRect(0, 0, strip.width, strip.height)
    g.drawImage(canvas, 0, 0, strip.width, strip.height); const { data } = g.getImageData(0, 0, strip.width, strip.height); let left = strip.width, right = -1
    for (let i = 3; i < data.length; i += 4) if (data[i] > 8) { const x = (i >> 2) % strip.width; if (x < left) left = x; if (x > right) right = x }
    if (right > left) all.push({ w: (right + 1 - left) * canvas.ownerDocument.querySelector('.map-canvas').getBoundingClientRect().width / canvas.width })
  }
  window.__drawn = async () => { for (let n = -1; n !== all.length;) { n = all.length; await new Promise((done) => setTimeout(done, 500)) } window.__painted = null; return all }
}); return slowly(async () => { await act(); await h.settled(); return page.evaluate(() => window.__drawn()) }) }
/** 지도 그림이 덮은 화면의 폭. */
const extent = () => page.evaluate(() => { const [c] = window.__layers(), box = document.querySelector('.map-canvas').getBoundingClientRect(), { data, width, height } = c.getContext('2d').getImageData(0, 0, c.width, c.height); let left = width, right = 0; for (let y = 0; y < height; y += 3) for (let x = 0; x < width; x += 3) if (data[(y * width + x) * 4 + 3] > 200) { if (x < left) left = x; if (x > right) right = x } return right > left ? (right - left) * box.width / width : 0 })
const picture = () => page.evaluate(() => { const [canvas] = window.__layers(), pixels = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data; let sum = 0; for (let i = 0; i < pixels.length; i += 397) sum = (sum * 31 + pixels[i]) % 1000000007; return sum })
const open = async (name) => { await nav('모든 지도'); await page.locator('.tile:not(.add)', { has: page.locator('strong', { hasText: new RegExp(`^${name}$`) }) }).click(); await h.settled(); if (await page.getByRole('navigation', { name: '메뉴' }).getByRole('button', { name: '지도', exact: true }).count()) await nav('지도') }
const pairs = async (extra) => { await button('자료 추가').waitFor(); await h.dialog(() => button('자료 추가').click(), extra); await page.getByText('추가할 지도').waitFor({ timeout: 20_000 }); await button('자료 추가').click(); await page.getByText('추가할 지도').waitFor({ state: 'hidden', timeout: 20_000 }); await h.settled() }
const tif = join(app.out, '연평균 속도.tif'), zip = join(app.out, '조건과 근거.zip')

try {
  await h.ready(); await page.waitForFunction(() => !document.querySelector('.item[aria-disabled]'), null, { timeout: 30_000 }); await sleep(900); const first = await audit(); await app.shot('look-첫-화면'); check('첫 화면: 잘리거나 겹치거나 창 밖으로 나간 것 없음', first.length === 0, first.join(' / '))
  await step('준비', async () => {
    // 파일 이름은 사용자가 지은 것이라 앱의 낱말과 가려지도록 다른 이름으로 옮겨 연다.
    const [up, down] = [['상행.h5', '상향 자료.h5'], ['하행.h5', '하향 자료.h5']].map(([from, to]) => { copyFileSync(survey(from), join(data, to)); return join(data, to) })
    await h.openSeries(up); await page.locator('.opener.title').click(); await pairs(down); await button('예제 열기').or(page.getByRole('navigation').getByRole('button', { name: '모든 지도' })).first().click(); await button('예제 열기').click(); await h.settled()
    await h.save(); await h.exported('GeoTIFF', '연평균 속도.tif'); await h.exported('ZIP', '조건과 근거.zip'); await page.keyboard.press('Escape'); await nav('현장 대조'); await button('예제 현장 기록 사용하기').click(); await page.getByLabel('위성 입사각').waitFor(); await button('대조하기').click(); await button('CSV로 내보내기').waitFor({ timeout: 30_000 }); await nav('지도')
    await page.evaluate(() => { const bar = document.querySelector('.controls > div'); bar.insertAdjacentHTML('beforeend', '<div id="off" style="display:flex"><div style="width:20px;flex:none;white-space:nowrap"><span>일부러 넘치게 둔 긴 글자</span></div><button id="on" style="flex:none">뒤 단추</button></div><button id="out" style="position:fixed;left:99vw">창 밖 단추</button><div id="wrap" style="text-wrap:wrap;width:170px"><p>기준일부터 잰 값이 모두 여기 있습니다.</p><p style="width:60px">2024-01-01 – 2024-02-06</p><p style="width:300px">칸을 누르면 값을 읽습니다.</p><p>멀어짐 최대</p></div>') })
    const planted = await audit(); check('일부러 어긋낸 배치를 찾아냄', planted.some((text) => text.startsWith('겹침') && text.includes('일부러')) && planted.some((text) => text.includes('창 밖 단추')), planted.join(' / ')); check('일부러 어색하게 나눈 줄과 쓰지 않는 말을 찾아냄', ['한 낱말만 남은 줄: p 기준일부터', '갈라진 낱말: p 2024', '쓰지 않는 말: p 칸을', '쓰지 않는 말: p 멀어짐'].every((sign) => planted.some((text) => text.startsWith(sign))), planted.join(' / '));
    const told = [...badCopy(), ...longCopy()], planned = ['같은 날의 두 값을 견줍니다. 차이가 클수록 큽니다.', '날짜마다 잰 값과 곧은 선 사이가 어느 만큼 떨어졌는지 나타내는 값'].map((text) => lengthy(text).length); check('소스의 모든 글에 쓰지 않는 말과 긴 설명이 없음', !told.length, told.join(' / ')); check('일부러 적은 두 문장과 긴 설명을 찾아냄 (대조군)', planned.every(Boolean) && !lengthy('추세선 오차').length, planned.join()); await page.evaluate(() => document.querySelectorAll('#off, #out, #wrap').forEach((e) => e.remove())); await page.waitForTimeout(4500)
  })
  for (const [index, [view, width, height, scale, theme]] of VIEWS.entries()) await step(`${view} 화면`, async () => {
    await app.view(width, height, scale); await page.emulateMedia({ colorScheme: theme }); await sleep(400); let n = 0
    const next = async (screen, found) => { await sleep(650); found ??= await audit(); await app.shot(`look-${index + 1}-${String(++n).padStart(2, '0')}-${screen}`); check(`${view}, ${screen}: 잘리거나 겹치거나 창 밖으로 나간 것 없음`, found.length === 0, found.slice(0, 6).join(' / ')) }
    await nav('모든 지도'); await next('모든 지도'); await open('가상 예제'); if (await button('고른 칸 닫기').count()) await button('고른 칸 닫기').click(); await next('지도')
    check(`${view}: 조절 카드가 스크롤 없이 보임`, await controls.evaluate((e) => { const r = e.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight + 0.5 }), JSON.stringify(await controls.boundingBox()))
    await cell(0, 3); await next('고른 칸')
    const wrong = [], tried = [['지도 이름', page.locator('.opener.title')], ['표시할 내용', controls.locator('.scale-head .opener').first()], ['색 범위', page.getByRole('button', { name: '색 범위', exact: true })], ['값이 없는 이유', controls.locator('.line', { hasText: '값 없는 칸' })], ['기준점', controls.locator('.line', { hasText: '기준점' })], ['측정 방향', controls.locator('.line', { hasText: '측정 방향' })], ['내보내기', page.locator('.save button[aria-label=내보내기]')], ['기간과 날짜', page.getByRole('button', { name: '기간과 날짜' })]]
    for (const [name, trigger] of tried) { await trigger.click(); await sleep(260); if (!await page.locator('.popover:popover-open').count()) wrong.push(`${name}: 열리지 않음`); wrong.push(...(await audit()).map((text) => `${name}: ${text}`)); if (name === '기준점') await app.shot(`look-${index + 1}-작은-창`); await page.keyboard.press('Escape'); await sleep(200) }
    await next('작은 창들', wrong)
    await button('다른 칸과 비교').click(); await page.locator('.picking-bar').waitFor(); await page.mouse.click(...await h.spot(1, 2, 2, 4)); await sleep(700); await next('칸 비교'); await button('비교 마치기').or(button('칸 비교 닫기')).first().click(); await button('표로 보기').click(); await next('표'); await button('지도로 보기').click()
    await nav('현장 대조'); await next('현장 대조'); await nav('기록'); await page.locator('.records button', { hasText: '현장 대조' }).first().click(); await button('CSV로 내보내기').waitFor(); await next('대조 결과')
    await nav('비탈면'); await next('비탈면'); await nav('구역'); await next('구역'); await open('상향 자료'); await nav('방향별 이동거리'); await next('방향별 이동거리'); await open('가상 예제'); await nav('기록'); await next('기록')
    await page.keyboard.press('Control+k'); await next('검색'); await page.keyboard.press('Escape'); await h.drop(survey('등간격.h5')); await button('지도 열기').waitFor({ timeout: 15_000 }); await next('자료 열기'); await button('닫기').click()
    await nav('위성자료'); await next('위성자료'); await radio('시계열 만들기').click(); await next('시계열 만들기'); await nav('설정'); await next('설정')
    await h.drop(join(files, '넓은 속도.h5')); await page.locator('.name', { hasText: '넓은 속도' }).waitFor(); await h.settled(); await cell(240, 330); await next('속도 지도'); await h.drop(tif); await page.locator('.name', { hasText: '연평균 속도.tif' }).waitFor(); await h.settled(); await next('GeoTIFF'); await h.drop(zip); await page.getByRole('table', { name: 'ZIP에 든 파일' }).waitFor(); await next('ZIP')
  })
  await app.view(1440, 900, 1); await page.emulateMedia({ colorScheme: 'light' }); await sleep(400)
  await step('전환의 중간 장면', async () => {
    await open('넓은 속도.h5'); const wide = await extent(); check('1440×900에서 넓은 지도가 창 너비의 절반을 넘음', wide > 720, `${wide.toFixed(0)}화소`)
    for (let i = 0; i < 6; i++) await button('확대').click(); await sleep(1500); const bare = await page.evaluate(() => {
      // 지도와 번호는 두 장의 캔버스다. 사람이 보는 대로 겹친 다음 읽는다.
      const all = window.__layers(), box = document.querySelector('.map-canvas').getBoundingClientRect(), c = Object.assign(document.createElement('canvas'), { width: all[0].width, height: all[0].height }), g = c.getContext('2d'), k = c.width / box.width; all.forEach((layer) => g.drawImage(layer, 0, 0)); const pane = getComputedStyle(document.querySelector('.pane')).backgroundColor.match(/\d+/g).map(Number), at = (x, y) => { const [r, green, b, a] = g.getImageData(Math.round((x - box.left) * k), Math.round((y - box.top) * k), 1, 1).data; return a === 0 || [r, green, b].every((part, i) => Math.abs(part - pane[i]) < 2) }
      const name = document.querySelector('.name').getBoundingClientRect(), ruler = document.querySelector('.ruler'); return { name: at(name.left + 2, name.top + 2) && at(name.left + 300, name.bottom - 2), side: at(box.left + 10, box.top + 300) && at(box.left + 10, box.bottom - 6), map: !at(box.left + 400, box.top + 300), ruler: getComputedStyle(ruler).backgroundColor === getComputedStyle(document.querySelector('.pane')).backgroundColor }
    }); check('확대해도 이름, 번호, 축척이 지도 색 위에 얹히지 않음', bare.name && bare.side && bare.map && bare.ruler, JSON.stringify(bare)); await button('화면에 맞추기').click(); await sleep(800)
    await nav('모든 지도'); await sleep(700); const tile = page.locator('.tile:not(.add)').first()
    // 그림은 마우스를 올리면 조금 커진다. 떠나는 자리는 누른 순간의 크기다.
    await page.evaluate(() => document.addEventListener('click', ({ target }) => { window.__picture = target.closest('.tile').querySelector('img').getBoundingClientRect().width }, { once: true, capture: true }))
    let frames = await drawn(() => tile.click()); const image = { width: await page.evaluate(() => window.__picture) }, last = frames.at(-1)?.w ?? 0, middle = between(frames, 'w', image.width, last); check('처음 화면의 그림에서 지도가 펼쳐짐', middle >= 4 && last > image.width + 50 && Math.abs(frames[0].w - image.width) < 2 && frames.every(({ w }, i) => w > image.width - 1.5 && (i === 0 || w >= frames[i - 1].w - 1.5)), `그림 ${image.width.toFixed(0)}, 첫 장면 ${frames[0]?.w.toFixed(0)}, 끝 ${last.toFixed(0)}화소, 중간 장면 ${middle}개`)
    // 화면을 찍는 동안에는 장면이 멈춘다. 잰 다음에 한 번 더 움직여 찍는다.
    await h.settled(); await nav('모든 지도'); await sleep(700); await tile.click(); await sleep(110); await app.shot('look-펼치는-중')
    await h.settled(); frames = (await slowly(async () => { await watch('.fold', 700); await nav('모든 지도'); return seen() })).filter(({ x }) => x !== null); check('지도가 처음 화면의 그림 자리로 접힘', frames.length >= 5 && frames[0].w > frames.at(-1).w + 50, `장면 ${frames.length}개, 너비 ${frames[0]?.w.toFixed(0)} → ${frames.at(-1)?.w.toFixed(0)}`)
    await tile.click(); await h.settled(); await nav('모든 지도'); await sleep(40); await app.shot('look-접는-중'); await sleep(700)
    await sleep(1500); await open('가상 예제'); frames = await slowly(async () => { await watch('.nav', 500); await button('메뉴 접기').click(); return seen() }); check('메뉴가 중간 너비를 거쳐 접힘', frames.at(-1).w === 56 && between(frames, 'w', 216, 56) >= 4, `중간 장면 ${between(frames, 'w', 216, 56)}개`); await button('메뉴 펼치기').click(); await sleep(500)
    const spoil = await page.addStyleTag({ content: '.nav { transition-timing-function: steps(1) !important }' }); frames = await slowly(async () => { await watch('.nav', 500); await button('메뉴 접기').click(); return seen() }); check('한 번에 튀는 메뉴를 찾아냄 (대조군)', frames.at(-1).w === 56 && between(frames, 'w', 216, 56) === 0, `중간 장면 ${between(frames, 'w', 216, 56)}개`); await spoil.evaluate((style) => style.remove()); await button('메뉴 펼치기').click(); await sleep(500)
    frames = await slowly(async () => { await watch('.nav', 700); await page.evaluate((wait) => { document.querySelector('.fold-nav').click(); setTimeout(() => document.querySelector('.fold-nav').click(), wait) }, 80 * SLOW); return seen() }); const widths = frames.map(({ w }) => w), least = Math.min(...widths), turn = widths.indexOf(least); check('접히는 도중 다시 누르면 그 자리에서 되돌아감', least > 58 && least < 210 && widths.at(-1) === 216 && widths.slice(turn).every((w, i, all) => i === 0 || w >= all[i - 1] - 0.5), `가장 좁을 때 ${least.toFixed(0)}화소`)
    let all = await slowly(async () => { await slide(450); await radio('기간 이동거리').click(); return seen() }); check('고른 항목 표시가 이동하며 바뀜', all.at(-1) - all[0] > 40 && all.filter((x) => x > all[0] + 1.5 && x < all.at(-1) - 1.5).length >= 3, `${all[0].toFixed(0)} → ${all.at(-1).toFixed(0)}, 중간 장면 ${all.filter((x) => x > all[0] + 1.5 && x < all.at(-1) - 1.5).length}개`)
    frames = await slowly(async () => { await watch('dialog.command', 400); await page.keyboard.press('Control+k'); return seen() }); const partial = frames.filter(({ w, o }) => w && o > 0.02 && o < 0.98).length; check('작은 창이 이전 화면 위에서 나타남', partial >= 2, `반투명 장면 ${partial}개`); await page.keyboard.press('Escape'); await sleep(300); await page.keyboard.press('Control+k'); await sleep(50); await app.shot('look-검색-나타나는-중'); await sleep(300); await page.keyboard.press('Escape'); await sleep(300)
    await h.settled(); await page.evaluate(() => { const view = window.chrome.webview, send = view.postMessage.bind(view); let on = true; window.__held = []; view.postMessage = (message) => { if (on && JSON.stringify(message).includes('analysis.previewBatch')) window.__held.push(message); else send(message) }; window.__release = () => { on = false; window.__held.splice(0).forEach((message) => send(message)); view.postMessage = send } })
    await radio('누적 이동거리').click(); await page.locator('.name .busy').waitFor({ timeout: 5000 }); await sleep(300); await app.shot('look-앞-조건'); const says = await flat(page.locator('.name .busy')); check('새 값을 읽는 동안 앞 지도를 앞 조건의 것이라고 표시', says.startsWith('새 조건을 적용하고 있습니다') && await button('지도 저장').getAttribute('aria-disabled') === 'true', says); await page.evaluate(() => window.__release()); await h.settled(); await radio('연평균 속도').click(); await h.settled()
  })
  await step('움직임 줄이기', async () => {
    await page.emulateMedia({ reducedMotion: 'reduce', colorScheme: 'light' }); await sleep(300); let frames = await slowly(async () => { await watch('.nav', 400); await button('메뉴 접기').click(); return seen() }); check('움직임 줄이기: 메뉴가 바로 접힘', frames.at(-1).w === 56 && between(frames, 'w', 216, 56) === 0, `중간 ${between(frames, 'w', 216, 56)}개`); await button('메뉴 펼치기').click()
    const all = await slowly(async () => { await slide(350); await radio('기간 이동거리').click(); return seen() }); check('움직임 줄이기: 고른 항목 표시가 바로 바뀜', all.at(-1) !== all[0] && all.filter((x) => x > all[0] + 1.5 && x < all.at(-1) - 1.5).length === 0, `${all[0].toFixed(0)} → ${all.at(-1).toFixed(0)}`); await radio('연평균 속도').click(); await h.settled()
    await nav('모든 지도'); await sleep(300); await watch('.fold', 1500); const tile = page.locator('.tile:not(.add)', { has: page.locator('strong', { hasText: /^넓은 속도\.h5$/ }) }), image = await tile.locator('img').boundingBox(); const steps = await drawn(() => tile.click()), folds = await seen(), last = steps.at(-1)?.w ?? 0, middle = between(steps, 'w', image.width, last); check('움직임 줄이기: 지도가 바로 열림', last > image.width + 50 && middle === 0 && folds.every(({ x }) => x === null), `${last.toFixed(0)}화소, 중간 장면 ${middle}개`); await h.settled()
    await open('넓은 속도.h5'); await sleep(600); const before = await picture(); await page.locator('.map-canvas').focus(); await page.keyboard.press('+'); await sleep(60); const early = await picture(); await sleep(900); const late = await picture(); check('움직임 줄이기: 확대가 바로 끝남', before !== early && early === late); await page.emulateMedia({ reducedMotion: 'no-preference', colorScheme: 'light' })
  })
  await step('넓은 지도', async () => {
    await h.openSeries(join(files, '넓은 시계열.h5')); await cell(500, 500); await controls.locator('.line', { hasText: '기준점' }).click(); await button('고른 칸 500행 500열을 기준점으로').click(); await h.settled(); await sleep(1200)
    await page.keyboard.press('Control+k'); await page.keyboard.type('500 700'); await page.getByRole('option', { name: /500행 700열로 가기/ }).waitFor()
    await page.evaluate(() => { const times = {}; window.__times = new Promise((done) => { const next = (from) => { const card = document.querySelector('.summary'), here = card?.querySelector('h2')?.textContent.startsWith('500행 700열'), big = card?.querySelector('.waits:not([data-wait]) .big strong'); if (here && big?.textContent.trim()) times.value ??= performance.now() - from; if (document.querySelector('.series[aria-label^="500행 700열의 날짜별 이동거리"] .sample')) times.series ??= performance.now() - from; if (times.series || performance.now() - from > 30000) done(times); else requestAnimationFrame(() => next(from)) }; document.addEventListener('keydown', () => next(performance.now()), { once: true, capture: true }) }) })
    await page.keyboard.press('Enter'); const { value: first, series } = await page.evaluate(() => window.__times); check('넓은 지도에서 기준을 바꿔도 값과 날짜별 그래프가 함께 나옴', first > 0 && Math.abs(first - series) < 1, `값 ${first?.toFixed(0)}ms, 날짜별 그래프 ${series?.toFixed(0)}ms`)
  })
  await step('바뀐 원본', async () => {
    const copy = join(data, '바뀔 자료.h5'); copyFileSync(survey('등간격.h5'), copy); await h.openSeries(copy); await page.locator('.name', { hasText: '바뀔 자료' }).waitFor(); copyFileSync(join(files, 'velocity.h5'), copy); await page.keyboard.press('Control+k'); await page.keyboard.type('2 3'); await page.keyboard.press('Enter'); const box = summary.locator('.trouble'); await box.waitFor({ timeout: 15_000 }); await sleep(400); await app.shot('look-바뀐-원본'); const text = await flat(box); check('바뀐 원본을 고른 칸에서 알림', text.includes('원본 파일이 바뀌었습니다') && h.plain(text), text)
  })
  check('화면 오류 없음', app.errors.length === 0, app.errors.join(' | ').slice(0, 300))
} finally { await app.close() }
await clean(data); await sleep(300); discard(work); finish()
