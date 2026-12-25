import { explain, place } from '../ui/src/engine/text.ts'
import places from '../ui/src/data/places.json' with { type: 'json' }
import { basename, join } from 'node:path'
import { check, clean, finish, folder, launch, plan, sleep } from './app.mjs'
import { discard, fresh, testInput } from './assemble.mjs'
import { engine } from './engine.mjs'
import { hands } from './hands.mjs'
import { inputs } from './inputs.mjs'
/** 눈에 보이는 것만 센다. 물러나는 움직임이 끝난 조각은 잠깐 더 남아 있어도 보이지 않는다. */
const showing = (found) => found.evaluateAll((all) => all.filter((e) => e.checkVisibility({ opacityProperty: true, visibilityProperty: true })).length)

plan([
  '일관성 조건 적용', '적용하는 동안 단추의 설명이 뜸 (대조군)', '포인터를 그대로 두어도, 끝나면 떠 있는 설명이 단추의 지금 상태를 말함', '단추를 누를 수 있게 되면 떠 있던 이유가 단추의 이름으로 바뀜', '실패한 조건의 칸에 이유를 붙임', '실패해도 지도에 적용된 조건을 함께 밝힘', '실패한 직후 스크롤하지 않아도 이유가 보임', '이유를 바로 알리는 영역에 넣음', '실패해도 칸 수와 고른 칸이 그대로', '조건 창을 닫았다 열어도 실패한 조건과 이유가 그대로',
  '마스크만 지우면 이유가 사라지고 이미 적용된 조건이라고만 말함', '같은 실패 조건으로 돌아오면 이유가 다시 보이고 다시 적용할 수 있음', '다시 적용해도 같은 이유로 실패를 알림',
  '맞는 마스크로 바꾸면 이유가 사라짐', '맞는 마스크의 결과', '성공한 뒤 이유가 남지 않음', '일관성 값만 바꾸면 앞 이유가 사라짐', '바꾼 값으로 실패해도 지도에 적용된 값을 밝힘', '되돌리기 단추가 지도의 조건을 넣음', '모든 조건을 비우면 이유가 사라짐', '조건을 풀면 원본 칸 수',
  '자료 열기: 다른 격자의 마스크를 거절', '자료 열기: 조건을 고치면 앞 이유가 사라지고 열림', '검색: 지도 밖의 칸은 나오지 않고 고쳐 적으면 나옴', '현장 기록: 경로를 지우면 이유도 읽는 표시도 남지 않음',
  '찾을 곳: 연 지도가 골라져 있음', '찾을 곳: 지도에서 서울 지점을 누르면 같은 도시가 선택됨', '찾을 곳: 지도에서 대전 지점을 누르면 같은 도시가 선택됨', '찾을 곳: 지도에서 끌면 네 변의 영역이 됨', '찾을 곳: 목록에서 도시를 고르면 지도에도 표시', '기간: 목록에서 고르면 날짜가 정해짐', '기간: 시작일을 고치면 직접 정한 것이 됨', '다른 화면에 갔다 와도 고른 조건이 남음', '처리 프로그램이 없으면 세 단추가 모두 이유를 말하고 막힘',
  '찾을 곳이 비면 켜기만 한다고 말함', '직접 적을 때 앞서 고른 영역에서 시작', '켜고 나면 다시 누르지 않아도 이어서 찾음', '흉내: 만든 검색 답을 실제 엔진이 다섯 가지로 짝지음 (대조군)', '흉내: 검색을 엔진과 네트워크로 보내지 않음', '흉내: 간섭쌍의 수가 엔진과 같음', '흉내: 짝지을 영상이 없는 것, 맞는 쌍이 없는 것, 끊긴 것을 서로 다르게 말함', '흉내: 짝이 없는 영상만 빈 표시로 그림', '화면 오류 없음'
])
/** 짝짓는 조건과, 엔진이 돌려줄 [짝지을 영상, 쌍이 있는 묶음, 짝 없는 영상]. */
const PAIRS = [['끊김', 'vv', 24, [6, 2, 1]], ['맞는 쌍 없음', 'vv', 6, [6, 0, 6]], ['모두 이어짐', 'vv', 365, [6, 1, 0]], ['하나뿐', 'hh', 24, [1, 0, 1]], ['영상 없음', 'hv', 24, [0, 0, 0]]]
const scenes = [[0, 'VV+VH'], [12, 'VV+VH'], [24, 'VV+VH'], [48, 'HH'], [96, 'VV+VH'], [108, 'VV+VH'], [200, 'VV+VH']].map(([days, polarization], i) => ({
  id: `흉내-${i}`, sceneName: `흉내-${i}`, product: 'sentinel1Slc', acquired: new Date(Date.UTC(2024, 0, 3 + days, 9)).toISOString(), relativeOrbit: 137, direction: 'ascending', polarization, beamMode: 'IW',
  footprintWkt: 'POLYGON((126 37, 129 37, 129 39, 126 39, 126 37))', temporalBaselineDays: days, perpendicularBaselineMetres: [0, 40, -30, 10, 60, 20, -50][i], baselineReference: '흉내-0'
}))
const provided = testInput('품질/flags.h5', '실측 대조/등간격.h5'), other = join(provided, '품질', 'flags.h5'), even = join(provided, '실측 대조', '등간격.h5')
const { work, folder: files } = inputs(), file = (name) => join(files, name)
const box = fresh('satsonar 조건 대조 '), direct = engine(join(box, 'w'))
const wide = { path: file('넓은 속도.h5') }, coherent = { ...wide, coherencePath: file('속도 일관성.h5'), coherenceThreshold: 0.6 }, both = { ...coherent, maskPath: file('속도 마스크.h5') }
const point = { row: 240, column: 330 }
const reports = []
for (const input of [wide, coherent, both]) reports.push(await direct.call('raster.velocity', { ...input, ...point }))
const [whole, some, few] = reports.map((report) => (report.noDataCells + report.filteredCells).toLocaleString('ko-KR'))
const refused = await direct.raw('raster.velocity', { ...coherent, maskPath: other })
const reason = refused.ok ? null : explain(refused.error)
const contrast = !refused.ok && refused.error.code === 'raster_mask_grid' && new Set([whole, some, few]).size === 3 &&
  reports.every((r, i) => r.hasMask === (i === 2) && r.coherenceThreshold === (i === 0 ? null : coherent.coherenceThreshold))
