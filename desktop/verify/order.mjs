// 화면이 바빠 시각과 알림의 차례가 뒤바뀌어도 지도와 카드가 어긋나지 않는지 본다. 드물게 겹치는 차례를 기다리지 않고, 그 차례를 일부러 만든다.
import { writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { check, clean, dist, finish, folder, launch, plan, sleep } from './app.mjs'
import { discard } from './assemble.mjs'
import { hands } from './hands.mjs'
import { inputs } from './inputs.mjs'

const LATE = [20, 40, 80], THEMES = [['밝은 화면에서 어두운 화면으로', 'light', 'dark'], ['어두운 화면에서 밝은 화면으로', 'dark', 'light']]
const WAYS = ['바뀌었다는 알림보다 지도가 먼저 다시 그려짐', '배치와 밝기를 한 번에 바꿈', '밝기를 먼저 바꿈', '밝기만 바꿈'], SIZES = [['넓어질 때', [760, 560], [1440, 900]], ['좁아질 때', [1440, 900], [760, 560]]]
const TOOLS = ['구역', '사면'], OPENS = ['닫기를 누른 다음', '파일을 거절한 다음', '시계열을 읽은 다음']
plan([
  '늦추지 않은 장면에서 칸마다 지도 그림이 다름 (대조군)', ...LATE.map((late) => `장면의 시각이 ${late}ms 늦어도 고른 칸의 표시가 제자리에 놓임`), '장면의 시각이 늦고 크기까지 바뀌어도 표시가 뒤로 튀지 않음',
  '바뀐 화면의 첫 장면이 나오기 전에 지도에서 누른 칸도 골라짐',
  '밝은 지도와 어두운 지도의 그림이 다름 (대조군)', ...THEMES.flatMap(([name]) => WAYS.map((way) => `${name}, ${way}: 지도의 모든 색이 지금 주제와 같음`)),
  ...TOOLS.flatMap((tool) => [`${tool}: 계산하는 동안에는 취소할 수 있음`, `${tool}: 계산이 끝나고 결과를 읽는 동안 그렇게 말하고 취소를 권하지 않음`]), ...OPENS.map((when) => `${when} 화면이 늦게 바뀌어도, 그 사이에 놓은 파일이 열림`), '화면 오류 없음'
])
const { work, folder: files } = inputs()
const data = folder(), app = await launch({ data }), h = hands(app), { page, button, nav, summary, step } = h
/** 사람이 보는 대로 바탕 위에 지도와 표시를 겹쳐, 8화소 네모마다 평균 색을 적어 둔다. 브라우저가 그리는 방식을 바꾸면 글자 가장자리의 화소가 조금 달라지므로 화소를 하나씩 견주지 않는다. */
const keep = (name) => page.evaluate((name) => {
  const all = [...document.querySelectorAll('.map-canvas canvas')], { width, height } = all[0], g = Object.assign(document.createElement('canvas'), { width, height }).getContext('2d', { willReadFrequently: true })
  g.fillStyle = getComputedStyle(document.documentElement).getPropertyValue('--pane'); g.fillRect(0, 0, width, height); all.forEach((layer) => g.drawImage(layer, 0, 0))
  const { data } = g.getImageData(0, 0, width, height), across = Math.ceil(width / 8), sum = new Float32Array(across * Math.ceil(height / 8) * 4)
  for (let y = 0, p = 0; y < height; y++) for (let x = 0; x < width; x++, p += 4) { const at = ((y >> 3) * across + (x >> 3)) * 4; for (let c = 0; c < 3; c++) sum[at + c] += data[p + c]; sum[at + 3]++ }
  ;(window.__kept ??= {})[name] = { width, height, blocks: sum.map((value, i) => i % 4 === 3 ? 0 : value / sum[i - i % 4 + 3]) }
}, name)
/** 두 그림에서 가장 많이 다른 네모의 차이. 0에서 255. */
const apart = (a, b) => page.evaluate(([a, b]) => { const [x, y] = [window.__kept[a], window.__kept[b]]; return x.width !== y.width || x.height !== y.height ? 255 : Math.round(x.blocks.reduce((most, value, i) => Math.max(most, Math.abs(value - y.blocks[i])), 0)) }, [a, b])
/** 이보다 덜 다르면 같은 그림이다. 잘못된 색이나 자리는 이보다 훨씬 크게 다르고, 그 크기는 대조군이 보인다. */
const SAME = 24
/** 지도를 다 읽고 움직임이 끝난 그림을 적어 둔다. */
const rest = async (name) => { await h.settled(); await keep('앞'); for (let same = 0; same < 4;) { await sleep(120); await keep(name); same = await apart('앞', name) < 2 ? same + 1 : 0; await keep('앞') } }
const press = async (row, column) => page.mouse.click(...await h.spot(row, column, 2, 4))

try {
  await h.ready(); await page.waitForFunction(() => !document.querySelector('.item[aria-disabled]'), null, { timeout: 30_000 }); await app.view(1440, 900, 1); await page.emulateMedia({ colorScheme: 'light' })
  await button('합성 자료로 해 보기').click(); await h.settled(); await h.cell(0, 3); await rest('처음')
  await step('늦은 장면', async () => {
    // 장면이 들고 오는 시각만 늦춘다. 바쁜 화면에서 실제로 벌어지는 일이고 앱의 코드는 그대로다.
    await page.evaluate(() => { const real = window.requestAnimationFrame.bind(window); window.__late = 0; window.requestAnimationFrame = (draw) => real((at) => draw(at - window.__late)) })
    const cells = [[1, 1], [0, 2], [1, 3]]
    for (const [i, at] of cells.entries()) { await press(...at); await rest(`칸 ${i}`) }
    const gaps = [await apart('칸 0', '칸 1'), await apart('칸 1', '칸 2'), await apart('칸 0', '칸 2')]; check('늦추지 않은 장면에서 칸마다 지도 그림이 다름 (대조군)', gaps.every((gap) => gap > SAME * 2), `차이 ${gaps.join(', ')}`)
    for (const [index, late] of LATE.entries()) {
      await press(0, 0); await rest('앞 칸'); const before = app.errors.length
      await page.evaluate((late) => { window.__late = late }, late); await press(...cells[index]); await sleep(900); await keep('지금'); const gap = await apart('지금', `칸 ${index}`), wrong = app.errors.slice(before)
      await app.shot(`order-늦은-장면-${late}`); check(`장면의 시각이 ${late}ms 늦어도 고른 칸의 표시가 제자리에 놓임`, gap < SAME && !wrong.length, `차이 ${gap}${wrong.length ? `, ${wrong[0]}` : ''}`)
      await page.evaluate(() => { window.__late = 0 })
    }
  })
  await step('늦은 장면과 크기', async () => {
    await press(1, 0); await rest('앞 칸')
    // 고른 칸의 테두리만 모서리 네 개를 따로 적는다. 그 테두리를 그린 자리를 장면마다 모은다.
    await page.evaluate(() => {
      const pen = CanvasRenderingContext2D.prototype, real = pen.roundRect, map = document.querySelector('.map-canvas'), all = []; let turn = 0, on = true
      pen.roundRect = function (x, y, w, h, r) { if (Array.isArray(r) && r.length === 4) all.push(Math.round(x * 10) / 10); return real.call(this, x, y, w, h, r) }
      const shake = () => { if (!on) return; map.style.right = ++turn % 2 ? '1px' : ''; requestAnimationFrame(shake) }
      window.__late = 80; shake(); window.__stop = () => { on = false; pen.roundRect = real; map.style.right = ''; window.__late = 0; return all }
    })
    await page.locator('.map-canvas').focus(); await sleep(200); for (let i = 0; i < 3; i++) await page.keyboard.press('ArrowRight'); await sleep(900)
    const drawn = await page.evaluate(() => window.__stop()), back = drawn.filter((x, i) => i && x < drawn[i - 1] - 1.5)
    check('장면의 시각이 늦고 크기까지 바뀌어도 표시가 뒤로 튀지 않음', drawn.length > 20 && drawn.at(-1) > drawn[0] + 200 && !back.length, `장면 ${drawn.length}개, ${drawn[0]} → ${drawn.at(-1)}, 되돌아간 장면 ${back.length}개, 가장 멀리 ${Math.max(...drawn)}`)
  })
  await step('첫 장면 앞', async () => {
    await press(0, 0); await page.keyboard.press('F9'); await page.locator('.merged').waitFor(); await rest('앞 칸'); await page.evaluate(() => { const real = Document.prototype.startViewTransition; document.startViewTransition = (change) => real.call(document, async () => { change(); await new Promise((done) => setTimeout(done, 400)) }) })
    await page.keyboard.press('F9'); await page.locator('.study:not(.merged)').waitFor(); await sleep(60); await press(1, 1); await page.evaluate(() => { delete document.startViewTransition }); await sleep(900); const title = await h.flat(summary.locator('h2').first())
    check('바뀐 화면의 첫 장면이 나오기 전에 지도에서 누른 칸도 골라짐', title.startsWith('1행 1열'), title); await press(1, 3); await rest('앞')
  })
  await step('주제', async () => {
    // 전환이 바뀐 화면을 준비하는 동안에는 장면이 멈춰 있어, 화면은 새 밝기를 알지만 바뀌었다는 알림은 오지 않는다. 그 사이에 확대해 지도만 다시 그려지게 한다.
    await page.evaluate(() => {
      const real = Document.prototype.startViewTransition, dark = matchMedia('(prefers-color-scheme: dark)'), wait = (ms) => new Promise((done) => setTimeout(done, ms)); window.__until = null
      document.startViewTransition = (change) => real.call(document, async () => { if (window.__until) { while (dark.matches !== (window.__until === 'dark')) await wait(2); document.querySelector('.map-canvas').dispatchEvent(new KeyboardEvent('keydown', { key: '+', bubbles: true })); await wait(40) } return change() })
    })
    // 마우스가 지도에 있으면 그 아래 칸에도 테두리가 생긴다.
    await page.mouse.move(2, 2)
    // 지도를 닫았다가 같은 크기와 밝기에서 다시 열면 그 주제의 색만 읽는다. 그 그림이 기준이다.
    for (const [, before, size] of SIZES) for (const theme of ['light', 'dark']) { await app.view(...before, 1.5); await app.view(...size, 1.5); await page.emulateMedia({ colorScheme: theme }); await rest('앞'); await nav('모든 지도'); await h.still(); await page.locator('.tile:not(.add)').first().click(); await h.settled(); await h.cell(1, 3); await page.mouse.move(2, 2); await rest(size[0] + theme) }
    const gaps = [await apart('1440light', '1440dark'), await apart('760light', '760dark')]; check('밝은 지도와 어두운 지도의 그림이 다름 (대조군)', gaps.every((gap) => gap > SAME * 2), `차이 ${gaps.join(', ')}`)
    for (const [name, from, to] of THEMES) for (const way of WAYS) {
      const gone = []; let bad = false
      for (const [turn, before, after] of SIZES) {
        await app.view(...(way === WAYS[3] ? after : before), 1.5); await page.emulateMedia({ colorScheme: from }); await rest('앞 주제')
        if (way === WAYS[0]) { await page.evaluate((to) => { window.__until = to }, to); await app.view(...after, 1.5); await sleep(120); await page.emulateMedia({ colorScheme: to }); await sleep(600); await page.locator('.map-canvas').focus(); await page.keyboard.press('0') }
        else if (way === WAYS[1]) await Promise.all([app.view(...after, 1.5), page.emulateMedia({ colorScheme: to })])
        else { await page.emulateMedia({ colorScheme: to }); if (way === WAYS[2]) await app.view(...after, 1.5) }
        await rest('지금'); await page.evaluate(() => { window.__until = null }); const gap = await apart('지금', after[0] + to); gone.push(`${turn} 차이 ${gap}`)
        if (gap >= SAME) { bad = true; await app.shot(`order-색이-섞임-${to}-${WAYS.indexOf(way) + 1}-${after[0]}`) }
      }
      check(`${name}, ${way}: 지도의 모든 색이 지금 주제와 같음`, !bad, gone.join(', '))
    }
    await app.view(1440, 900, 1); await page.emulateMedia({ colorScheme: 'light' }); await rest('앞')
  })
  for (const tool of TOOLS) await step(tool, async () => {
    await nav(tool); await h.still(); const method = tool === '구역' ? 'result.regions' : 'result.slope'
    if (tool === '사면') { for (const [name, at] of [['A', [0, 3]], ['B', [0, 0]]]) { await page.getByRole('button', { name: new RegExp(`^${name} `) }).click(); await page.locator('.picking-bar').waitFor(); await press(...at); await page.locator('.picking-bar').waitFor({ state: 'hidden' }) } await page.getByLabel('위성 입사각').fill('60'); await page.getByRole('checkbox', { name: /옆으로는/ }).check() }
    // 결과를 달라는 부탁만 붙잡아 두고, 그 사이 카드에 보인 말과 단추를 모두 적는다.
    await page.evaluate((method) => {
      const view = window.chrome.webview, send = view.postMessage.bind(view), held = [], all = window.__said = []
      view.postMessage = (message) => { if (JSON.stringify(message).includes(method)) held.push(message); else send(message) }
      window.__free = () => { view.postMessage = send; held.splice(0).forEach((message) => send(message)); watch.disconnect() }; window.__held = held
      const look = () => { const busy = document.querySelector('.summary .busy, .summary .form .busy'); if (!busy) return; const cancel = [...busy.querySelectorAll('button')].some((one) => one.textContent === '취소'), says = busy.querySelector('span')?.textContent ?? ''; if (all.at(-1)?.says !== says || all.at(-1)?.cancel !== cancel) all.push({ says, cancel, held: held.length > 0 }) }
      const watch = new MutationObserver(look); watch.observe(document.body, { childList: true, subtree: true, characterData: true })
    }, method)
    await button(tool === '구역' ? '구역 수 비교하기' : '사면 계산하기').click(); await page.waitForFunction(() => window.__held.length > 0, null, { timeout: 30_000 }); await sleep(500); await app.shot(`order-결과를-읽는-동안-${tool}`)
    const said = await page.evaluate(() => window.__said), last = said.at(-1), text = await h.flat(summary); await page.evaluate(() => window.__free())
    check(`${tool}: 계산하는 동안에는 취소할 수 있음`, said.some(({ says, cancel }) => cancel && says !== '종료'), JSON.stringify(said))
    check(`${tool}: 계산이 끝나고 결과를 읽는 동안 그렇게 말하고 취소를 권하지 않음`, last?.says === '결과를 읽는 중' && !last.cancel && !text.includes('종료') && !text.includes('취소'), text)
    await page.locator('.summary .series, .summary .big').first().waitFor({ timeout: 30_000 }); await h.still()
  })
  await step('늦은 전환', async () => {
    // 앞 화면을 찍는 일이 밀리면 전환은 시작했지만 화면은 아직 바뀌지 않는다. 그 사이에 다음 파일을 놓는다.
    const json = join(work, 'project.json'), velocity = join(files, 'velocity.h5'), series = join(dist, 'examples', 'network', 'timeseries.h5'), map = page.locator('.map-canvas'); writeFileSync(json, '{}')
    await page.evaluate(() => {
      const real = Document.prototype.startViewTransition; window.__late = false; window.__begun = 0
      document.startViewTransition = (change) => real.call(document, async () => { if (window.__late) { window.__begun++; await new Promise((go) => { window.__go = go }) } return change() })
      // 놓은 파일을 앱이 받아 읽기 시작한 바로 다음에 화면을 바꾼다.
      window.chrome.webview.addEventListener('message', ({ data }) => { if (window.__late && JSON.stringify(data).includes('velocity.h5')) setTimeout(() => { window.__late = false; window.__go() }) })
    })
    const late = async (act) => { await page.evaluate(() => { window.__late = true; window.__begun = 0 }); await act(); await page.waitForFunction(() => window.__begun > 0, null, { polling: 30, timeout: 15_000 }); await h.drop(velocity) }
    for (const when of OPENS) {
      await nav('모든 지도'); await h.still(); if (when === OPENS[0]) { await h.drop(json); await button('닫기').waitFor(); await h.still() }
      await late(() => when === OPENS[0] ? button('닫기').click() : h.drop(when === OPENS[1] ? json : series)); await map.waitFor({ timeout: 10_000 }).catch(() => {}); await sleep(900); const text = await h.flat(page.locator('main'))
      check(`${when} 화면이 늦게 바뀌어도, 그 사이에 놓은 파일이 열림`, await map.count() === 1 && text.includes('velocity.h5') && await page.locator('.ask').count() === 0, text.slice(0, 80)); if (await button('닫기').count()) await button('닫기').click()
    }
  })
  check('화면 오류 없음', app.errors.length === 0, app.errors.join(' / '))
} finally { await app.close(); await clean(data); discard(work) }
finish()
