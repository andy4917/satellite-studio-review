// 앱을 켜면 시작 장면이 먼저 나오고, 다 읽은 다음 본문과 메뉴가 차례로 들어오는지 본다.
import { join } from 'node:path'
import { check, clean, finish, folder, launch, plan, sleep } from './app.mjs'
import { discard } from './assemble.mjs'
import { hands } from './hands.mjs'
import { inputs } from './inputs.mjs'

plan(['시작 장면이 첫 장면부터 보임', '시작 장면의 테마가 처음부터 맞음', '시작 장면에 메뉴와 본문이 보이지 않음', '목록을 읽는 동안 시작 장면이 남음', '오래 걸리면 하고 있는 일을 알림', '시작 장면에서는 단축키가 움직이지 않음',
  '로고가 가운데에서 메뉴의 제자리로 감', '본문이 먼저, 메뉴가 그다음에 들어옴', '넘어간 뒤 시작 장면이 남지 않음', '목록의 그림이 처음부터 다 보임', '움직임을 줄이면 한 번에 넘어감', '파일로 시작하면 처음 보이는 본문이 그 지도임', '화면 오류 없음'])
const { work, folder: files } = inputs(), data = folder(), app = await launch({ data }), h = hands(app), { page, button } = h
/** 첫 장면부터 무엇이 보이는지 적는다. what이 든 요청은 풀어 줄 때까지 보내지 않는다. */
const record = (what) => {
  const seen = window.__seen = [], view = window.chrome.webview, send = view.postMessage.bind(view), held = []
  window.__free = () => { what = null; held.splice(0).forEach((message) => send(message)) }
  view.postMessage = (message) => { if (what && JSON.stringify(message).includes(what)) held.push(message); else send(message) }
  const look = () => {
    const start = document.getElementById('start'), nav = document.querySelector('.nav'), main = document.querySelector('main'), { theme, begin } = document.documentElement?.dataset ?? {}
    if (document.body) seen.push({ start: !!start?.querySelector('.mark'), nav: !!nav, main: main?.className ?? null, theme, begin: begin !== undefined, pictures: [...document.querySelectorAll('.tile img')].map((image) => image.complete && image.naturalWidth > 0) })
    if (begin !== undefined && !window.__plan) {
      const moves = document.getAnimations().filter(({ effect }) => effect.pseudoElement?.startsWith('::view-transition')), of = (name) => moves.find(({ effect }) => effect.pseudoElement === name)
      const slide = of('::view-transition-new(start-nav)'), rise = of('::view-transition-new(start-main)'), mark = of('::view-transition-group(start-mark)')
      if (slide && rise && mark) {
        const at = nav.querySelector('.mark').getBoundingClientRect(), from = new DOMMatrix(mark.effect.getKeyframes()[0].transform), { width, height } = mark.effect.getKeyframes()[0]
        window.__plan = { nav: slide.effect.getComputedTiming().delay, main: rise.effect.getComputedTiming().delay, from: [from.e + parseFloat(width) / 2, from.f + parseFloat(height) / 2], to: [at.x + at.width / 2, at.y + at.height / 2], middle: [innerWidth / 2, innerHeight / 2], moving: mark.effect.getKeyframes()[0].transform !== new DOMMatrix([1, 0, 0, 1, at.x, at.y]).toString() }
      }
    }
    requestAnimationFrame(look)
  }
  requestAnimationFrame(look)
}
const begun = () => page.waitForFunction(() => !document.getElementById('start') && !('begin' in document.documentElement.dataset), null, { timeout: 30_000 })

await begun()
await button('예제 열기').click(); await h.settled(); await h.nav('모든 지도'); await page.locator('.tile img').first().waitFor()
await page.addInitScript(record, 'project.list')
await page.reload(); await page.waitForFunction(() => window.__seen?.length > 5)
const first = await page.evaluate(() => window.__seen[0]), theme = await page.evaluate(() => matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')
check('시작 장면이 첫 장면부터 보임', first.start && !first.nav, JSON.stringify(first))
check('시작 장면의 테마가 처음부터 맞음', await page.evaluate(() => new Set(window.__seen.map((one) => one.theme)).size) === 1 && first.theme === theme, first.theme)
await sleep(2600)
const waiting = await page.evaluate(() => { const note = document.querySelector('#start p'); return { start: !!note, nav: !!document.querySelector('.nav'), said: note?.textContent, clear: note && getComputedStyle(note).opacity } })
check('목록을 읽는 동안 시작 장면이 남음', waiting.start && !waiting.nav, JSON.stringify(waiting))
check('오래 걸리면 하고 있는 일을 알림', waiting.said === '계산 엔진을 연결하고 있습니다' && waiting.clear === '1', `${waiting.said} ${waiting.clear}`)
await page.keyboard.press('Control+k'); await sleep(200)
check('시작 장면에서는 단축키가 움직이지 않음', !await page.locator('dialog[open]').count())
await page.evaluate(() => window.__free()); await begun(); await sleep(300)
const { seen, moves } = await page.evaluate(() => ({ seen: window.__seen, moves: window.__plan })), near = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]) < 3
check('시작 장면에 메뉴와 본문이 보이지 않음', seen.some((one) => one.start) && !seen.some((one) => one.start && (one.nav || one.main !== null)), `${seen.filter((one) => one.start).length}장면`)
check('로고가 가운데에서 메뉴의 제자리로 감', moves && near(moves.from, moves.middle) && moves.to[0] < 60 && moves.to[1] < 60, JSON.stringify(moves))
check('본문이 먼저, 메뉴가 그다음에 들어옴', moves && moves.nav > moves.main, `본문 ${moves?.main} ms, 메뉴 ${moves?.nav} ms`)
check('넘어간 뒤 시작 장면이 남지 않음', !seen.at(-1).start && !seen.at(-1).begin && seen.at(-1).nav)
const listed = seen.find((one) => one.nav)
check('목록의 그림이 처음부터 다 보임', listed.pictures.length > 0 && listed.pictures.every(Boolean), listed.pictures.join())
await page.emulateMedia({ reducedMotion: 'reduce' }); await page.reload(); await page.waitForFunction(() => window.__seen?.length > 5); await page.evaluate(() => window.__free()); await begun(); await sleep(200)
const calm = await page.evaluate(() => ({ begin: window.__seen.some((one) => one.begin), nav: window.__seen.at(-1).nav, motion: document.documentElement.dataset.motion }))
check('움직임을 줄이면 한 번에 넘어감', !calm.begin && calm.nav && calm.motion === 'reduced', JSON.stringify(calm))
const errors = [...app.errors]
await app.close()

const other = folder(), direct = await launch({ data: other, args: [join(files, '넓은 속도.h5')] })
await direct.page.waitForFunction(() => document.querySelector('main'), null, { timeout: 60_000 })
const opened = await direct.page.evaluate(() => ({ start: !!document.getElementById('start'), name: document.querySelector('main .name')?.textContent, home: !!document.querySelector('.gallery, .start') }))
check('파일로 시작하면 처음 보이는 본문이 그 지도임', !opened.start && !opened.home && opened.name?.includes('넓은 속도'), JSON.stringify(opened))
errors.push(...direct.errors)
await direct.close()
check('화면 오류 없음', !errors.length, errors.join('; '))
await clean(data); await clean(other); discard(work); finish()