const planned = []; for (const [, channel, maxDays] of PAIRS) planned.push(await direct.call('catalog.plan', { scenes, criteria: { channel, maxDays, maxMetres: 150, requireOverlap: true } }))
await direct.close(); discard(box)
check('흉내: 만든 검색 답을 실제 엔진이 다섯 가지로 짝지음 (대조군)', planned.every(({ components, isolated }, i) => [components.flat().length, components.length - isolated.length, isolated.length].join() === PAIRS[i][3].join()), planned.map(({ pairs, components, isolated }) => `${pairs.length}쌍 ${components.length}묶음 ${isolated.length}개`).join(' / '))

const data = folder(), app = await launch({ data }), h = hands(app), { page, button, summary, controls, flat, step } = h
const input = (name) => page.getByLabel(name, { exact: true }), mask = input('마스크 파일'), coherence = input('일관성 파일'), threshold = page.getByLabel('이 값보다 낮은 칸 빼기')
const panel = page.getByRole('dialog', { name: '조건', exact: true }), line = controls.locator('.line', { hasText: '조건' }), error = panel.locator('em[role=alert], .trouble'), empty = () => controls.locator('.line', { hasText: '값 없는 칸' }).locator('b').innerText()
const applied = () => flat(line.locator('b'))
const rejects = () => page.evaluate(() => window.__maskRejects.size)
const maskAlert = panel.locator('.field', { has: mask }).locator('em[role=alert]')
const matchesThreshold = (text) => (text.match(/\d+[.,]\d+/g) ?? []).some(n => Number(n.replace(',', '.')) === coherent.coherenceThreshold)
async function holdsPoint(report) {
  const cell = report.point
  const shown = await flat(summary.locator('.reading strong'))
  const number = Number(shown.replace('−', '-').replaceAll(',', ''))
  return report.unit === 'mm/year' && cell?.status === 'numeric' && Number.isFinite(cell.millimetresPerYear) &&
    cell.row === point.row && cell.column === point.column && (await flat(summary.locator('h2'))).startsWith(place(point)) &&
    shown.trim().length > 0 && Math.sign(number) === Math.sign(cell.millimetresPerYear) &&
    Math.abs(number - cell.millimetresPerYear) <= 0.050001 && (await flat(summary.locator('.reading span'))) === 'mm/년'
}
const open = async () => { if (!await panel.isVisible()) { await line.click(); await mask.waitFor() } }
const counts = async (wanted) => { await page.waitForFunction((text) => [...document.querySelectorAll('.controls .line')].some((item) => item.innerText.includes('값 없는 칸') && item.innerText.split('\n').at(-1).trim() === text), wanted, { timeout: 20_000 }); await sleep(400) }
const apply = async () => { await button('적용하기').click(); await sleep(150) }, fail = async () => { await error.first().waitFor({ timeout: 15_000 }); await sleep(400); return flat(panel) }
const cdp = await page.context().newCDPSession(page)
const alerts = async () => (await cdp.send('Accessibility.getFullAXTree')).nodes.filter((n) => !n.ignored && n.role?.value === 'alert').length
const same = () => button('적용하기').evaluate((b) => b.getAttribute('aria-disabled') === 'true' &&
  b.getAttribute('aria-busy') !== 'true' && !!b.dataset.tip?.trim())
