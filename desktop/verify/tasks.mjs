// 표가 고른 칸을 따라가는지, 창 크기의 경계에서 화면이 갑자기 달라지지 않는지, 찾기가 일을 가려내는지, 계산에 쓴 날과 기록의 조건이 화면에 보이는지 본다.
import { randomUUID } from 'node:crypto'
import { join } from 'node:path'
import { check, clean, finish, folder, launch, plan, sleep } from './app.mjs'
import { engine } from './engine.mjs'
import { hands } from './hands.mjs'
import { discard, fresh } from './assemble.mjs'
import { inputs } from './inputs.mjs'

const LAST = [19, 19], GAP = [3, 4]
/** 찾는 말과 나와야 하는 일. 앞의 것이 먼저 나와야 한다. */
const WORDS = [['현장 대조', ['현장 대조']], ['침하판', ['침하판 자리', '현장 대조']], ['SKATER', ['구역']], ['los', ['측정 방향']], ['기준점', ['기준점']], ['사면', ['비탈면']], ['RMSE', ['직선과의 차이', '현장 대조']], ['분해', ['측정 방향']]]
plan([
  '표: 두 순서 모두 고른 줄이 보임', '표: 줄의 높이와 칸의 폭이 고름', '표: 지도를 키우는 단추가 표에는 없음', '표: 지도로 돌아와도 배율이 그대로이고 고른 칸이 보임', '표: 창을 줄여도 고른 줄이 보임', '표: 표가 열린 동안 지도가 비치거나 초점을 받지 않음', '표: 기준점을 고르면 지도로 돌아옴', '긴 표: 고른 줄, 처음과 끝이 모두 나옴', '비탈면: 높이를 모르면 위아래를 단정하지 않음', '비탈면: A가 더 낮으면 높이 차이를 알림', '비탈면: 서로 바꾸면 A와 B가 바뀌고 알림이 사라짐',
  '폭: 1000보다 넓은 창에서 지도의 자리가 1000일 때보다 좁아지지 않음', '폭: 메뉴의 이름이 펼쳐지는 곳을 빼면 1픽셀에 2픽셀 넘게 달라지지 않음', '폭: 값과 그래프가 모든 폭에서 보임', '높이: 넓게 보기에서 그래프가 사라지지 않고 조금씩 달라짐', '높이: 그래프가 카드 밖으로 나가지 않음', '높이: 그래프가 아래에 놓이는 지도도 넓게 보기의 641, 640, 639에서 값과 그래프가 모두 보임', '높이: 그래프가 아래에 놓이는 지도도 701, 700, 699에서 값과 그래프가 모두 보임',
  ...WORDS.map(([word]) => `찾기: ${word}`), '찾기: 없는 말에는 없다고 말함', '찾기: 다시 열면 빈칸에서 시작함', '찾기: 기준점을 고르면 기준 창이 열림', '찾기: 넓게 보기에서도 기준 창이 열림', '찾기: 침하판의 두 일이 서로 다른 화면을 엶', '찾기: 첫 화면에서 고르면 마지막에 연 지도에서 그 일을 엶',
  '쓴 날: 연간 속도', '쓴 날: 기간 변화', '쓴 날: 끝 날이 비면 0일과 까닭', '쓴 날: 화면의 표가 엔진의 답과 같음', '기록: 조건이 다른 두 지도의 이름이 다름', '기록: 뺀 날이 다른 두 지도의 이름이 다름', '기록: 하나뿐인 이름에는 덧붙이지 않음', '기록: 누르면 그 조건으로 열림', '기록: 기준점과 다른 저장 지점 및 값 복원', '화면 오류 없음'
])
const { work, folder: files } = inputs(), file = join(files, '작은 시계열.h5'), data = folder(), app = await launch({ data }), h = hands(app), { page, button, radio, nav, summary, flat, step } = h
const wait = () => sleep(700)
const table = () => page.evaluate(() => {
  const box = document.querySelector('.cells .scroll'), on = box.querySelector('tr[aria-selected=true]'), b = box.getBoundingClientRect(), r = on?.getBoundingClientRect(), all = [...box.querySelectorAll('tbody tr')], head = box.querySelector('thead').getBoundingClientRect(), at = (e) => e.querySelector('th').innerText
  return { chosen: on && at(on), seen: !!r && r.top >= head.bottom - 0.5 && r.bottom <= b.bottom + 0.5, active: box.getAttribute('aria-activedescendant') === on?.id, first: at(all[0]), last: at(all.at(-1)), total: Number(box.querySelector('table').ariaRowCount) - 1, pitch: [...new Set(all.map((e) => Math.round(e.getBoundingClientRect().height)))], columns: [...box.querySelectorAll('thead th')].map((e) => Math.round(e.getBoundingClientRect().width)).join() }
})
const ruler = () => page.locator('.ruler i').evaluate((e) => `${Math.round(e.getBoundingClientRect().width)} ${e.nextElementSibling.textContent}`)
/** 고른 칸의 고리가 지도에서 가려지지 않은 자리에 그려졌는지. */
const ringed = () => page.evaluate(() => { const r = document.querySelector('.map-canvas').getBoundingClientRect(), [x, y] = window.__ring, at = document.elementFromPoint(r.left + x, r.top + y); return at?.tagName === 'CANVAS' && !!at.closest('.map-canvas') })
const find = async (word) => { await page.keyboard.press('Control+k'); await page.keyboard.type(word); await sleep(500); return page.getByRole('option').locator('strong').allInnerTexts() }
const shut = async () => { await page.keyboard.press('Escape'); await sleep(260) }
const opened = () => page.locator('.popover:popover-open').evaluateAll((all) => all.map((e) => e.getAttribute('aria-label')).join())
const days = async () => {
  const line = summary.locator('.line').filter({ has: page.locator('b').filter({ hasText: /\d+\s*일.*\d+\s*일/ }) })
  await line.waitFor()
  const says = await line.locator('b').innerText(), counts = Array.from(says.matchAll(/([\d,]+)\s*일/g), m => Number(m[1].replaceAll(',', '')))
  await line.click()
  const table = page.locator('.popover:popover-open tbody')
  await table.waitFor()
  const rows = await table.locator('tr').evaluateAll(all => all.map(row => ({
    date: row.cells[0].innerText, value: row.cells[1].innerText, role: row.cells[2].innerText, used: !row.classList.contains('unused')
  })))
  await shut()
  return { says, rows, counts }
}
const dayCounts = (view, total, used) => view.counts.join() === [total, used].join() &&
  view.rows.length === total && view.rows.filter(row => row.used).length === used &&
  view.rows.every(row => row.role.trim() && row.value.trim() && row.date.trim())
