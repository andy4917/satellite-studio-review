// 지도, 오른쪽 숫자, 그래프가 다 읽힌 다음 한 장면에 함께 나오는지, 그때까지 기다리는 화면이 보이는지 본다. 답은 꾸미지 않고 늦추기만 한다.
import { copyFileSync } from 'node:fs'
import { join } from 'node:path'
import { check, children, clean, finish, folder, launch, plan, sleep } from './app.mjs'
import { discard } from './assemble.mjs'
import { hands } from './hands.mjs'
import { inputs } from './inputs.mjs'

plan(['처음 읽는 동안 지도 자리에서 물결이 움직임', '처음 읽는 동안 지도, 숫자, 그래프, 지도 단추가 보이지 않음', '처음 읽는 동안 오른쪽과 기간을 조작할 수 없음', '절반을 읽어도 아직 아무것도 보이지 않음', '한 숫자라도 먼저 보이면 찾아냄 (대조군)',
  '지도, 숫자, 분포, 그래프가 한 장면에 함께 나타남', '나타난 다음 물결이 사라짐', '조건을 바꾸면 앞 지도를 흐리게 두고 물결을 띄움', '새 값을 읽는 동안 앞 조건의 숫자를 보이지 않음', '새 값을 읽는 동안에도 조건을 다시 바꿀 수 있음', '앞 조건으로 돌아가면 기다리지 않고, 늦게 온 답을 섞지 않음', '새 조건의 지도와 숫자가 한 장면에 함께 바뀜',
  '칸을 고르면 값과 그래프가 한 장면에 함께 나타남', '칸의 값을 기다리는 동안 막대가 보임', '칸을 비교하면 값과 그래프가 한 장면에 함께 나타남', '읽는 중에 나가도 오류 없이 다시 열림', '다시 열면 지난번 그림을 흐리게만 보임', '속도 지도도 다 읽은 뒤 한 장면에 나타남', '읽지 못하면 물결을 멈추고 이유와 다시 읽기를 보임', '읽지 못한 지도의 숫자를 보이지 않음', '엔진이 끊기면 물결을 멈추고 다시 연결하면 이어 읽음', '움직임 줄이기: 물결이 멈춘 고리로 보이고 바로 나타남', '화면 오류 없음'])