async function retired(nodes) {
  const inactive = await nodes.evaluateAll((items) => items.every((node) => {
    if (node.checkVisibility({ opacityProperty: true, visibilityProperty: true }) || node.contains(document.activeElement)) return false
    const r = node.getBoundingClientRect()
    return !node.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)) &&
      (!!node.closest('[inert]') || node.getClientRects().length === 0)
  }))
  if (!inactive || await alerts() !== 0) return false
  await nodes.first().waitFor({ state: 'detached', timeout: 15000 })
  return await nodes.count() === 0
}
const matchesFile = async (input, path) => basename(await input.inputValue()) === basename(path) && await input.getAttribute('data-tip') === path
const quiet = () => retired(error.or(panel.locator('p.note')).or(button('되돌리기', panel)))
async function currentCondition() {
  const applied = await flat(line.locator('b'))
  return applied.length > 0 && await showing(panel.locator('p.note')) === 1 &&
    (await flat(panel.locator('p.note'))).includes(applied)
}
try {
  await h.ready(); await page.waitForFunction(() => !document.querySelector('.item[aria-disabled]'), null, { timeout: 30_000 }); await app.view(1343, 795)
  await step('속도 지도 조건', async () => {
    await page.evaluate(() => {
      window.__maskRejects = new Set()
      window.chrome.webview.addEventListener('message', ({ data }) => {
        if (data[0] !== 'L' || !data.includes('"raster_mask_grid"')) return
        const reply = JSON.parse(data.slice(data.indexOf('\t') + 1))
        if (reply.ok === false && reply.error.code === 'raster_mask_grid') window.__maskRejects.add(reply.id)
      })
    })
    await h.drop(wide.path); await h.settled(); await h.cell(point.row, point.column)
    const unfiltered = await applied()
    await open(); await coherence.fill(coherent.coherencePath); await threshold.fill('0.6')
    await page.evaluate(() => { const tip = document.querySelector('.tip'); window.__tips = []; new MutationObserver(() => window.__tips.push(tip.textContent)).observe(tip, { childList: true, characterData: true, subtree: true }) })
    await apply(); await counts(some)
    const active = await applied(), value = await flat(summary.locator('.reading'))
    check('일관성 조건 적용', contrast && await empty() === some && active !== unfiltered && matchesThreshold(active) &&
      await holdsPoint(reports[1]) && await quiet(), `${await empty()} ${active}`)
    const floating = () => page.evaluate(() => document.querySelector('.tip:popover-open')?.textContent ?? null), state = await button('적용하기').getAttribute('data-tip'), after = await floating(), tips = await page.evaluate(() => window.__tips)
    check('적용하는 동안 단추의 설명이 뜸 (대조군)', tips.some((text) => text && text !== state), tips.join(' / ')); check('포인터를 그대로 두어도, 끝나면 떠 있는 설명이 단추의 지금 상태를 말함', !!state && after === state, `설명 ${after}, 단추 ${state}`)
    await page.mouse.move(2, 2); await threshold.focus(); await button('적용하기').hover(); await sleep(300); const before = await floating(); await page.keyboard.type('5'); await sleep(300); const left = await floating()
    check('단추를 누를 수 있게 되면 떠 있던 이유가 단추의 이름으로 바뀜', !!before && await button('적용하기').getAttribute('aria-disabled') === null && before !== left && !!left && left === await button('적용하기').getAttribute('aria-label'), `${before} → ${left}`); await threshold.fill('0.6'); await page.mouse.move(2, 2); await sleep(300)
    await mask.fill(other); await apply(); let text = await fail(); await app.shot('조건-실패')
    const why = await flat(maskAlert)
    check('실패한 조건의 칸에 이유를 붙임', contrast && await rejects() === 1 && await showing(maskAlert) === 1 && !!why.trim() && await matchesFile(mask, other) && h.plain(text), text)
    check('실패해도 지도에 적용된 조건을 함께 밝힘', await currentCondition() && await empty() === some && await applied() === active, await flat(line))
    const seen = await error.first().evaluate((note) => { const a = note.getBoundingClientRect(), b = note.closest('.popover').getBoundingClientRect(); return [a.top - Math.max(0, b.top), Math.min(innerHeight, b.bottom) - a.bottom] }); check('실패한 직후 스크롤하지 않아도 이유가 보임', seen.every((gap) => gap >= 0) && await error.first().evaluate((note) => { const r = note.getBoundingClientRect(); return note.contains(document.elementFromPoint(r.x + 6, r.y + r.height / 2)) }), `위 ${seen[0].toFixed(0)}, 아래 ${seen[1].toFixed(0)} 화소 안쪽`)
    check('이유를 바로 알리는 영역에 넣음', await error.first().getAttribute('role') === 'alert' && await alerts() === 1)
    check('실패해도 칸 수와 고른 칸이 그대로', await empty() === some && await holdsPoint(reports[1]) && await flat(summary.locator('.reading')) === value)
    await page.keyboard.press('Escape'); await panel.waitFor({ state: 'hidden' }); await sleep(300); await open(); check('조건 창을 닫았다 열어도 실패한 조건과 이유가 그대로', await showing(maskAlert) === 1 && await alerts() === 1 && await matchesFile(mask, other) && await flat(maskAlert) === why)
    await mask.fill(''); await sleep(400); await app.shot('조건-되돌림'); check('마스크만 지우면 이유가 사라지고 이미 적용된 조건이라고만 말함', await quiet() && await same())
    await mask.fill(other); await fail(); check('같은 실패 조건으로 돌아오면 이유가 다시 보이고 다시 적용할 수 있음', await button('적용하기').getAttribute('aria-disabled') === null)
    const prior = await rejects()
    await apply()
    await page.waitForFunction(n => window.__maskRejects.size > n, prior, { timeout: 15_000 })
    await fail()
    check('다시 적용해도 같은 이유로 실패를 알림', await rejects() === prior + 1 && await flat(maskAlert) === why &&
      await alerts() === 1 && await empty() === some && await applied() === active && await holdsPoint(reports[1]))
    await mask.fill(both.maskPath); await sleep(300); check('맞는 마스크로 바꾸면 이유가 사라짐', await quiet() && await button('적용하기').getAttribute('aria-disabled') === null)
    await apply(); await counts(few)
    const masked = await applied()
    check('맞는 마스크의 결과', await empty() === few && !!masked && masked !== active && masked !== unfiltered &&
      matchesThreshold(masked) && await matchesFile(mask, both.maskPath), few)
    check('성공한 뒤 이유가 남지 않음', await quiet() && await same())
    await mask.fill(other); await apply(); await fail(); await threshold.fill('0.5'); await sleep(300); check('일관성 값만 바꾸면 앞 이유가 사라짐', await quiet() && await empty() === few)
    await apply(); text = await fail(); check('바꾼 값으로 실패해도 지도에 적용된 값을 밝힘', await currentCondition() && await empty() === few && await applied() === masked && Number(await threshold.inputValue()) === 0.5, text)
    await button('되돌리기').click(); await sleep(300)
    const restored = { cleared: await quiet(), mask: await matchesFile(mask, both.maskPath), coherence: await matchesFile(coherence, both.coherencePath), threshold: await threshold.inputValue() === '0.6', applied: await same() }
    check('되돌리기 단추가 지도의 조건을 넣음', Object.values(restored).every(Boolean), JSON.stringify(restored))
    await mask.fill(other); await apply(); await fail(); await mask.fill(''); await coherence.fill(''); await sleep(300); check('모든 조건을 비우면 이유가 사라짐', await quiet())
    await apply(); await counts(whole); check('조건을 풀면 원본 칸 수', await empty() === whole && await applied() === unfiltered && !(await mask.inputValue()) && !(await coherence.inputValue()), whole); await page.keyboard.press('Escape')
  })
  await step('자료를 열 때', async () => {
    await h.drop(even); await button('지도 열기').waitFor({ timeout: 15_000 }); await h.quality(); await input('마스크 파일 (있으면)').fill(other); await page.keyboard.press('Escape'); await button('지도 열기').click(); const wrong = page.locator('.ask .trouble'); await wrong.waitFor({ timeout: 15_000 }); const text = await flat(wrong); await app.shot('자료-마스크-거절'); check('자료 열기: 다른 격자의 마스크를 거절', await showing(wrong) === 1 && await alerts() === 1 && !!reason?.title.trim() && text.includes(reason.title) && !!reason.action.trim() && text.includes(reason.action) && h.plain(text), text)
    await h.quality(); await input('마스크 파일 (있으면)').fill(''); await page.keyboard.press('Escape'); await sleep(300); const gone = await retired(wrong); await button('지도 열기').click(); await h.settled(); check('자료 열기: 조건을 고치면 앞 이유가 사라지고 열림', [gone, (await flat(page.locator('.name'))).startsWith('등간격')].every(Boolean), `이유 ${gone ? '사라짐' : '남음'}`)
    await page.keyboard.press('Control+k'); await page.keyboard.type('99 99'); await sleep(200); const none = await page.getByRole('option').filter({ hasText: '로 가기' }).count() === 0; await page.getByRole('combobox', { name: '지도, 화면, 칸 찾기' }).fill('2 3'); await sleep(200); check('검색: 지도 밖의 칸은 나오지 않고 고쳐 적으면 나옴', none && await page.getByRole('option', { name: /2행 3열로 가기/ }).count() === 1); await page.keyboard.press('Escape')
    await h.nav('현장 대조'); const record = input('현장 기록 (CSV, Excel)'); await record.fill(file('날짜 없는 기록.csv')); await summary.locator('.trouble').waitFor({ timeout: 15_000 }); await record.fill(join(provided, '품질', '없는 기록.csv')); await sleep(40); await record.fill(''); await sleep(900)
    check('현장 기록: 경로를 지우면 이유도 읽는 표시도 남지 않음', await summary.locator('.trouble, progress').count() === 0)
  })
  const picked = () => input('찾을 곳'), choice = (field) => field.evaluate((e) => e.selectedOptions[0].textContent)
  await step('찾을 곳과 기간', async () => {
    await h.nav('위성자료'); const chart = page.locator('.chart'); await chart.waitFor(); const own = [await choice(picked()), await picked().inputValue()]; check('찾을 곳: 연 지도가 골라져 있음', own[1].split(',').length === 4 && own[0].length > 0, own.join(' '))
    for (const target of ['서울', '대전']) {
      const source = places.cities.find(c => c.name === target)
      const point = await chart.evaluate((map, city) => {
        const lines = [...map.querySelectorAll('.ground g')].map(group => {
          const line = group.querySelector('line')
          const degrees = parseFloat(group.querySelector('text')?.textContent)
          if (!line || !Number.isFinite(degrees)) return null
          const r = line.getBoundingClientRect()
          return { degrees, vertical: r.width < r.height, x: r.x + r.width / 2, y: r.y + r.height / 2 }
        }).filter(Boolean)
        const project = (degrees, vertical, axis) => {
          const marks = lines.filter(m => m.vertical === vertical).sort((a, b) => a.degrees - b.degrees)
          if (marks.length < 2) throw Error('MISSING_CHART_TICKS')
          const a = marks[0], b = marks.at(-1)
          return a[axis] + (degrees - a.degrees) * (b[axis] - a[axis]) / (b.degrees - a.degrees)
        }
        const x = project(city.x, true, 'x'), y = project(city.y, false, 'y')
        const dots = [...map.querySelectorAll('.ground circle')].map(c => c.getBoundingClientRect()).map(r => ({ x: r.x + r.width / 2, y: r.y + r.height / 2 }))
        const hits = dots.filter(c => Math.hypot(c.x - x, c.y - y) <= 1)
        if (hits.length !== 1) throw Error(`CITY_DOT_MISMATCH ${city.name} ${hits.length}`)
        return hits[0]
      }, source)
      const expected = [source.x, source.y].map(n => n.toFixed(2)).join(', ')
      await page.mouse.click(point.x, point.y)
      await sleep(300)
      const pressed = await choice(picked()), value = await picked().inputValue()
      const pin = await page.locator('.pin-here.shown:not(.quiet) b').innerText()
      check(`찾을 곳: 지도에서 ${target} 지점을 누르면 같은 도시가 선택됨`, pressed === target && value === expected && pin === target, `${pressed} ${value} ${pin}`)
    }
    const box = await chart.boundingBox(), [x, y] = [box.x + box.width / 2, box.y + box.height / 2]; await page.mouse.move(x - 60, y - 40); await page.mouse.down(); await page.mouse.move(x + 60, y + 40, { steps: 6 }); await page.mouse.up(); await sleep(300); const area = (await choice(picked())).split(',').map(Number); check('찾을 곳: 지도에서 끌면 네 변의 영역이 됨', area.length === 4 && area[0] < area[2] && area[1] < area[3] && await chart.locator('rect.on').count() === 1, area.join())
    await picked().selectOption({ label: '부산' }); await sleep(400); check('찾을 곳: 목록에서 도시를 고르면 지도에도 표시', await page.locator('.pin-here.shown:not(.quiet) b').innerText() === '부산'); await app.shot('위성자료-고르기')
    const period = input('기간'); await period.selectOption({ label: '최근 3개월' }); const [start, end] = (await period.inputValue()).split('/'); check('기간: 목록에서 고르면 날짜가 정해짐', /^\d{4}-\d\d-\d\d$/.test(start) && Date.parse(end) - Date.parse(start) > 88 * 864e5 && Date.parse(end) - Date.parse(start) < 93 * 864e5, `${start} ${end}`)
    await period.selectOption({ label: '날짜로 정하기' }); await input('시작일').waitFor(); const same = await input('시작일').inputValue(); await input('시작일').fill('2024-01-01'); await sleep(200); check('기간: 시작일을 고치면 직접 정한 것이 됨', same === start && await choice(period) === '날짜로 정하기' && await input('시작일').inputValue() === '2024-01-01', same)
    await h.nav('설정'); await h.nav('위성자료'); await chart.waitFor(); check('다른 화면에 갔다 와도 고른 조건이 남음', await choice(picked()) === '부산' && await input('시작일').inputValue() === '2024-01-01', await choice(picked())); await picked().selectOption(own[1])
    await h.radio('시계열 만들기').click(); const tiles = page.locator('.sources button'); await tiles.first().waitFor(); const says = await tiles.evaluateAll((all) => all.map((e) => [e.getAttribute('aria-disabled'), e.dataset.tip])); check('처리 프로그램이 없으면 세 단추가 모두 이유를 말하고 막힘', says.length === 3 && says.every(([off, why]) => off === 'true' && /설정/.test(why)), JSON.stringify(says)); await h.radio('찾기').click(); await chart.waitFor()
  })
  await step('간섭쌍', async () => {
    await h.nav('위성자료')
    await page.evaluate((scenes) => {
      const view = window.chrome.webview, send = view.postMessage.bind(view), parse = JSON.parse, made = {}; window.__leaked = []; window.__started = []
      view.postMessage = (message) => {
        if (message.includes('"engine.start"')) { message = message.replace('"offline":false', '"offline":true'); window.__started.push(message) }
        const at = message.indexOf('\t'), line = message[0] === 'L' && at > 0 ? parse(message.slice(at + 1)) : null
        if (line && ['catalog.search', 'catalog.stack'].includes(line.method)) { made[line.id] = { scenes: line.method === 'catalog.search' ? scenes.map((item) => ({ ...item, temporalBaselineDays: null, perpendicularBaselineMetres: null, baselineReference: null })) : scenes, excluded: [], limited: false, providerCount: scenes.length }; message = message.slice(0, at + 1) + JSON.stringify({ ...line, method: 'system.limits', params: {} }) }
        if (/"catalog\.(search|stack)"/.test(message)) window.__leaked.push(message)
        send(message)
      }
      JSON.parse = (...all) => { const value = parse(...all); if (value?.result?.methods && value.result.offline) value.result.offline = false; if (value?.id in made) value.result = made[value.id]; return value }
    }, scenes)
    await picked().selectOption({ label: '직접 적기' }); const place = input('경도, 위도'); await place.waitFor(); const filled = await place.inputValue(); await place.fill(''); check('찾을 곳이 비면 켜기만 한다고 말함', await button('온라인 검색 켜기').isVisible()); check('직접 적을 때 앞서 고른 영역에서 시작', filled.split(',').map(Number).filter(Number.isFinite).length === 4, filled)
    await place.fill('127.02, 37.51'); await button('온라인으로 검색하기').click(); await page.locator('.found tbody button').first().click({ timeout: 25_000 }); check('켜고 나면 다시 누르지 않아도 이어서 찾음', await button('검색하기').isVisible()); await button('짝 찾기').click()
    const card = page.locator('.card', { has: page.getByRole('heading', { name: '간섭쌍', exact: true }) }), said = []; await card.locator('.reading').waitFor({ timeout: 10_000 })
    for (const [name, channel, days] of PAIRS) { await card.getByLabel('편파').selectOption(channel); await card.getByLabel('최대 날짜 차이').selectOption(String(days)); await sleep(700); said.push({ big: await flat(card.locator('.big')), text: await flat(card.locator('.reading > p').last()), hollow: await card.locator('circle.unused').count() }); await app.shot(`간섭쌍-${name}`) }
    const [broken, apart, whole, single, none] = said.map(({ text }) => text), all = said.map(({ big, text }) => `${big}: ${text}`).join(' / '), { leaked, started } = await page.evaluate(() => ({ leaked: window.__leaked.length, started: window.__started }))
    check('흉내: 검색을 엔진과 네트워크로 보내지 않음', leaked === 0 && started.length === 1 && started[0].includes('"offline":true'), `샌 요청 ${leaked}개`)
    check('흉내: 간섭쌍의 수가 엔진과 같음', said.every(({ big }, i) => PAIRS[i][3][0] === 0 ? !/\d/.test(big) : parseInt(big, 10) === planned[i].pairs.length), all)
    check('흉내: 짝지을 영상이 없는 것, 맞는 쌍이 없는 것, 끊긴 것을 서로 다르게 말함', new Set([broken, apart, whole, single, none].map((text) => text.split('.')[0])).size === 5 && /끊|시계열이 되지/.test(broken) && [apart, single, none].every((text) => !/끊|묶음/.test(text)) && none.includes('7개'), all)
    check('흉내: 짝이 없는 영상만 빈 표시로 그림', said.every(({ hollow }, i) => hollow === scenes.length - new Set(planned[i].pairs.flatMap((pair) => [pair.referenceId, pair.secondaryId])).size), said.map(({ hollow }) => hollow).join())
  })
  check('화면 오류 없음', app.errors.length === 0, app.errors.join(' | ').slice(0, 300))
} finally { await app.close() }
await clean(data); await sleep(300); discard(work); finish()
