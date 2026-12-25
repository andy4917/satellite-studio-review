// 나타나는 것마다 사라지는 움직임이 짝으로 있고 둘 다 끝까지 가는지, 도중에 되돌리면 하던 자리에서 이어지는지 본다.
// 장면의 수는 세지 않는다. 브라우저가 전환을 끝냈다고 알리는 때에 그 조각이 보이는지 가려졌는지를 읽는다.
import { check, children, clean, finish, folder, launch, plan, sleep } from './app.mjs'
import { testInput } from './assemble.mjs'
import { hands } from './hands.mjs'
import { join } from 'node:path'

const PAIRS = ['메뉴 가지', '찾기 창', '찾기 창 뒤의 어둠', '줄을 눌러 뜬 창', '설명', '놓기 안내', '고르는 중 막대', '알림', '조건에 따라 끼어드는 줄', '색 범위를 넘은 칸 수', '엔진 끊김 안내']
plan([...PAIRS.flatMap((name) => [`${name}: 나타나는 움직임이 끝까지 감`, `${name}: 사라지는 움직임이 끝까지 가고 자리를 비움`]),
  '내보내기: 저장하지 않은 지도도 한 번에 저장하고 파일을 고르게 함', '내보내기와 저장의 그림이 서로 다르고, 내보내기는 화면마다 같은 그림',
  '고르는 동안 지도 이름이 막대에 자리를 내주고, 끝나면 돌아옴', '메뉴 가지: 지금 화면까지 이르는 줄기만 진함', '메뉴 가지: 연 지도를 다시 누르면 접히고, 접혀도 지금 자리를 표시함', '사라지는 중에 다시 열면 하던 자리에서 되돌아옴', '사라지는 중인 것은 눌리지 않고 읽히지 않음', '막힌 단추를 누르면 흔들리고 이유를 말함', '움직임을 줄이면 움직이지 않고 바로 나타나고 사라짐', '화면 오류 없음'])