const { work, folder: files } = inputs(), file = (name) => join(files, name), data = folder(), app = await launch({ data }), h = hands(app), { page, button, radio, step, flat, controls } = h
/** 화면이 엔진에 보내는 요청을 처음 몇 개만 보내고 붙잡는다. */
const hold = (what, pass = 0) => page.evaluate(([what, pass]) => {
  const view = window.chrome.webview, send = view.postMessage.bind(view); let on = true, left = pass
  window.__held = []
  view.postMessage = (message) => { if (on && JSON.stringify(message).includes(what) && left-- <= 0) window.__held.push(message); else send(message) }
  window.__free = (some) => window.__held.splice(0, some).forEach((message) => send(message))
  window.__release = () => { on = false; window.__held.splice(0).forEach((message) => send(message)); view.postMessage = send }
}, [what, pass])
const release = () => page.evaluate(() => window.__release()), waits = (kind) => page.locator(`main[data-wait=${kind}]`).waitFor({ timeout: 30_000 }), held = (some) => page.waitForFunction((some) => window.__held.length >= some, some, { timeout: 30_000 })
/** 화면에서 실제로 읽을 수 있는 글과 그림. 투명한 글과 가려진 것은 빠진다. */
const readable = () => page.evaluate(() => {
  const solid = (paint) => { const [, alpha] = /rgba?\([^)]*?(?:[,/]\s*([\d.]+))?\)$/.exec(paint) ?? []; return !(paint.startsWith('rgba') && Number(alpha) < 0.05) && paint !== 'transparent' }
  const shown = (element) => { for (let up = element; up; up = up.parentElement) if (Number(getComputedStyle(up).opacity) < 0.05) return false; return element.checkVisibility({ visibilityProperty: true }) }
  const texts = []
  for (const area of document.querySelectorAll('.side, .period, .readout-slot, .deck')) {
    const walk = document.createTreeWalker(area, NodeFilter.SHOW_TEXT)
    for (let node = walk.nextNode(); node; node = walk.nextNode()) {
      const up = node.parentElement, style = getComputedStyle(up)
      if (!node.data.trim() || up.closest('.popover, [aria-live], option') || !shown(up)) continue
      if (solid(up instanceof SVGElement ? style.fill : style.color)) texts.push(node.data.trim())
    }
  }
  const map = document.querySelector('.map-canvas canvas')
  return { texts, map: Number(getComputedStyle(map).opacity), lines: [...document.querySelectorAll('.series svg path')].filter(shown).length, bins: document.querySelectorAll('.bins i').length, tools: [...document.querySelectorAll('.deck .button')].filter(shown).length }
})
const tide = () => page.evaluate(() => { const box = document.querySelector('.tides:not(.leaving) .tide'); if (!box) return null; const rings = [...box.children], map = document.querySelector('.map-canvas').getBoundingClientRect(), at = box.getBoundingClientRect(); return { moving: rings.flatMap((ring) => ring.getAnimations()).filter((one) => one.playState === 'running').length, seen: rings.filter((ring) => Number(getComputedStyle(ring).opacity) > 0.05).length, inside: at.left >= map.left - 1 && at.top >= map.top - 1 && at.right <= map.right + 1 && at.bottom <= map.bottom + 1 && at.width > 80 } })
/** 장면마다 지도, 숫자, 분포, 그래프가 무엇을 보이는지 적는다. 값이 바뀐 장면의 번호가 서로 같아야 한다. */
const film = () => page.evaluate(() => {
  const text = (selector) => document.querySelector(selector)?.textContent.replace(/\s+/g, ' ').trim() ?? '', log = window.__film = []
  let last = ''
  const look = () => {
    const wait = document.querySelector('main')?.dataset.wait ?? '', part = document.querySelectorAll('.waits[data-wait]').length
    const now = { ends: text('.ends'), missing: text('.controls .lines .line b'), top: text('.overview'), value: text('.reading'), used: text('.summary .lines b'), rows: text('.summary table'), chart: [...document.querySelectorAll('.series svg')].map((one) => one.closest('[aria-label]').getAttribute('aria-label')).join('/'), bins: String(document.querySelector('.bins')?.innerHTML.length ?? 0), wait, part: String(part) }, key = JSON.stringify(now)
    if (key !== last) { log.push({ at: performance.now(), ...now }); last = key }
    window.__filming = requestAnimationFrame(look)
  }
  look()
})
const cut = async () => page.evaluate(() => { cancelAnimationFrame(window.__filming); return window.__film })
/** 기다림이 끝난 장면에서 적은 것이 모두 새 값이고, 그 앞에는 하나도 새 값이 아니다. */
function together(log, names) {
  const end = log.at(-1), when = names.map((name) => log.findIndex((frame, at) => log.slice(at).every((later) => later[name] === end[name]))), done = log.findIndex((frame, at) => log.slice(at).every((later) => !later.wait && later.part === '0'))
  return { ok: names.every((name) => end[name]) && when.every((at) => at === done) && done > 0, says: names.map((name, at) => `${name} ${when[at]}`).join(', ') + `, 끝 ${done}/${log.length}` }
}
const NUMBER = /[\d−+]\d*[\d.,]*/
try {
  await h.ready(); await page.waitForFunction(() => !document.querySelector('.item[aria-disabled]'), null, { timeout: 30_000 })
  await step('처음 읽는 동안', async () => {
    await h.drop(file('넓은 시계열.h5')); await button('지도 열기').waitFor({ timeout: 20_000 }); await hold('analysis.previewBatch'); await film(); await button('지도 열기').click(); await waits('first'); await held(1); await h.still(); await sleep(400)
    const ring = await tide(), seen = await readable(); await app.shot('기다림-처음')
    check('처음 읽는 동안 지도 자리에서 물결이 움직임', ring?.moving === 3 && ring.seen > 0 && ring.inside, JSON.stringify(ring))
    check('처음 읽는 동안 지도, 숫자, 그래프, 지도 단추가 보이지 않음', !seen.texts.length && seen.map === 0 && !seen.lines && !seen.bins && !seen.tools, JSON.stringify(seen))
    check('처음 읽는 동안 오른쪽과 기간을 조작할 수 없음', await page.evaluate(() => ['.side', '.period', '.deck'].every((name) => document.querySelector(name).inert)))
    await page.evaluate(() => window.__free(1)); await held(1); await sleep(300); const half = await readable(); check('절반을 읽어도 아직 아무것도 보이지 않음', !half.texts.length && half.map === 0 && !half.lines && !half.bins, JSON.stringify(half))
    const spoil = await page.addStyleTag({ content: 'main .side .ends span { color: red !important }' }); await sleep(400); check('한 숫자라도 먼저 보이면 찾아냄 (대조군)', (await readable()).texts.some((text) => NUMBER.test(text))); await spoil.evaluate((style) => style.remove())
    await release(); await h.settled(); const all = together(await cut(), ['ends', 'missing', 'top', 'chart', 'bins']); check('지도, 숫자, 분포, 그래프가 한 장면에 함께 나타남', all.ok, all.says)
    const after = await readable(); check('나타난 다음 물결이 사라짐', await tide() === null && after.map === 1 && after.tools > 0 && after.lines > 0 && after.texts.some((text) => NUMBER.test(text)), JSON.stringify(after).slice(0, 200))
  })
  await step('조건을 바꾸는 동안', async () => {
    const first = await flat(controls), told = async () => (await readable()).texts.join(' ')
    await hold('analysis.previewBatch'); await film(); await radio('기간 이동거리').click(); await waits('next'); await sleep(700); await app.shot('기다림-다음'); const ring = await tide(), seen = await readable()
    check('조건을 바꾸면 앞 지도를 흐리게 두고 물결을 띄움', ring?.moving === 3 && ring.inside && seen.map > 0.4 && seen.map < 0.6, `${JSON.stringify(ring)}, 지도 ${seen.map}`)
    const values = await page.evaluate(() => [...document.querySelectorAll('.ends span, .controls .lines > .line:first-child > b, .overview b')].map((one) => getComputedStyle(one).color)); check('새 값을 읽는 동안 앞 조건의 숫자를 보이지 않음', values.length > 4 && values.every((paint) => /, 0\)$/.test(paint)), values.join(' '))
    check('새 값을 읽는 동안에도 조건을 다시 바꿀 수 있음', await page.evaluate(() => !document.querySelector('.side').inert && !document.querySelector('.period').inert) && (await told()).includes('기준점'))
    await radio('연평균 속도').click(); await page.locator('main:not([data-wait])').waitFor({ timeout: 2000 }); const back = await flat(controls); await release(); await h.settled(); check('앞 조건으로 돌아가면 기다리지 않고, 늦게 온 답을 섞지 않음', back === first && await flat(controls) === first, back)
    await cut(); await hold('analysis.previewBatch'); await film(); await radio('기간 이동거리').click(); await waits('next'); await release(); await h.settled(); const all = together(await cut(), ['ends', 'top', 'bins']); check('새 조건의 지도와 숫자가 한 장면에 함께 바뀜', all.ok, all.says)
  })
  await step('칸', async () => {
    await hold('analysis.reading'); await film(); await page.locator('.map-canvas').focus(); await page.keyboard.press('Control+k'); await page.keyboard.type('500 500'); await page.getByRole('option', { name: /^500행 500열로 가기/ }).waitFor(); await page.keyboard.press('Enter'); await page.locator('.waits[data-wait]').first().waitFor(); await h.still(); await sleep(400); await app.shot('기다림-칸')
    const bones = await page.evaluate(() => [...document.querySelectorAll('.reading strong')].map((one) => ({ width: one.getBoundingClientRect().width, bar: getComputedStyle(one).getPropertyValue('--bone') }))); check('칸의 값을 기다리는 동안 막대가 보임', bones.length === 1 && bones[0].width > 60 && !/, 0\)$/.test(bones[0].bar), JSON.stringify(bones))
    await release(); await h.settled(); const all = together(await cut(), ['value', 'used', 'chart']); check('칸을 고르면 값과 그래프가 한 장면에 함께 나타남', all.ok, all.says)
    await button('다른 칸과 비교').click(); await page.locator('.picking-bar').waitFor(); await h.still(); for (const key of ['ArrowDown', 'ArrowLeft']) { await page.keyboard.press(key); await sleep(60) } await hold('dataset.profiles'); await film(); await page.keyboard.press('Enter'); await page.locator('.waits[data-wait]').first().waitFor(); await sleep(200); await release(); await h.settled(); await sleep(300)
    const rows = together(await cut(), ['rows', 'chart']); check('칸을 비교하면 값과 그래프가 한 장면에 함께 나타남', rows.ok, rows.says); await button('칸 비교 닫기').click(); await h.still(); await button('고른 칸 닫기').click(); await h.settled(); await sleep(900)
  })
  await step('나갔다 돌아오기', async () => {
    const tile = page.locator('.tile:not(.add)').first()
    await h.nav('모든 지도'); await h.still(); await sleep(500); await hold('analysis.previewBatch'); await tile.click(); await waits('first'); await h.still(); await sleep(700); const old = await readable(); await app.shot('기다림-다시-열기'); check('다시 열면 지난번 그림을 흐리게만 보임', old.map > 0.2 && old.map < 0.4 && !old.texts.length && !old.lines && !old.tools, JSON.stringify(old))
    await h.nav('모든 지도'); await h.still(); await release(); await sleep(800); await tile.click(); await h.settled(); check('읽는 중에 나가도 오류 없이 다시 열림', await page.locator('.trouble, .toast').count() === 0 && (await readable()).texts.some((text) => NUMBER.test(text)))
  })
  await step('속도 지도', async () => {
    const copy = join(work, '바뀔 속도.h5'); copyFileSync(file('넓은 속도.h5'), copy)
    await h.nav('모든 지도'); await h.still(); await hold('raster.velocityWindows', 1); await film(); await h.drop(file('넓은 속도.h5')); await waits('first'); await held(1); await sleep(600); await release(); await h.settled(); const all = together(await cut(), ['ends', 'missing', 'top', 'bins']); check('속도 지도도 다 읽은 뒤 한 장면에 나타남', all.ok, all.says)
    await h.nav('모든 지도'); await h.still(); await hold('raster.velocityWindows'); await h.drop(copy); await waits('first'); await held(1); copyFileSync(file('velocity.h5'), copy); await release(); const box = page.locator('.on-map .trouble'); await box.waitFor({ timeout: 15_000 }); await sleep(500); await app.shot('기다림-못-읽음')
    check('읽지 못하면 물결을 멈추고 이유와 다시 읽기를 보임', await tide() === null && await page.locator('[data-wait]').count() === 0 && (await flat(box)).includes('파일이 바뀌었습니다') && await button('다시 읽기').count() === 1, await flat(box))
    const none = await page.evaluate(() => ({ missing: document.querySelector('.controls .lines .line b').textContent, top: document.querySelector('.overview')?.textContent ?? '', ends: getComputedStyle(document.querySelector('.ends')).visibility, bins: document.querySelectorAll('.bins i').length })); check('읽지 못한 지도의 숫자를 보이지 않음', none.missing === '읽기 실패' && none.ends === 'hidden' && !none.top && !none.bins, JSON.stringify(none))
  })
  await step('엔진이 끊김', async () => {
    await h.nav('모든 지도'); await h.still(); await hold('raster.velocityWindows'); await h.drop(file('넓은 속도.h5')); await waits('first'); await held(1); process.kill(children(app.pid).find((item) => item.name === 'SatSonar.Engine.exe').pid)
    const off = page.locator('.cut'); await off.waitFor({ timeout: 10_000 }); await release(); await sleep(700); const still = await tide(); await app.shot('기다림-끊김'); await button('다시 연결').click(); await off.waitFor({ state: 'hidden', timeout: 30_000 }); await h.settled(); check('엔진이 끊기면 물결을 멈추고 다시 연결하면 이어 읽음', still === null && (await readable()).texts.some((text) => NUMBER.test(text)), JSON.stringify(still))
  })
  await step('움직임 줄이기', async () => {
    await page.emulateMedia({ reducedMotion: 'reduce' }); await sleep(300); await h.nav('모든 지도'); await sleep(300); await hold('raster.velocityWindows'); await h.drop(file('넓은 속도.h5')); await waits('first'); await held(1); await sleep(300); const ring = await tide(), sweep = await page.evaluate(() => getComputedStyle(document.querySelector('.side .card'), '::after').display); await app.shot('기다림-움직임-줄이기'); await release(); await h.settled(); const after = await readable()
    check('움직임 줄이기: 물결이 멈춘 고리로 보이고 바로 나타남', ring?.moving === 0 && ring.seen === 3 && sweep === 'none' && after.map === 1, `${JSON.stringify(ring)} ${sweep} ${after.map}`)
  })
  check('화면 오류 없음', app.errors.length === 0, app.errors.join(' | ').slice(0, 300))
} finally { await app.close() }
await clean(data); await sleep(300); discard(work); finish()
