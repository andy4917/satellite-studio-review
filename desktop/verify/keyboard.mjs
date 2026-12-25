// 마우스를 한 번도 쓰지 않고 예제를 열어 지도를 읽고, 저장하고, 대조하고, 다시 찾는다. 이름은 브라우저가 화면 읽기 프로그램에 건네는 것을 그대로 읽는다.
import { existsSync, readdirSync } from 'node:fs'
import { check, clean, finish, folder, launch, plan, sleep } from './app.mjs'
import { hands } from './hands.mjs'

const SCREENS = ['첫 화면', '지도', '고른 칸', '기준 창', '현장 대조', '비탈면', '구역', '기록', '표', '검색', '위성자료', '시계열 만들기', '설정', '모든 지도']
plan([
  '첫 화면에서 Tab으로 예제를 엶', '지도가 열리면 초점이 지도에 있음', '방향키로 칸을 고름', '고른 칸과 값을 화면 읽기에만 한 번 더 알림', '더하기와 0으로 확대하고 되돌림', '방향키로 볼 것을 바꿈', '기간 막대를 방향키로 옮김', '색 범위를 방향키로 바꿈',
  '작은 창이 열리면 초점이 그 안에 있음', 'Esc로 닫으면 연 단추로 돌아옴', '지도에서 기준점을 방향키와 Enter로 고름', '고른 뒤에도 초점을 잃지 않음', 'Ctrl+Z로 되돌림', 'Ctrl+S로 저장함', '저장 창을 취소하면 파일이 없고 초점이 남음',
  '비교할 칸을 키보드로 더함', '현장 대조를 키보드로 마침', '기록에서 결과를 다시 엶', '표의 줄을 키보드로 고름', 'Ctrl+K로 칸을 찾아감', '검색을 닫으면 앞의 초점으로 돌아옴', '설정을 방향키로 바꿈', '메뉴를 접었다 펼쳐도 초점이 남음',
  ...SCREENS.flatMap((screen) => [`${screen}: 모든 조작에 읽을 이름이 있음`, `${screen}: Tab으로 닿는 곳마다 초점이 보임`]),
  '이름을 지운 단추를 찾아냄 (대조군)', '초점 표시를 지운 단추를 찾아냄 (대조군)', '밝은 화면: 글자 대비 4.5 이상', '어두운 화면: 글자 대비 4.5 이상', '흐린 글자를 찾아냄 (대조군)', '화면 오류 없음'
])
const data = folder(), app = await launch({ data }), h = hands(app), { page, flat, summary, settled, step } = h, press = (key) => page.keyboard.press(key)
const cdp = app.session ??= await page.context().newCDPSession(page)
const now = () => page.evaluate(() => { const e = document.activeElement; return !e || e === document.body ? '' : (e.getAttribute('aria-label') || e.labels?.[0]?.innerText || e.innerText || e.tagName).replace(/\s+/g, ' ').trim() })
/** Tab만 눌러 이름이 맞는 곳까지 간다. 한 바퀴를 돌아도 없으면 실패다. */
const reach = async (name, key = 'Tab') => {
  for (let i = 0; i < 90; i++) {
    const target = await now()
    if (typeof name === 'string' ? target === name : name.test(target)) return
    await nextTabStop(key, 'REACH_FOCUS')
  }
  throw new Error(`${name}까지 키보드로 갈 수 없습니다. 지금은 ${await now() || '초점 없음'}`)
}
const go = async (name, key) => { await reach(name, key); await press('Enter') }
const CONTROLS = new Set(['button', 'textbox', 'combobox', 'slider', 'radio', 'checkbox', 'link', 'application', 'option', 'menuitem', 'spinbutton', 'searchbox', 'dialog', 'radiogroup', 'table', 'image', 'progressbar', 'navigation', 'Date'])
/** 화면 읽기 프로그램이 받는 나무에서 이름이 없는 조작을 찾는다. */
const nameless = async () => { const { nodes } = await cdp.send('Accessibility.getFullAXTree'), all = nodes.filter((node) => !node.ignored && CONTROLS.has(node.role?.value)); return { count: all.length, bad: all.filter((node) => !node.name?.value?.trim()).map((node) => node.role.value) } }
/** Tab으로 한 바퀴를 돌며, 초점이 있을 때와 없을 때의 그림이 다른지 본다. */
const firstTab = () => page.evaluate(() => {
  document.body.tabIndex = -1
  document.body.focus()
  document.body.removeAttribute('tabindex')
  window.__stops = new Set()
})
async function nextTabStop(key = 'Tab', traceKind = 'TABLE_FOCUS') {
  await page.evaluate(() => {
    const step = window.__tabStep = { before: document.activeElement, start: performance.now(), events: [] }
    const mark = event => {
      step.events.push([event.type, Math.round(performance.now() - step.start)])
      if (event.type === 'focusin') step.entered = event.target
    }
    window.addEventListener('blur', mark)
    window.addEventListener('focus', mark)
    document.addEventListener('focusin', mark)
    step.stop = () => {
      window.removeEventListener('blur', mark)
      window.removeEventListener('focus', mark)
      document.removeEventListener('focusin', mark)
    }
  })
  let completed = false
  try {
    await press(key)
    await page.waitForFunction(() => {
      const current = document.activeElement, step = window.__tabStep
      return document.hasFocus() && current?.isConnected && current !== document.body &&
        current !== step.before && current === step.entered
    }, null, { timeout: 5000 })
    completed = true
  } finally {
    const trace = await page.evaluate(() => {
      const step = window.__tabStep, to = document.activeElement
      step.stop()
      delete window.__tabStep
      const name = e => e && (e.getAttribute('aria-label') || e.tagName)
      return { from: name(step.before), to: name(to), events: step.events, foreground: document.hasFocus() }
    })
    if (!completed || trace.events.length > 1) console.log(traceKind, Date.now(), JSON.stringify({ ...trace, key }))
  }
}
async function tableCycle(maxTabs) {
  await firstTab()
  for (let i = 0; i < maxTabs; i++) {
    await nextTabStop()
    const cycle = await page.evaluate(() => {
      const e = document.activeElement, seen = window.__stops
      if (!e || e === document.body) return null
      if (!seen.has(e)) { seen.add(e); return null }
      const stops = [...seen]
      return { first: e === stops[0], repeatAt: stops.indexOf(e), visited: stops.length,
        table: stops.filter(item => item.matches('.cells .scroll')).length, inside: stops.filter(item => item.closest('.cells table')).length }
    })
    if (cycle) {
      console.log('TABLE_CYCLE', JSON.stringify(cycle))
      if (!cycle.first || cycle.table !== 1 || cycle.inside) throw Error('PARTIAL_TABLE_CYCLE')
      return
    }
  }
  throw Error('NO_TABLE_CYCLE')
}
const rings = async (table = false) => {
  const maxTabs = table ? await page.evaluate(() => document.querySelectorAll('*').length + 2) : 90
  const bad = []
  if (table) await tableCycle(maxTabs).catch(error => bad.push(String(error)))
  await firstTab()
  let count = 0, complete = false
  for (let i = 0; i < maxTabs; i++) {
    if (table) await nextTabStop()
    else await press('Tab')
    const at = await page.evaluate(() => {
      const e = document.activeElement, seen = window.__stops
      if (!e || e === document.body) return null
      if (seen.has(e)) return { repeat: true, first: e === seen.values().next().value }
      seen.add(e)
      window.__tabTarget = e
      const r = e.getBoundingClientRect(), x = Math.max(0, r.left - 5), y = Math.max(0, r.top - 5)
      return {
        clip: { x, y, width: Math.min(innerWidth, r.right + 5) - x, height: Math.min(innerHeight, r.bottom + 5) - y },
        name: (e.getAttribute('aria-label') || e.innerText || e.tagName).replace(/\s+/g, ' ').slice(0, 24),
        caret: e.matches('input[role=combobox]') && getComputedStyle(e).caretColor !== 'rgba(0, 0, 0, 0)'
      }
    })
    if (!at) continue
    if (at.repeat) { complete = at.first; break }
    count++
    if (at.clip.width < 6 || at.clip.height < 6) { bad.push(at.name + ' OUT_OF_VIEW'); continue }
    await sleep(190)
    const on = await page.screenshot({ clip: at.clip })
    const observed = await page.evaluate(() => {
      const e = window.__tabTarget, actual = document.activeElement, r = e.getBoundingClientRect()
      const detail = { active: e === actual, connected: e.isConnected, foreground: document.hasFocus(),
        focused: e.matches(':focus-visible'), outline: getComputedStyle(e).outline, left: r.left, top: r.top,
        hit: e.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)) }
      window.__was = actual
      actual.blur()
      return detail
    })
    await sleep(190)
    const off = await page.screenshot({ clip: at.clip })
    const restored = await page.evaluate(() => {
      const e = window.__tabTarget
      const inactive = document.activeElement !== e
      window.__was.focus({ focusVisible: true })
      return { inactive, same: document.activeElement === e }
    })
    if ((on.equals(off) && !at.caret) || (table && (!observed.active || !observed.connected || !restored.inactive || !restored.same)))
      bad.push(at.name + ' ' + JSON.stringify({ observed, restored, clip: at.clip }))
  }
  if (table && !complete) bad.push('TABLE_RING_CYCLE_INCOMPLETE')
  return { count, bad }
}
/** 비활성 조작을 빼고, 글자와 그 바탕의 대비가 4.5보다 낮은 것을 찾는다. */
const faint = () => page.evaluate(() => {
  const draw = document.createElement('canvas').getContext('2d', { willReadFrequently: true }), rgb = (css) => { draw.clearRect(0, 0, 1, 1); draw.fillStyle = css; draw.fillRect(0, 0, 1, 1); return [...draw.getImageData(0, 0, 1, 1).data] }, light = ([r, g, b]) => { const f = (v) => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b) }, over = (a, b) => { const k = a[3] / 255; return [0, 1, 2].map((i) => a[i] * k + b[i] * (1 - k)).concat(255) }
  const found = new Set(); let count = 0
  for (const e of document.querySelectorAll('body *')) {
    if (![...e.childNodes].some((node) => node.nodeType === 3 && node.data.trim()) || e.closest('.sr-only, [aria-disabled=true], :disabled, [inert], script, style, option') || !e.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue
    const layers = []; for (let p = e; p; p = p.parentElement) layers.push(rgb(getComputedStyle(p).backgroundColor)); const back = layers.reverse().reduce((under, layer) => over(layer, under), [255, 255, 255, 255]), ink = over(rgb(getComputedStyle(e).color), back), [a, b] = [light(ink), light(back)].sort((x, y) => y - x), ratio = (a + 0.05) / (b + 0.05); count++
    if (ratio < 4.5) found.add(`${e.innerText.slice(0, 16)} ${ratio.toFixed(2)}`)
  }
  return { count, found: [...found] }
})
const seen = []
async function look(screen) {
  const names = await nameless()
  check(`${screen}: 모든 조작에 읽을 이름이 있음`, names.count > 4 && names.bad.length === 0, `${names.count}개 ${names.bad.join(', ')}`)
  const ring = await rings(screen === '표').catch(error => ({ count: 0, bad: [String(error)] }))
  check(`${screen}: Tab으로 닿는 곳마다 초점이 보임`, ring.count >= (screen === '검색' ? 1 : 8) && ring.bad.length === 0, `${ring.count}곳 ${ring.bad.join(' / ')}`)
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await sleep(260)
    const { count, found } = await faint()
    seen.push({ theme, count, found: found.map((text) => `${screen}: ${text}`) })
  }
  await page.emulateMedia({ colorScheme: 'light' })
  await sleep(200)
}
try {
  await h.ready(); await page.waitForFunction(() => !document.querySelector('.item[aria-disabled]'), null, { timeout: 30_000 }); await sleep(500)
  await step('첫 화면', async () => { await look('첫 화면'); await page.evaluate(() => document.activeElement?.blur()); await go('예제 열기'); await settled(); check('첫 화면에서 Tab으로 예제를 엶', await page.locator('.map-canvas').isVisible()); check('지도가 열리면 초점이 지도에 있음', (await now()).includes('2행 4열'), await now()) })
  await step('지도 읽기', async () => {
    for (const key of ['ArrowRight', 'ArrowRight', 'ArrowRight', 'ArrowRight']) await press(key); await settled(); check('방향키로 칸을 고름', (await flat(summary.locator('h2'))).startsWith('0행 3열') && (await flat(summary)).includes('−304.4'), (await flat(summary)).slice(0, 60))
    const told = await page.evaluate(() => [...document.querySelectorAll('[aria-live], [role=status], output')].map((e) => e.textContent.replace(/\s+/g, ' ').trim()).filter(Boolean)); check('고른 칸과 값을 화면 읽기에만 한 번 더 알림', told.some((text) => text.includes('0행 3열') && text.includes('−304.4')) && await page.locator('.sr-only').evaluateAll((all) => all.length > 0 && all.every((e) => e.offsetWidth <= 1 && e.offsetHeight <= 1)), told.join(' / ').slice(0, 200))
    const place = () => page.locator('.ruler i').evaluate((e) => e.getBoundingClientRect().width + e.nextElementSibling.textContent); const before = await place(); await press('+'); await sleep(600); const zoomed = await place(); await press('0'); await sleep(700); check('더하기와 0으로 확대하고 되돌림', zoomed !== before && await place() === before, `${before} → ${zoomed} → ${await place()}`)
    await reach('연평균 속도'); await press('ArrowRight'); await settled(); check('방향키로 볼 것을 바꿈', await h.radio('기간 이동거리').getAttribute('aria-checked') === 'true' && await now() === '기간 이동거리', await now())
    await reach('종료일'); await press('ArrowLeft'); await settled(); const day = () => page.getByRole('slider', { name: '종료일' }).getAttribute('aria-valuetext'), moved = await day(); await press('End'); await settled(); check('기간 막대를 방향키로 옮김', moved === '2024-01-25' && await day() === '2024-02-06' && await now() === '종료일', `${moved} → ${await day()}`)
    await reach(/방향 색 범위$/, 'Shift+Tab'); const limit = () => page.evaluate(() => Number(document.activeElement.getAttribute('aria-valuenow'))), was = await limit(); await press('ArrowRight'); await sleep(200); const wider = await limit(); await press('ArrowLeft'); await sleep(200); check('색 범위를 방향키로 바꿈', wider !== was && await limit() === was, `${was} → ${wider} → ${await limit()}`)
    await reach('기간 이동거리', 'Shift+Tab'); await press('ArrowLeft'); await settled(); await look('고른 칸')
  })
  await step('기준과 저장', async () => {
    await go(/^기준점/); await sleep(350); const inside = await page.evaluate(() => !!document.activeElement.closest('.popover:popover-open')); check('작은 창이 열리면 초점이 그 안에 있음', inside, await now()); await look('기준 창'); await press('Escape'); await sleep(250); await go(/^기준점/); await sleep(350)
    await press('Escape'); await sleep(250); check('Esc로 닫으면 연 단추로 돌아옴', (await now()).startsWith('기준점') && await page.locator('.popover:popover-open').count() === 0, await now())
    await press('Enter'); await sleep(350); await go('지도에서 기준점 고르기'); await page.locator('.picking-bar').waitFor(); for (const key of ['ArrowRight', 'ArrowDown']) await press(key); await press('Enter'); await settled(); const chosen = await h.line('기준점'); check('지도에서 기준점을 방향키와 Enter로 고름', /^\d행 \d열$/.test(chosen) && chosen !== '0행 0열', chosen); check('고른 뒤에도 초점을 잃지 않음', await now() !== '', await now())
    await press('Control+z'); await settled(); check('Ctrl+Z로 되돌림', await h.line('기준점') === '0행 0열', await h.line('기준점')); await press('Control+s'); await page.locator('[aria-label="저장 완료"]').waitFor({ timeout: 60_000 }); check('Ctrl+S로 저장함', await now() !== '', await now()); await settled(); await look('지도')
    await go('내보내기'); await sleep(350); await reach(/^GeoTIFF/); const { answer } = await import('./dialogs.mjs'), files = readdirSync(app.out).length, [title] = await Promise.all([answer(app.pid), press('Enter')]); await sleep(600); check('저장 창을 취소하면 파일이 없고 초점이 남음', !!title && existsSync(app.out) && readdirSync(app.out).length === files && await now() !== '', `${title} / ${await now()}`); await press('Escape'); await sleep(200)
  })
  await step('비교와 대조', async () => {
    await go('다른 칸과 비교'); await sleep(300); for (const key of ['ArrowDown', 'ArrowLeft']) await press(key); await press('Enter'); await settled(); await summary.getByText('−517.4').waitFor({ timeout: 10_000 }); check('비교할 칸을 키보드로 더함', (await flat(summary)).includes('−304.4') && (await flat(summary)).includes('−517.4') && await now() !== '', `${(await flat(summary)).slice(0, 80)} / ${await now()}`)
    await go('현장 대조'); await sleep(400); await look('현장 대조'); await go('예제 현장 기록 사용하기'); await page.getByLabel('위성 입사각').waitFor(); await reach('대조하기'); await press('Enter'); await h.button('CSV로 내보내기').waitFor({ timeout: 30_000 }); await sleep(400); check('현장 대조를 키보드로 마침', (await flat(summary)).includes('1.29') && await now() !== '', `${(await flat(summary)).slice(0, 60)} / ${await now()}`)
    await go('비탈면'); await sleep(400); await look('비탈면'); await go('구역'); await sleep(400); await look('구역'); await go('기록'); await sleep(400); await look('기록'); await go(/^현장 대조 12|^현장 대조 \d+\./); await h.button('CSV로 내보내기').waitFor({ timeout: 15_000 }); check('기록에서 결과를 다시 엶', (await flat(summary)).includes('1.29'), await now())
    await go('지도'); await sleep(300); await go('표로 보기'); await page.locator('.cells').waitFor(); await sleep(300); await look('표'); await reach('속도 표')
    const row = () => page.evaluate(() => { const box = document.activeElement, on = document.getElementById(box.getAttribute('aria-activedescendant')), r = on?.getBoundingClientRect(), b = box.getBoundingClientRect(); return { name: on?.querySelector('th').innerText, seen: !!r && r.top >= b.top && r.bottom <= b.bottom + 0.5, total: Number(box.querySelector('table').ariaRowCount) - 1 } }), passed = []
    const move = async (key) => { await press(key); await sleep(200) }; await move('Home'); for (let i = 0; i < 8; i++) { const at = await row(); passed.push({ ...at, card: (await flat(summary.locator('h2'))).startsWith(at.name) }); await move('ArrowDown') }
    const names = new Set(passed.map(({ name }) => name)); for (let i = 0; i < 8 && (await row()).name !== '1행 2열'; i++) await move('ArrowUp')
    check('표의 줄을 키보드로 고름', names.size === 8 && passed.every(({ seen, total, card }) => seen && card && total === 8) && (await flat(summary.locator('h2'))).startsWith('1행 2열') && await now() === '속도 표', `${[...names].join(', ')} / ${await flat(summary.locator('h2'))}`); await go('지도로 보기', 'Shift+Tab')
  })
  await step('찾기와 설정', async () => {
    await reach('검색'); await press('Control+k'); await sleep(300); await look('검색'); if (!await page.locator('dialog.command[open]').count()) await press('Control+k'); await page.keyboard.type('0 3'); await page.getByRole('option', { name: /0행 3열로 가기/ }).waitFor(); await press('Enter'); await settled(); check('Ctrl+K로 칸을 찾아감', (await flat(summary.locator('h2'))).startsWith('0행 3열') && await now() !== '', await now())
    await reach('설정'); await press('Control+k'); await sleep(300); await press('Escape'); await sleep(250); check('검색을 닫으면 앞의 초점으로 돌아옴', await now() === '설정', await now()); await press('Enter'); await page.getByRole('heading', { name: '설정', level: 1 }).waitFor(); await look('설정')
    await reach('자동'); await press('ArrowRight'); await sleep(300); const theme = await page.evaluate(() => document.documentElement.dataset.theme); await press('ArrowRight'); await sleep(300); const dark = await page.evaluate(() => document.documentElement.dataset.theme); await press('ArrowRight'); await sleep(200); check('설정을 방향키로 바꿈', theme === 'light' && dark === 'dark' && await now() === '자동', `${theme}, ${dark}, ${await now()}`)
    await reach('메뉴 접기', 'Shift+Tab'); await press('Enter'); await sleep(400); const folded = await now(); await press('Enter'); await sleep(400); check('메뉴를 접었다 펼쳐도 초점이 남음', folded === '메뉴 펼치기' && await now() === '메뉴 접기', `${folded} → ${await now()}`)
    await go('위성자료'); await sleep(400); await look('위성자료'); await reach('검색'); await press('ArrowRight'); await sleep(400); await look('시계열 만들기'); await go('모든 지도'); await sleep(800); await look('모든 지도')
  })
  await step('대조군', async () => {
    await page.evaluate(() => { const e = document.querySelector('.fold-nav'); e.removeAttribute('aria-label'); e.removeAttribute('data-tip') }); check('이름을 지운 단추를 찾아냄 (대조군)', (await nameless()).bad.length === 1, (await nameless()).bad.join())
    await page.evaluate(() => document.querySelector('.fold-nav').setAttribute('style', 'outline:none!important;transition:none')); const { bad } = await rings(); check('초점 표시를 지운 단추를 찾아냄 (대조군)', bad.length === 1, bad.join(' / '))
    await page.evaluate(() => document.querySelector('.gallery h1, h1').setAttribute('style', 'color:#aaa')); check('흐린 글자를 찾아냄 (대조군)', (await faint()).found.length === 1, (await faint()).found.join())
  })
  for (const [theme, name] of [['light', '밝은 화면'], ['dark', '어두운 화면']]) { const all = seen.filter((item) => item.theme === theme), bad = [...new Set(all.flatMap(({ found }) => found))]; check(`${name}: 글자 대비 4.5 이상`, all.length === SCREENS.length && bad.length === 0, `화면 ${all.length}개, 글자 ${all.reduce((sum, { count }) => sum + count, 0)}곳 ${bad.slice(0, 8).join(' / ')}`) }
  check('화면 오류 없음', app.errors.length === 0, app.errors.join(' | ').slice(0, 300))
} finally { await app.close() }
await clean(data); finish()