const data = folder(), app = await launch({ data }), h = hands(app), { page } = app
const session = app.session ??= await page.context().newCDPSession(page), drag = (type) => session.send('Input.dispatchDragEvent', { type, x: 500, y: 400, data: { items: [], files: [join(testInput(), '실측 대조', '등간격.h5')], dragOperationsMask: 1 } })
/** 디버그 신호의 취소는 화면에 dragleave를 보내지 않아 그 사건만 직접 알린다. */
const leave = () => page.evaluate(() => { document.body.dispatchEvent(new DragEvent('dragleave', { bubbles: true })) })
const listen = () => page.evaluate(() => {
  window.__ended = []
  document.addEventListener('transitionend', ({ target, propertyName, pseudoElement }) => { if (propertyName === 'opacity') window.__ended.push({ target, pseudo: pseudoElement, shown: Number(getComputedStyle(target, pseudoElement || null).opacity) }) }, true)
})
/** 그 조각의 투명도 전환이 끝난 기록. 1이면 다 나타났고 0이면 다 물러났다. */
const ended = (selector, pseudo = '') => page.evaluate(([selector, pseudo]) => window.__ended.filter((item) => item.pseudo === pseudo && item.target.matches(selector)).map((item) => item.shown), [selector, pseudo])
const gone = (selector) => page.evaluate((selector) => ![...document.querySelectorAll(selector)].some((e) => e.checkVisibility()), selector)
const until = async (test) => { for (let i = 0; i < 40; i++) { if (await test()) return true; await sleep(50) } return false }
async function pair(names, selector, come, go) {
  const list = [names].flat(), pseudo = (at) => at ? '::backdrop' : ''
  await page.evaluate(() => { window.__ended = [] }); await come()
  for (const [at, name] of list.entries()) check(`${name}: 나타나는 움직임이 끝까지 감`, await until(async () => (await ended(selector, pseudo(at))).includes(1)))
  await page.evaluate(() => { window.__ended = [] }); await go()
  for (const [at, name] of list.entries()) check(`${name}: 사라지는 움직임이 끝까지 가고 자리를 비움`, await until(async () => (await ended(selector, pseudo(at))).includes(0)) && await until(() => gone(selector)))
}
const picture = (locator) => locator.locator('svg').last().evaluate((e) => [...e.children].map((part) => part.outerHTML).join(''))
try {
  await h.ready(); await listen()
  await h.step('여는 화면', async () => {
    await h.drop(join(testInput(), '실측 대조', '등간격.h5')); await h.button('지도 열기').waitFor({ timeout: 20_000 }); await h.quality(); const part = page.getByRole('checkbox', { name: /일부 영역만/ })
    await pair('조건에 따라 끼어드는 줄', '.reveal', () => part.check(), () => part.uncheck()); await page.keyboard.press('Escape'); await sleep(200); await h.button('닫기').click(); await sleep(600)
  })
  await page.getByRole('button', { name: '예제 열기' }).click(); await h.settled(); await sleep(700)
  await h.step('뜨는 것', async () => {
    await pair(['찾기 창', '찾기 창 뒤의 어둠'], 'dialog.command', () => page.keyboard.press('Control+k'), () => page.keyboard.press('Escape'))
    await pair('줄을 눌러 뜬 창', '.popover', () => h.controls.locator('.line', { hasText: '기준점' }).click(), () => page.keyboard.press('Escape'))
    await page.mouse.move(400, 300); await sleep(300); await pair('설명', '.tip', () => h.button('지도 저장').hover(), () => page.mouse.move(400, 300))
    await pair('놓기 안내', '.drop', () => drag('dragEnter'), leave)
  })
  await h.step('알림', async () => {
    await pair('알림', '.toast', async () => { await page.locator('.opener.title').click(); await h.button('원본 확인').click() }, () => page.locator('.toast').getByRole('button', { name: '알림 닫기' }).click())
  })
  await h.step('색 범위', async () => {
    await h.button('색 범위').click(); const end = page.getByLabel(/^최댓값/); await end.waitFor()
    await pair('색 범위를 넘은 칸 수', '.ways .fade', async () => { await end.fill('100'); await page.keyboard.press('Escape') }, () => page.locator('.ways button').click())
  })
  await h.step('저장', async () => {
    const out = page.locator('.save button[aria-label=내보내기]'), disk = await picture(h.button('지도 저장')), file = await picture(out)
    await out.click(); const list = page.locator('.popover:popover-open .maps button'); await list.first().waitFor({ timeout: 60_000 })
    check('내보내기: 저장하지 않은 지도도 한 번에 저장하고 파일을 고르게 함', await list.count() === 2 && await page.locator('[aria-label="저장 완료"]').isVisible(), (await list.allInnerTexts()).join(' / ').replace(/\n/g, ' '))
    await page.keyboard.press('Escape'); await sleep(300)
    const kept = page.locator('[aria-label="저장 완료"]'); await kept.click({ force: true }); const shaking = await kept.evaluate((e) => e.getAnimations().filter((one) => !(one instanceof CSSTransition)).length); await sleep(300)
    check('막힌 단추를 누르면 흔들리고 이유를 말함', shaking === 1 && await page.locator('.tip:popover-open').innerText() === await kept.getAttribute('data-tip'), `${shaking}`)
    await h.nav('현장 대조'); await h.button('예제 현장 기록 사용하기').click(); await page.getByLabel('위성 입사각').waitFor(); await h.button('대조하기').click(); const csv = h.button('CSV로 내보내기'); await csv.waitFor({ timeout: 40_000 }); await sleep(600); const again = await picture(csv); await h.nav('지도'); await sleep(600)
    check('내보내기와 저장의 그림이 서로 다르고, 내보내기는 화면마다 같은 그림', disk !== file && again === file)
  })
  await h.step('고르기', async () => {
    await h.nav('비탈면'); await sleep(700); await pair('고르는 중 막대', '.picking-bar', () => page.getByRole('button', { name: /^위쪽 A / }).click(), () => h.button('멈추기').click()); await sleep(500)
    await page.getByRole('button', { name: /^위쪽 A / }).click(); await page.locator('.picking-bar').waitFor(); await sleep(700); const named = page.locator('.pane > .name'), away = !await named.isVisible(); await h.button('멈추기').click(); const bar = page.locator('.picking-bar.leaving'), quiet = await bar.count() ? await bar.evaluate((e) => e.inert && getComputedStyle(e.querySelector('button')).pointerEvents === 'none') : null
    check('사라지는 중인 것은 눌리지 않고 읽히지 않음', quiet === true, `${quiet}`); await h.nav('지도'); await sleep(700); check('고르는 동안 지도 이름이 막대에 자리를 내주고, 끝나면 돌아옴', away && await named.evaluate((e) => e.checkVisibility({ visibilityProperty: true }) && getComputedStyle(e).opacity === '1'))
  })
  await h.step('메뉴 가지', async () => {
    const rows = () => page.evaluate(() => [...document.querySelectorAll('.tree li')].map((li) => { const ink = getComputedStyle(document.body).color, trunk = getComputedStyle(li, '::after'), twig = getComputedStyle(li, '::before'); return (trunk.content !== 'none' && trunk.backgroundColor === ink ? '줄기' : '') + (twig.borderBottomColor === ink ? '가지' : '') || '옅음' }).join())
    await h.nav('구역'); await sleep(900); const path = await rows(); check('메뉴 가지: 지금 화면까지 이르는 줄기만 진함', path === '줄기,줄기,줄기,가지,옅음', path); await h.nav('지도'); await sleep(900)
    const top = h.menu.getByRole('button', { name: '가상 예제', exact: true }), open = await top.getAttribute('aria-expanded'); await top.click(); await sleep(500); check('메뉴 가지: 연 지도를 다시 누르면 접히고, 접혀도 지금 자리를 표시함', open === 'true' && await gone('.tree') && await top.getAttribute('aria-expanded') === 'false' && await top.getAttribute('aria-current') === 'page')
    await pair('메뉴 가지', '.tree .item', () => top.click(), () => h.nav('모든 지도')); await sleep(600); await top.click(); await h.settled(); await sleep(700)
  })
  await h.step('되돌리기', async () => {
    await page.keyboard.press('Control+k'); await sleep(500); await page.keyboard.press('Escape')
    const half = await page.evaluate(() => { const box = document.querySelector('dialog.command'), one = box.getAnimations().find((item) => item.transitionProperty === 'opacity'); if (!one) return null; one.pause(); one.currentTime = 50; return Number(getComputedStyle(box).opacity) })
    await page.keyboard.press('Control+k'); const from = await page.evaluate(() => { const one = document.querySelector('dialog.command').getAnimations().find((item) => item.transitionProperty === 'opacity'); return one ? Number(one.effect.getKeyframes()[0].opacity) : null }); await sleep(400)
    const back = await page.locator('dialog.command').evaluate((e) => e.open && getComputedStyle(e).opacity === '1'); check('사라지는 중에 다시 열면 하던 자리에서 되돌아옴', half > 0 && half < 1 && from !== null && Math.abs(from - half) < 0.02 && back, `${half?.toFixed(2)}에서 ${from?.toFixed(2)}부터`); await page.keyboard.press('Escape'); await sleep(300)
  })
  await h.step('끊김', async () => { process.kill(children(app.pid).find(({ name }) => name === 'SatSonar.Engine.exe').pid); await pair('엔진 끊김 안내', '.cut', () => page.locator('.cut').waitFor({ timeout: 10_000 }), () => h.button('다시 연결').click()); await h.settled() })
  await h.step('줄이기', async () => {
    await h.nav('설정'); await h.radio('줄이기').click(); await sleep(300); await page.evaluate(() => { window.__ended = [] })
    await page.keyboard.press('Control+k'); const shown = await page.locator('dialog.command').evaluate((e) => getComputedStyle(e).opacity); await page.keyboard.press('Escape'); const left = await gone('dialog.command'); await drag('dragEnter'); await page.locator('.drop').waitFor(); await leave(); await sleep(400)
    const moved = await page.evaluate(() => window.__ended.length); check('움직임을 줄이면 움직이지 않고 바로 나타나고 사라짐', shown === '1' && left && await gone('.drop') && moved === 0, `${shown} ${left} ${moved}`)
  })
  check('화면 오류 없음', app.errors.length === 0, app.errors.join(' | ').slice(0, 300))
} finally { await app.close() }
await clean(data); finish()
