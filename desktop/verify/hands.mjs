// 새 화면을 사람이 쓰는 순서대로 다루는 손. 화면에 있는 이름과 역할로만 찾는다.
import { answer } from './dialogs.mjs'
import { check, sleep } from './app.mjs'

export async function comparisonMetrics(summary) {
  const main = summary.locator('.reading .big')
  const value = (await main.locator('strong').innerText()).trim().replaceAll(',', '')
  const detail = await main.innerText()
  const days = (await summary.locator('.line b').allInnerTexts()).map(t => /^\s*([\d,]+)\s*일\s*$/.exec(t)?.[1]).filter(Boolean)
  return {
    rmse: /^\d+(?:\.\d+)?$/.test(value) && /\bmm\b/.test(detail) && /RMSE/i.test(detail) ? Number(value) : NaN,
    count: days.length === 1 ? Number(days[0].replaceAll(',', '')) : NaN
  }
}

export function hands(app) {
  const { page } = app
  const button = (name, scope = page) => scope.getByRole('button', { name, exact: true })
  const radio = (name) => page.getByRole('radio', { name, exact: true })
  const menu = page.getByRole('navigation', { name: '메뉴' })
  const nav = async (name) => {
    const target = button(name, menu)
    const matches = await target.evaluateAll((nodes) => nodes.filter((item) => item.isConnected).map((item) => {
      const tree = item.closest('.tree')
      const r = item.getBoundingClientRect()
      return {
        expanded: tree?.previousElementSibling?.getAttribute('aria-expanded'),
        retiring: tree?.matches('.leaving[inert]') === true,
        focused: item.contains(document.activeElement),
        hit: item.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))
      }
    }))
    if (matches.length > 1) {
      const active = matches.filter((m) => !m.retiring)
      if (active.length !== 1 || active[0].expanded !== 'true' ||
          matches.some((m) => m.retiring && (m.expanded !== 'false' || m.focused || m.hit)))
        throw Error('AMBIGUOUS_NAVIGATION ' + JSON.stringify(matches))
      const session = app.session ??= await page.context().newCDPSession(page)
      const { nodes } = await session.send('Accessibility.getFullAXTree')
      const children = new Map(nodes.map((n) => [n.nodeId, n]))
      const actions = (node) => !node ? 0 :
        Number(!node.ignored && node.role?.value === 'button' && node.name?.value === name) +
        (node.childIds ?? []).reduce((total, id) => total + actions(children.get(id)), 0)
      const count = nodes.filter((n) => n.role?.value === 'navigation' && !n.ignored)
        .reduce((total, node) => total + actions(node), 0)
      if (count !== 1) throw Error('AMBIGUOUS_ACCESSIBLE_ACTION ' + count)
      await page.waitForFunction(() => !document.querySelector('nav .tree.leaving[inert]'), null, { timeout: 5000 })
      console.log('NAV_TRANSITION', JSON.stringify({ matches, accessible: count, remaining: await target.count() }))
    }
    await target.click()
  }
  const summary = page.locator('.card.summary'), controls = page.locator('.card.controls')
  const flat = async (locator) => (await locator.innerText()).replace(/\s+/g, ' ').trim()
  const line = (name) => controls.locator('.line', { hasText: name }).locator('b').innerText()

  /** 파일을 창에 끌어 놓는다. 화면이 받는 drop부터 네이티브 창이 경로를 알아내는 것까지 실제로 지나간다. 마우스로 끄는 동작만 디버그 신호로 대신한다. */
  const drop = async (path) => {
    const session = app.session ??= await page.context().newCDPSession(page), { width, height } = await page.evaluate(() => ({ width: innerWidth, height: innerHeight }))
    for (const type of ['dragEnter', 'dragOver', 'drop']) await session.send('Input.dispatchDragEvent', { type, x: width / 3, y: height / 2, data: { items: [], files: [path], dragOperationsMask: 1 } })
  }
  /** 화면이 연 실제 Windows 창에 답한다. 경로를 주지 않으면 취소한다. */
  const dialog = async (act, path) => (await Promise.all([answer(app.pid, path), act()]))[0]
  /** 지도 전체를 읽을 때까지 기다린다. 표시가 잠깐 비는 틈을 끝난 것으로 여기지 않는다. */
  const settled = async (timeout = 90_000) => {
    await page.locator('.map-canvas').waitFor({ timeout })
    for (let since = Date.now(), quiet = 0; quiet < 5;) {
      if (Date.now() - since > timeout) throw new Error('지도를 다 읽지 못했습니다.')
      const busy = await page.evaluate(() => !!document.querySelector('.name .busy') || !!document.querySelector('.unknown') || !!document.querySelector('.reading.stale, .big[aria-busy]') || 'morph' in document.documentElement.dataset)
      quiet = busy ? 0 : quiet + 1; await sleep(100)
    }
  }
  /** 배치가 바뀌는 움직임이 끝날 때까지 기다린다. */
  const still = () => page.waitForFunction(() => !('morph' in document.documentElement.dataset), null, { timeout: 5_000 })
  const openSeries = async (path, before) => {
    await drop(path); const go = button('지도 열기'); await go.waitFor({ timeout: 20_000 }); if (before) await before()
    await go.click(); await settled()
  }
  /** 검색으로 칸을 찾아간다. 지도에서 칸을 누르는 것과 같은 일을 한다. */
  const cell = async (row, column) => {
    await page.keyboard.press('Control+k'); await page.keyboard.type(`${row} ${column}`); await page.getByRole('option', { name: new RegExp(`^${row}행 ${column}열로 가기`) }).waitFor(); await page.keyboard.press('Enter')
    await summary.locator('h2', { hasText: new RegExp(`^${row}행 ${column}열`) }).waitFor({ timeout: 10_000 }); await settled(); await sleep(150)
    return flat(summary.locator('.reading'))
  }
  /** 몇 칸뿐인 지도에서 칸 한가운데의 화면 자리. 오른쪽과 아래에 놓인 것을 뺀 자리에 맞춰 놓는 지도의 규칙으로 구한다. */
  const spot = async (row, column, rows, columns, aspect = 1) => {
    const { x, y, width, height, side, rise, card } = await page.evaluate(() => {
      const study = document.querySelector('.study'), { x, y, width, height } = document.querySelector('.map-canvas').getBoundingClientRect(), length = (name) => parseFloat(study.style.getPropertyValue(name))
      return { x, y, width, height, side: length('--side'), rise: length('--rise'), card: study.matches('.merged') ? document.querySelector('.side > div').getBoundingClientRect().height : 0 }
    })
    const room = (right, top) => { const w = width - 46 - right, h = height - top - 22 - rise - (rise ? 64 : 56); return { top: top + 22, w, h, k: Math.min(w / columns, h / (rows * aspect), Math.min(260, Math.max(148, Math.min(w, h) / 2)) / Math.max(1, aspect)) } }
    let at = room(side + 20, 52)
    if (card > 0 && card < 280) { const under = room(28, card + 8); if (under.k > at.k * 1.02) at = under }
    return [x + 46 + (at.w - columns * at.k) / 2 + (column + 0.5) * at.k, y + at.top + (at.h - rows * aspect * at.k) / 2 + (row + 0.5) * aspect * at.k]
  }
  /** 지도에서 그 자리를 고르게 한다. 앞의 것을 골라 이미 묻고 있으면 단추를 다시 누르지 않는다. press를 주면 그것으로 누른다. */
  const pick = async (name, at, press = async () => page.mouse.click(...await spot(...at, 2, 4))) => {
    const bar = page.locator('.picking-bar'), asked = await bar.count() ? await bar.innerText() : ''
    if (!asked.includes(`${name}를`)) await page.getByRole('button', { name: new RegExp(`^(위쪽 |아래쪽 )?${name} `) }).click()
    await bar.waitFor(); const before = await bar.innerText(); await press(...at); await page.waitForFunction((before) => document.querySelector('.picking-bar')?.innerText !== before, before, { timeout: 10_000 })
  }
  /** 자료를 열기 전의 조건 조건을 편다. */
  const quality = async () => { if (!await page.getByRole('dialog', { name: '열 조건' }).isVisible()) await page.locator('.ask .line', { hasText: '조건' }).click(); await page.getByLabel('마스크 파일 (있으면)', { exact: true }).waitFor() }
  const save = async () => { await button('지도 저장').click(); await page.locator('[aria-label=저장됨]').waitFor({ timeout: 60_000 }) }
  /** 저장 단추 자리의 목록에서 하나를 골라 실제 저장 창에 이름을 적는다. */
  const file = (name) => page.locator('.popover:popover-open .maps button', { hasText: name })
  const exported = async (name, path) => { if (!await file(name).isVisible()) await page.locator('.save button[aria-label=내보내기]').click(); await file(name).waitFor(); const title = await dialog(() => file(name).click(), path); await sleep(500); return title }
  /** 줄을 눌러 뜨는 작은 창의 글. 내용이 들어온 뒤에 읽고 닫는다. */
  const popup = async (trigger, name) => { await trigger.click(); const panel = page.getByRole('dialog', { name, exact: true }); await panel.locator(':scope > *').first().waitFor({ timeout: 10_000 }); await sleep(250); const text = await flat(panel); await page.keyboard.press('Escape'); await panel.waitFor({ state: 'hidden' }); return text }
  const step = async (name, run) => { try { await run() } catch (error) { check(name, false, String(error).split('\n').slice(0, 3).join(' ')); await app.shot(`실패-${name.replace(/[\\/:*?"<>|]/g, '')}`).catch(() => {}); await page.keyboard.press('Escape').catch(() => {}) } }
  /** 실패를 알리는 글. 영어 원문이나 이 PC의 전체 경로가 섞이면 안 된다. */
  const plain = (text) => !/[A-Za-z]:\\/.test(text) && !/[a-z]{3,} [a-z]{2,} [a-z]{3,}/i.test(text)
  const ready = () => page.locator('.app[data-ready], .welcome, .gallery').first().waitFor({ timeout: 30_000 })
  return { page, button, radio, nav, menu, summary, controls, flat, line, drop, dialog, settled, still, openSeries, cell, spot, pick, quality, save, file, exported, popup, step, plain, ready }
}