const agrees = (row, day) => {
  if (row.date !== day.date || row.used !== day.used || !row.role.trim()) return false
  if (day.millimetres === null) return !!row.value.trim() && !/[0-9]/.test(row.value)
  const n = Number(row.value.replace('−', '-').replaceAll(',', ''))
  return Number.isFinite(n) && Math.abs(n - day.millimetres) <= 0.050001
}

try {
  await h.ready(); await page.waitForFunction(() => !document.querySelector('.item[aria-disabled]'), null, { timeout: 30_000 }); await app.view(1440, 900, 1)
  await page.evaluate(() => { const real = CanvasRenderingContext2D.prototype.roundRect; CanvasRenderingContext2D.prototype.roundRect = function (x, y, w, t, ...rest) { if (rest[0]?.length === 4) window.__ring = [x + w / 2, y + t / 2]; return real.call(this, x, y, w, t, ...rest) } })
  await step('그래프가 아래에 놓이는 지도', async () => {
    await button('가상 자료로 해 보기').click(); await h.settled(); await h.cell(1, 2)
    const read = () => page.evaluate(() => { const all = [...document.querySelectorAll('.series svg, .dock-plot svg')], g = all[0]?.getBoundingClientRect(), side = document.querySelector('.side'); side.scrollTop = 0; const rows = g ? Array.from({ length: 20 }, (_, i) => !!document.elementFromPoint(g.left + g.width / 2, g.top + (i + 0.5) * g.height / 20)?.closest('.series, .dock-plot')) : []; return { count: all.length, whole: rows.length > 0 && rows.every(Boolean), dock: !!all[0]?.closest('.dock-plot'), big: document.querySelector('.big')?.innerText.replace(/\s+/g, ' ') } })
    const pass = async (name, heights) => { const seen = []; for (const height of heights) { await app.view(1200, height, 1); await wait(); seen.push(await read()) } check(name, seen.every((one) => one.count === 1 && one.whole && one.big === seen[0].big) && seen.map(({ dock }) => dock).join() === 'true,true,false', heights.map((height, i) => `${height}: ${seen[i].dock ? '아래' : '카드'} ${seen[i].whole}`).join(', ')) }
    await pass('높이: 그래프가 아래에 놓이는 지도도 701, 700, 699에서 값과 그래프가 모두 보임', [701, 700, 699]); await page.keyboard.press('F9'); await wait(); await pass('높이: 그래프가 아래에 놓이는 지도도 넓게 보기의 641, 640, 639에서 값과 그래프가 모두 보임', [641, 640, 639]); await page.keyboard.press('F9'); await app.view(1440, 900, 1); await wait()
  })
  await h.openSeries(file); await h.cell(...LAST)
  await step('표', async () => {
    await button('크게').click(); await sleep(300); await button('크게').click(); await wait(); const before = await ruler(), tools = await page.locator('.zoom button').count()
    await button('표로 보기').click(); await wait(); const size = await table(); await radio('위치 순').click(); await wait(); const place = await table(), name = `${LAST[0]}행 ${LAST[1]}열`
    check('표: 두 순서 모두 고른 줄이 보임', [size, place].every((one) => one.seen && one.active && one.chosen === name && one.total === 400), JSON.stringify([size, place])); const widths = [size, place].map((one) => one.columns.split(',').map(Number)); check('표: 줄의 높이와 칸의 폭이 고름', size.pitch.join() === place.pitch.join() && size.pitch.length === 1 && widths[0].length === widths[1].length && widths[0].every((width, i) => Math.abs(width - widths[1][i]) <= 1), `${size.pitch} / ${size.columns} → ${place.columns}`)
    const left = await page.locator('.zoom button').evaluateAll((all) => all.map((e) => e.ariaLabel)), hidden = await page.evaluate(() => { const map = document.querySelector('.map-canvas'); return map.inert && getComputedStyle(map).visibility === 'hidden' })
    check('표: 지도를 키우는 단추가 표에는 없음', tools > left.length && !left.some((one) => ['크게', '작게', '화면에 맞추기'].includes(one)), left.join()); check('표: 표가 열린 동안 지도가 비치거나 초점을 받지 않음', hidden)
    await app.view(1100, 640, 1); await wait(); const small = await table(); check('표: 창을 줄여도 고른 줄이 보임', small.seen && small.chosen === name, JSON.stringify(small)); await app.view(1440, 900, 1); await wait(); await app.shot('일-표')
    await page.evaluate(() => { window.__ring = [-1, -1] }); await button('지도로 보기').click(); await wait(); const after = await ruler(); check('표: 지도로 돌아와도 배율이 그대로이고 고른 칸이 보임', after === before && await ringed(), `${before} → ${after}, 고리 ${await page.evaluate(() => window.__ring.map(Math.round).join())}`)
    await button('표로 보기').click(); await wait(); await h.controls.locator('.line', { hasText: '기준점' }).click(); await button('지도에서 기준점 고르기').click(); await wait(); const on = await page.evaluate(() => [!document.querySelector('.cells'), document.activeElement.matches('.map-canvas')]); check('표: 기준점을 고르면 지도로 돌아옴', on.every(Boolean), on.join()); await page.keyboard.press('Escape'); await sleep(300)
    await button('화면에 맞추기').click(); await wait()
  })
  await step('창의 크기', async () => {
    const read = () => page.evaluate(() => { const side = parseFloat(document.querySelector('.study').style.getPropertyValue('--side')), nav = document.querySelector('.nav').getBoundingClientRect().width, shown = document.querySelector('.series'), graph = shown?.querySelector('svg')?.getBoundingClientRect(), card = shown?.closest('.card, .dock, .period')?.getBoundingClientRect(); return { middle: innerWidth - nav - side, big: document.querySelector('.big')?.innerText.replace(/\s+/g, ' '), graph: graph ? Math.round(graph.height) : 0, out: !graph || graph.right > card.right + 0.5 || graph.left < card.left - 0.5 } })
    const widths = [1000, 1001, 1100, 1101, 1199, 1200, 1201, 1440], seen = []; for (const width of widths) { await app.view(width, 720, 1); await wait(); seen.push(await read()) }
    const says = widths.map((width, i) => `${width}: ${seen[i].middle}`).join(', '), jump = widths.flatMap((width, i) => i && width - widths[i - 1] === 1 && width !== 1200 ? [Math.abs(seen[i].middle - seen[i - 1].middle)] : [])
    check('폭: 1000보다 넓은 창에서 지도의 자리가 1000일 때보다 좁아지지 않음', seen.every(({ middle }) => middle >= seen[0].middle), says); check('폭: 메뉴의 이름이 펼쳐지는 곳을 빼면 1픽셀에 2픽셀 넘게 달라지지 않음', jump.length === 3 && jump.every((gap) => gap <= 2), jump.join())
    check('폭: 값과 그래프가 모든 폭에서 보임', seen.every(({ big, graph }) => big === seen[0].big && graph >= 80), seen.map(({ graph }) => graph).join()); const outs = seen.filter(({ out }) => out).length
    await app.view(1200, 720, 1); await wait(); await page.keyboard.press('F9'); await wait(); const heights = [641, 640, 639, 600], low = []; for (const height of heights) { await app.view(1200, height, 1); await wait(); low.push(await read()) } await app.shot('일-낮은 창')
    check('높이: 넓게 보기에서 그래프가 사라지지 않고 조금씩 달라짐', low.every(({ graph, big }) => graph >= 80 && big === seen[0].big) && Math.abs(low[0].graph - low[1].graph) <= 2 && Math.abs(low[1].graph - low[2].graph) <= 2, heights.map((height, i) => `${height}: ${low[i].graph}`).join(', '))
    await page.keyboard.press('F9'); await app.view(1100, 600, 1); await wait(); await button('고른 칸 닫기').click(); await wait(); const last = await read(); check('높이: 그래프가 카드 밖으로 나가지 않음', !outs && !last.out && low.every(({ out }) => !out), `${outs}, ${last.out}`); await app.view(1440, 900, 1); await wait()
  })
  await step('찾기', async () => {
    for (const [word, wanted] of WORDS) { const got = await find(word); await shut(); check(`찾기: ${word}`, wanted.every((name) => got.includes(name)) && got[0] === wanted[0], got.join(', ')) }
    const missing = await find('ㅁㄴㅇㄹ'), dialog = page.locator('dialog.command')
    check('찾기: 없는 말에는 없다고 말함', !missing.length && await page.getByRole('option').count() === 0 &&
      !!(await dialog.innerText()).trim(), await dialog.innerText())
    await page.keyboard.press('Escape'); await page.keyboard.press('Control+k'); await sleep(120)
    const box = page.getByRole('combobox', { name: '지도, 화면, 칸 찾기' }); check('찾기: 다시 열면 빈칸에서 시작함', await box.inputValue() === '', await box.inputValue()); await shut()
    await nav('비탈면'); await wait(); await find('기준점'); await page.keyboard.press('Enter'); await wait(); check('찾기: 기준점을 고르면 기준 창이 열림', await opened() === '기준', await opened()); await shut()
    await page.keyboard.press('F9'); await wait(); await find('기준점'); await page.keyboard.press('Enter'); await wait(); check('찾기: 넓게 보기에서도 기준 창이 열림', await opened() === '기준', await opened()); await shut()
    const go = async (name) => { await find('침하판'); await page.getByRole('option').filter({ has: page.getByText(name, { exact: true }) }).click(); await wait(); return summary.locator('h2').first().innerText() }, one = await go('침하판 자리'), two = await go('현장 대조'); check('찾기: 침하판의 두 일이 서로 다른 화면을 엶', one === '구역' && two === '현장 대조', `${one}, ${two}`)
    await nav('모든 지도'); await wait(); await find('비탈면'); await page.keyboard.press('Enter'); await h.settled(); await wait(); const where = [await page.locator('h1').innerText(), await summary.locator('h2').first().innerText()]; check('찾기: 첫 화면에서 고르면 마지막에 연 지도에서 그 일을 엶', where.join() === '작은 시계열,비탈면', where.join()); await nav('지도'); await wait()
  })
  const seen = {}
  await step('계산에 쓴 날', async () => {
    await h.cell(1, 2)
    const rate = seen.velocity = await days(), usedRole = rate.rows[0].role
    check('쓴 날: 연간 속도', dayCounts(rate, 6, 6) && rate.rows.every(row => row.role === usedRole), rate.says)
    await radio('기간 변화').click()
    await h.settled()
    const change = seen.change = await days()
    check('쓴 날: 기간 변화', dayCounts(change, 6, 2) && change.rows.every((row, i) =>
      row.used === (i === 0 || i === 5) && (row.role === usedRole) === row.used), JSON.stringify(change))
    const text = await h.cell(...GAP), none = seen.gap = await days()
    check('쓴 날: 끝 날이 비면 0일과 까닭', dayCounts(none, 6, 0) && !/\d/.test(none.rows[5].value) &&
      none.rows[0].role === none.rows[5].role && none.rows[5].role !== usedRole && none.rows[5].role !== change.rows[1].role &&
      text.includes(none.rows[5].date) && await summary.locator('.reading .big.void').isVisible(), JSON.stringify({ none, text }))
    await app.shot('일-쓴 날')

  })
  await step('기록', async () => {
    await radio('연간 속도').click(); await h.settled(); await h.save(); const reference = async () => { await h.controls.locator('.line', { hasText: '기준점' }).click(); await page.getByRole('button', { name: /^고른 칸 .*기준점으로$/ }).click(); await h.settled() }
    await h.cell(1, 2); await reference()
    const saved = await h.cell(...LAST)
    await h.save(); const names = async () => { await nav('기록'); await wait(); const rows = await page.locator('.records li button').evaluateAll((all) => all.map((e) => [...e.children].map((part) => part.innerText))); return rows }
    const two = (await names()).map((row) => row.slice(0, -1).join(' / ')); check('기록: 조건이 다른 두 지도의 이름이 다름', two.length === 2 && new Set(two).size === 2 && two.some((text) => /1행\s*2열/.test(text)) && two.some((text) => /기준/.test(text) && !/1행\s*2열/.test(text)), two.join(' | '))
    await nav('지도'); await wait(); await page.keyboard.press('Control+z'); await h.settled(); await page.locator('.day').nth(1).click({ force: true }); await h.settled(); await h.save(); const three = (await names()).map((row) => row.slice(0, -1).join(' / ')); check('기록: 뺀 날이 다른 두 지도의 이름이 다름', three.length === 3 && new Set(three).size === 3 && /제외|뺌|뺀/.test(three[0]), three.join(' | ')); await app.shot('일-기록')
    await nav('지도'); await wait(); await radio('기간 변화').click(); await h.settled(); await h.cell(1, 2); await h.save(); const all = await names(), alone = all.find(([name]) => name.startsWith('기간 변화')); check('기록: 하나뿐인 이름에는 덧붙이지 않음', alone?.length === 2, alone?.join(' / '))
    await page.locator('.records button', { hasText: /1행\s*2열/ }).click(); await h.settled(); await wait(); const now = await h.line('기준점'); check('기록: 누르면 그 조건으로 열림', now === '1행 2열' && await radio('연간 속도').getAttribute('aria-checked') === 'true', now)
    const point = await flat(summary.locator('h2').first()), restored = await flat(summary.locator('.reading'))
    check('기록: 기준점과 다른 저장 지점 및 값 복원', point.startsWith(`${LAST[0]}행 ${LAST[1]}열`) && saved.length > 0 && saved === restored, JSON.stringify({ point, saved, restored }))
  })
  await step('긴 표', async () => {
    await h.openSeries(join(files, '넓은 시계열.h5')); await h.cell(999, 999); await button('표로 보기').click(); const box = page.locator('.cells .scroll'); await box.waitFor({ timeout: 60_000 }); await wait(); const size = await table(); await radio('위치 순').click(); await wait(); const place = await table()
    const drag = async (end) => { await box.evaluate((e, end) => { e.scrollTop = end ? e.scrollHeight : 0 }, end); await wait(); return table() }, top = await drag(false), foot = await drag(true)
    check('긴 표: 고른 줄, 처음과 끝이 모두 나옴', [size, place].every((one) => one.seen && one.chosen === '999행 999열') && top.first === '0행 0열' && foot.last === '1023행 1535열', `${size.seen}, ${place.seen}, ${top.first}, ${foot.last}`)
  })
  await step('비탈면의 위아래', async () => {
    await button('지도로 보기').click(); await wait(); await h.cell(420, 780); await nav('비탈면'); await h.pick('B', [300, 300], async () => page.mouse.click(...await h.spot(300, 300, 1024, 1536))); await sleep(300)
    const picks = () => summary.locator('.pickers').evaluate((e) => e.innerText.replace(/\s+/g, ' ')), note = summary.locator('.note').filter({ has: page.getByRole('button', { name: '서로 바꾸기' }) }), before = await picks(); check('비탈면: 높이를 모르면 위아래를 단정하지 않음', await note.count() === 0 && /A.*420행 780열.*B.*300행 300열/.test(before), before)
    await button('입체로 보기').click(); await button('높이 파일 고르기').waitFor(); await h.dialog(() => button('높이 파일 고르기').click(), join(files, '높이.h5')); await button('북쪽을 위로').waitFor({ timeout: 30_000 }); await wait()
    const says = await flat(note); check('비탈면: A가 더 낮으면 높이 차이를 알림', /A.*B/.test(says) && /낮|아래/.test(says) && /\b260(?:\.0+)?\s*m\b/.test(says), says); await note.getByRole('button', { name: '서로 바꾸기' }).click(); await wait(); const after = await picks(); check('비탈면: 서로 바꾸면 A와 B가 바뀌고 알림이 사라짐', /A.*300행 300열.*B.*420행 780열/.test(after) && await note.count() === 0, after)
  })
  const box = fresh('satsonar 쓴 날 '), direct = engine(join(box, 'w')), key = { projectId: randomUUID(), datasetId: randomUUID() }
  try {
    await direct.call('project.create', { projectId: key.projectId, name: '쓴 날' }); await direct.call('dataset.attach', { ...key, expectedRevision: 1, input: { path: file } })
    const wrong = []; for (const [name, measure, [row, column]] of [['velocity', 'velocity', [1, 2]], ['change', 'change', [1, 2]], ['gap', 'change', GAP]]) {
      const { observations, usedCount } = await direct.call('analysis.reading', { ...key, point: { row, column }, period: { measure }, relativeTo: null }), mine = seen[name]
      if (!mine || !dayCounts(mine, observations.length, usedCount) || observations.some((day, i) => !agrees(mine.rows[i], day)))
        wrong.push(`${name} ${JSON.stringify(mine)} ≠ ${JSON.stringify(observations)}`)
    }
    check('쓴 날: 화면의 표가 엔진의 답과 같음', !wrong.length, wrong.join())
  } finally { await direct.close(); discard(box) }
  check('화면 오류 없음', app.errors.length === 0, app.errors.join(' / '))
} finally { await app.close(); await clean(data); discard(work) }
finish()
