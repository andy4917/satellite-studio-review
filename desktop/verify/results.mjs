// 구역, 침하판, 비탈면의 결과 카드가 지도와 엔진의 답과 어긋나지 않게 읽히는지, 다음에 누를 단추까지 스크롤 없이 보이는지 본다.
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { check, clean, finish, folder, launch, plan, sleep } from './app.mjs'
import { testInput } from './assemble.mjs'
import { audit } from './audit.mjs'
import { engine } from './engine.mjs'
import { hands } from './hands.mjs'

const VIEWS = [['1440×900', 1440, 900], ['1343×795', 1343, 795], ['1920×1080', 1920, 1080]]
const SLOPES = [['내려간 경우', [0, 3], [0, 0]], ['올라간 경우', [0, 0], [0, 3]], ['그대로인 경우', [0, 3], [1, 3]]]
/** 위치별 그래프는 큰 창에서는 처음부터, 작은 창에서는 고른 다음에 그려진다. */
const HOLLOW = [['1440×900', 1440, 900], ['1343×795', 1343, 795]]
plan([
  '구역이 쓴 칸과 지도에 값이 있는 칸이 실제로 다름 (대조군)', '구역: 지도에 값이 없는데 든 칸의 수와 까닭을 말함', '구역: 같은 칸을 쓰는 지도로 바꾸면 그 말이 없음', '구역: 지도에 값이 있는데 빠진 칸의 수와 까닭을 말함', '구역: 나눈 칸 수가 엔진과 같음',
  '고른 구역 수가 포인터 아래에서도 바탕과 가려짐', '구역별 칸 수가 뺄셈으로 읽히지 않고 가장 적은 칸과 많은 칸을 이름 붙여 말함', '구역별 칸 수의 목록이 지도에 적힌 번호의 순서와 같음', '구역이 12개여도 칸 수가 한 줄에 다 보이고 번호 순서대로 나옴',
  ...VIEWS.flatMap(([view]) => [`구역 결과 ${view}: 다음 단추까지 스크롤 없이 보임`, `침하판 결과 ${view}: 다음 단추까지 스크롤 없이 보임`]),
  '침하판: 덮는 칸 수가 엔진과 같음', '침하판: 지도에 값이 없는데 든 칸의 수와 까닭을 말함', '침하판에서 구역으로 돌아갔다가 다시 들어갈 수 있음', '구역 수를 바꾸는 동안 그래프와 구역 수 단추가 사라지지 않음',
  ...SLOPES.flatMap(([name]) => [`비탈면, ${name}: 숫자, 문장, 그래프가 한 방향으로 읽힘`, `비탈면, ${name}: 화면 값이 엔진 값과 같음`]), '비탈면, 그대로인 경우: 경사각도 달라지지 않았다고 말함',
  '비탈면, 가운데 값이 없는 경우: 엔진의 결과에서 가운데 두 칸만 비어 있음 (대조군)', ...HOLLOW.flatMap(([view]) => [`비탈면, 가운데 값이 없는 경우 ${view}: 양 끝의 높이 변화가 엔진과 같음`, `비탈면, 가운데 값이 없는 경우 ${view}: 위치별 그래프가 값이 있는 칸만 그리고 빈 칸을 말함`]), '구역, 침하판, 비탈면의 결과 파일에 이 PC의 경로가 없음',
  '기록에서 앞의 구역 결과를 열면 그 결과가 보임', '기록에서 침하판 위치를 열면 그 결과가 보임', '기록에서 앞의 비탈면을 열면 그 결과가 보임',
  '구역과 침하판의 결과: 나란한 단추의 길이가 같고 고르는 막대의 끝이 둥긂', '구역 수의 위 한도가 엔진과 같음', '화면 오류 없음'
])
const number = (text) => Number(text.replace('−', '-').replace('+', '').replaceAll(',', ''))
const data = folder(), app = await launch({ data }), h = hands(app), { page, button, radio, nav, pick, summary, flat, popup, step } = h, seen = { views: {}, slopes: {}, hollow: {} }
const line = (name) => summary.locator('.line', { hasText: name })
/** 오른쪽 칸이 스크롤 없이 다 보이고, 마지막 단추를 덮는 것이 없다. */
const room = async (name) => { await sleep(500); await h.still(); return page.evaluate((name) => {
  const side = document.querySelector('.side'), box = side.getBoundingClientRect(), button = [...document.querySelectorAll('.summary button')].find((e) => (e.getAttribute('aria-label') || e.textContent).trim() === name), last = button?.getBoundingClientRect(), card = document.querySelector('.card.summary').getBoundingClientRect()
  return { ok: !!last && side.scrollHeight <= side.clientHeight + 1 && last.bottom <= box.bottom - 18 && card.bottom <= innerHeight && button.contains(document.elementFromPoint(last.x + last.width / 2, last.bottom - 3)), 넘침: side.scrollHeight - side.clientHeight, 단추: last && Math.round(last.bottom), 카드: Math.round(card.bottom), 창: innerHeight }
}, name) }
const uneven = [], fits = async (kind, name) => { for (const [view, width, height] of VIEWS) { await app.view(width, height, 1); const { ok, ...found } = await room(name); uneven.push(...(await audit(page)).filter((text) => /^(단추 길이|끝이 둥글지)/.test(text)).map((text) => `${kind} ${view} ${text}`)); check(`${kind} ${view}: 다음 단추까지 스크롤 없이 보임`, ok, JSON.stringify(found)) } await app.view(1440, 900, 1); await sleep(400) }
const divide = async (k, before) => { if (before) await before(); await button('구역 나누기').click(); await radio(`${k}구역`).waitFor({ timeout: 30_000 }); await radio(`${k}구역`).click(); await page.waitForFunction((k) => document.querySelector('.counts [aria-checked=true]')?.textContent === String(k) && [...document.querySelectorAll('.summary .line')].some((e) => /구역별 칸 수/.test(e.textContent)) && !document.querySelector('.summary .busy'), k, { timeout: 60_000 }); await sleep(600) }
const options = async (act) => { await line('조건').click(); await page.getByRole('dialog', { name: '조건' }).locator('input').first().waitFor(); await act(); await page.keyboard.press('Escape'); await sleep(250) }
const again = async () => { const redo = button('조건 바꾸기'), go = button(/^(구역 나누기|비탈면 계산하기)$/); await redo.or(go).first().waitFor({ timeout: 30_000 }); if (await redo.count()) await redo.click() }
const record = async (name) => { await nav('기록'); await page.locator('.records button', { hasText: name }).first().click(); await sleep(900) }

try {
  await h.ready(); await page.waitForFunction(() => !document.querySelector('.item[aria-disabled]'), null, { timeout: 30_000 }); await app.view(1440, 900, 1); await page.emulateMedia({ colorScheme: 'light' })
  await button('예제 열기').click(); await h.settled()
  await step('구역 결과', async () => {
    await nav('구역'); await divide(2); await radio('2구역').hover(); await sleep(400); const [mark, back] = await radio('2구역').evaluate((e) => { const c = document.createElement('canvas').getContext('2d', { willReadFrequently: true }), s = getComputedStyle(e); return [s.color, s.backgroundColor].map((colour) => { c.fillStyle = colour; c.fillRect(0, 0, 1, 1); const [r, g, b] = [...c.getImageData(0, 0, 1, 1).data].map((v) => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4); return 0.2126 * r + 0.7152 * g + 0.0722 * b }) }), contrast = (Math.max(mark, back) + 0.05) / (Math.min(mark, back) + 0.05); check('고른 구역 수가 포인터 아래에서도 바탕과 가려짐', contrast >= 4.5, `${contrast.toFixed(1)}:1`); seen.velocity = await flat(summary); seen.sizes = await flat(line('구역별 칸 수')); seen.list = await popup(line('구역별 칸 수'), '구역별 칸 수'); await app.shot('results-구역')
    await fits('구역 결과', '침하판 위치 찾기')
  })
  await step('같은 칸을 쓰는 지도', async () => { await button('기간 이동거리로 보기').click(); await h.settled(); await sleep(300); seen.change = await flat(summary); seen.same = await radio('기간 이동거리').getAttribute('aria-checked'); await radio('연평균 속도').click(); await h.settled(); await sleep(300) })
  await step('침하판', async () => {
    await button('침하판 위치 찾기').click(); await button('다시 찾기').waitFor({ timeout: 60_000 }); await sleep(500); seen.plates = await flat(summary); await app.shot('results-침하판'); await fits('침하판 결과', '다시 찾기')
    const back = button('구역으로 돌아가기'); await back.click({ timeout: 5000 }); await radio('2구역').waitFor({ timeout: 5000 }); const into = await flat(line('침하판 위치')); await line('침하판 위치').click(); await button('다시 찾기').waitFor({ timeout: 5000 }); check('침하판에서 구역으로 돌아갔다가 다시 들어갈 수 있음', /침하판 위치 \d+곳/.test(into), into); await back.click()
    check('구역과 침하판의 결과: 나란한 단추의 길이가 같고 고르는 막대의 끝이 둥긂', !uneven.length, uneven.join(' / ') || '어긋남 없음')
  })
  await step('구역 수 바꾸기', async () => {
    await radio('3구역').waitFor(); await h.still()
    await page.evaluate(() => { const all = window.__kept = []; const look = () => { if (window.__kept !== all) return; all.push(!!document.querySelector('.summary .series svg') && document.querySelectorAll('.counts [role=radio]').length > 1); requestAnimationFrame(look) }; look() })
    await radio('3구역').click(); await page.waitForFunction(() => /3구역/.test(document.querySelector('.summary')?.innerText ?? '') && document.querySelector('.counts [aria-checked=true]')?.textContent === '3', null, { timeout: 30_000 }); await page.waitForFunction(() => [...document.querySelectorAll('.summary button')].some((e) => /침하판 위치 찾기/.test(e.textContent)), null, { timeout: 30_000 }); await sleep(400)
    const kept = await page.evaluate(() => { const all = window.__kept; window.__kept = null; return all }); check('구역 수를 바꾸는 동안 그래프와 구역 수 단추가 사라지지 않음', kept.length > 20 && kept.every(Boolean), `장면 ${kept.length}개, 사라진 장면 ${kept.flatMap((one, at) => one ? [] : [`${at}번째`]).join() || '없음'}`)
  })
  await step('기록의 구역', async () => {
    await record('구역 2개'); const chosen = await page.locator('.counts [aria-checked=true]').textContent({ timeout: 5000 }); check('기록에서 앞의 구역 결과를 열면 그 결과가 보임', chosen === '2', `${chosen}구역`)
    await record('침하판 위치'); const text = await flat(summary); check('기록에서 침하판 위치를 열면 그 결과가 보임', text.startsWith('침하판 위치') && await button('다시 찾기').count() === 1, text.slice(0, 60))
  })
  await step('지도에는 있고 구역에는 없는 칸', async () => {
    await nav('지도'); await nav('구역'); await sleep(500); await again(); await divide(2, () => options(() => page.getByLabel('구간 단위').selectOption('observed'))); await radio('기간 이동거리').click(); await h.settled(); await sleep(400); seen.observed = await flat(summary); await radio('연평균 속도').click(); await h.settled()
  })
  for (const [name, a, b] of SLOPES) await step(`비탈면, ${name}`, async () => {
    await nav('비탈면'); await sleep(400); await again(); await pick('A', a); await pick('B', b); await page.getByLabel('위성 입사각').fill('60'); await page.getByRole('checkbox', { name: /수평 이동은/ }).check(); await button('비탈면 계산하기').click(); await summary.locator('.big').waitFor({ timeout: 30_000 }); await h.still()
    const chart = page.locator('.dock-plot .series, .summary .series').first(), box = await chart.boundingBox(); await page.mouse.move(box.x + box.width - 9, box.y + 40); await chart.locator('.says').waitFor({ timeout: 5000 })
    const found = await page.evaluate(() => { const card = document.querySelector('.summary'), chart = document.querySelector('.dock-plot .series, .summary .series'), marks = [...chart.querySelectorAll('circle')]; return { big: card.querySelector('.big strong').textContent, says: card.querySelector('.reading').innerText.replace(/\s+/g, ' '), title: chart.closest('.dock-plot, .plot').querySelector('.axis-name').innerText.trim(), end: chart.querySelector('.says tspan').textContent.trim(), fall: Number(marks.at(-1).getAttribute('cy')) - Number(chart.querySelector('.grid.zero line').getAttribute('y1')) } })
    seen.slopes[name] = found; await app.shot(`results-비탈면-${name.slice(0, 3)}`)
    const way = Math.sign(number(found.big)), word = found.says.includes('내려갔습니다') ? -1 : found.says.includes('올라갔습니다') ? 1 : /움직이지 않았습니다/.test(found.says) ? 0 : NaN, named = /침하량/.test(found.title) ? -1 : 1
    // 그래프는 제목이 말하는 쪽이 +여야 하고, 위로 갈수록 땅이 올라간 것이어야 한다.
    check(`비탈면, ${name}: 숫자, 문장, 그래프가 한 방향으로 읽힘`, way === word && Math.sign(number(found.end)) * named === word && number(found.end) === number(found.big) && Math.sign(Math.round(-found.fall)) === word && /높이 변화/.test(found.title), JSON.stringify(found))
    if (name === '그대로인 경우') { const angle = await popup(line('경사각'), '경사각'); check('비탈면, 그대로인 경우: 경사각도 달라지지 않았다고 말함', /달라지지 않/.test(angle) && !/가팔라|완만해/.test(angle), angle) }
  })
  await step('비탈면, 가운데 값이 없는 경우', async () => {
    await nav('비탈면'); await sleep(400); await again(); await radio('범위').click(); await sleep(400); for (const [label, value] of [['시작 행', 0], ['시작 열', 0], ['행 수', 1], ['열 수', 4]]) await page.getByLabel(label, { exact: true }).fill(String(value))
    await page.getByLabel('위성 입사각').fill('60'); await page.getByRole('checkbox', { name: /수평 이동은/ }).check(); await button('비탈면 계산하기').click(); await summary.locator('.big').waitFor({ timeout: 30_000 }); await sleep(500)
    for (const [view, width, height] of HOLLOW) {
      await app.view(width, height, 1); await sleep(900); if (await radio('위치별').count()) await radio('위치별').click(); await sleep(200); await h.still()
      const graph = page.locator('.plot', { hasText: '수직 이동거리 (mm)' }).locator('.series'), box = await graph.boundingBox({ timeout: 5000 }); await page.mouse.move(box.x + 48 + (box.width - 56) / 3, box.y + 60); await graph.locator('.says').waitFor({ timeout: 5000 })
      seen.hollow[view] = await graph.evaluate((e) => ({ big: document.querySelector('.summary .big strong').textContent, marks: e.querySelectorAll('circle').length, joined: e.querySelector('.track-line path').getAttribute('d'), says: e.querySelector('.says').textContent, note: e.closest('.plot').innerText, wide: document.querySelector('.map-canvas').getBoundingClientRect().width })); await app.shot(`results-비탈면-빈 칸 ${view}`)
    }
    await app.view(1440, 900, 1); await sleep(500)
  })
  await step('기록의 비탈면', async () => { await record('비탈면 0행 3열에서 0행 0열'); const text = await flat(summary.locator('.reading')); check('기록에서 앞의 비탈면을 열면 그 결과가 보임', text === seen.slopes['내려간 경우'].says, text) })
  await step('구역 수의 한도', async () => {
    await nav('구역'); await sleep(400); await again(); const go = button('구역 나누기'), blocked = async (value) => { await options(() => page.getByLabel('최대 구역 수').fill(String(value))); return await go.getAttribute('aria-disabled') === 'true' }; seen.limit = { 50: await blocked(50), 51: await blocked(51) }
  })
  await step('많은 구역', async () => {
    await h.openSeries(join(testInput('실측 대조/상행.h5'), '실측 대조', '상행.h5')); await nav('구역'); await divide(12, () => options(() => page.getByLabel('최대 구역 수').fill('15')))
    seen.many = { text: await flat(line('구역별 칸 수')), whole: await line('구역별 칸 수').locator('b').evaluate((e) => e.scrollWidth <= e.clientWidth), list: await popup(line('구역별 칸 수'), '구역별 칸 수') }; await app.shot('results-구역-12')
  })
  check('화면 오류 없음', app.errors.length === 0, app.errors.join(' | ').slice(0, 300))
} finally { await app.close() }

await step('엔진의 답과 대조', async () => {
  const e = engine(join(data, 'workspace')), { call } = e
  try {
    const { projects } = await call('project.list'), load = async (test) => { for (const project of projects) { const { jobs } = await call('job.list', { projectId: project.id }), found = jobs.find(test); if (found) return { project, jobs, found } } throw new Error('작업을 찾지 못했습니다.') }
    const read = async (job) => { const key = { projectId: job.projectId, jobId: job.id }, report = await call('result.regions', key), file = (await call('job.results', key)).products.find((item) => item.artifact.name === 'regions.tif').path, { height, width } = report.input.grid; return { report, labels: (await call('geotiff.window', { path: file, window: { row: 0, column: 0, height, width } })).values.map((value) => value ?? 0) } }
    const map = async (job, period) => { const { height, width } = (await call('result.regions', { projectId: job.projectId, jobId: job.id })).input.grid; return (await call('analysis.preview', { projectId: job.projectId, datasetId: job.parameters.datasetId, period, window: { row: 0, column: 0, height, width } })).values }
    const order = (labels) => { const sizes = []; for (const label of labels) if (label) sizes[label % 1000 - 1] = (sizes[label % 1000 - 1] ?? 0) + 1; return sizes }, listed = (sizes) => sizes.map((size, i) => `${i + 1}구역 ${size}`).join(' ')
    const { jobs, found: two } = await load((job) => job.process === 'analysis.regions' && job.parameters.k === 2 && job.parameters.options.period === 'total'), { report, labels } = await read(two), period = { start: report.options.start, end: report.options.end }
    const velocity = await map(two, { measure: 'velocity', ...period }), change = await map(two, { measure: 'change', ...period }), extra = (values, labels) => labels.filter((label, i) => label && values[i] === null).length, left = (values, labels) => labels.filter((label, i) => !label && values[i] !== null).length
    const n = extra(velocity, labels); check('구역이 쓴 칸과 지도에 값이 있는 칸이 실제로 다름 (대조군)', n > 0 && left(velocity, labels) === 0 && extra(change, labels) === 0 && left(change, labels) === 0, `연평균 속도에 없는 칸 ${n}, 기간 이동거리에 없는 칸 ${extra(change, labels)}`)
    const tells = (text) => new RegExp(`연평균 속도 지도에 없는 ${n}칸 포함\\((구역의 )?두 날 모두 관측\\)`).test(text ?? ''); check('구역: 지도에 값이 없는데 든 칸의 수와 까닭을 말함', tells(seen.velocity), seen.velocity?.slice(0, 160)); check('침하판: 지도에 값이 없는데 든 칸의 수와 까닭을 말함', tells(seen.plates), seen.plates?.slice(0, 160))
    check('구역: 같은 칸을 쓰는 지도로 바꾸면 그 말이 없음', seen.same === 'true' && !/지도에 (없|있)는/.test(seen.change), seen.change?.slice(0, 120)); check('구역: 나눈 칸 수가 엔진과 같음', seen.velocity?.includes(`${report.validCells}칸, `) && labels.filter(Boolean).length === report.validCells, report.validCells)
    const sizes = order(labels); check('구역별 칸 수가 뺄셈으로 읽히지 않고 가장 적은 칸과 많은 칸을 이름 붙여 말함', !/\d\s*[–−-]\s*\d/.test(seen.sizes) && seen.sizes === `구역별 칸 수 최소 ${Math.min(...sizes)}, 최대 ${Math.max(...sizes)}`, seen.sizes); check('구역별 칸 수의 목록이 지도에 적힌 번호의 순서와 같음', seen.list === listed(sizes) && sizes.join() === report.selected.blocks[0].groupSizes.join(), `${seen.list} / ${listed(sizes)}`)
    const plates = (await call('result.plates', { projectId: two.projectId, jobId: jobs.find((job) => job.process === 'analysis.plates').id })).layouts[0]; check('침하판: 덮는 칸 수가 엔진과 같음', seen.plates?.includes(`${plates.stations.length} 곳`) && seen.plates.includes(`${plates.cells}칸 모두 포함`) && plates.coverageComplete, `${plates.stations.length}곳, ${plates.coveredCount}/${plates.cells}`)
    const { found: apart } = await load((job) => job.process === 'analysis.regions' && job.parameters.k === 2 && job.parameters.options.period === 'observed'), other = await read(apart), out = left(change, other.labels); check('구역: 지도에 값이 있는데 빠진 칸의 수와 까닭을 말함', out > 0 && new RegExp(`기간 이동거리 지도에 있는 ${out}칸 제외\\(`).test(seen.observed), `${out}칸, ${seen.observed?.slice(0, 140)}`)
    for (const [name, a, b] of SLOPES) { const job = jobs.find((job) => job.process === 'analysis.slope' && [job.parameters.a, job.parameters.b].every((cell, i) => cell?.row === [a, b][i][0] && cell.column === [a, b][i][1])), value = (await call('result.slope', { projectId: job.projectId, jobId: job.id })).result.strips[0].epochs.at(-1).metrics.heightChangeMeters * 1000; check(`비탈면, ${name}: 화면 값이 엔진 값과 같음`, Math.abs(number(seen.slopes[name].big) - value) < 0.0501, `${seen.slopes[name].big} mm, ${value}`) }
    const { jobs: all, found: empty } = await load((job) => job.process === 'analysis.slope' && job.parameters.bounds), strip = (await call('result.slope', { projectId: empty.projectId, jobId: empty.id })).result.strips[0], last = strip.epochs.filter((epoch) => epoch.metrics).at(-1), blank = last.samples.map((sample) => sample?.displacement.upMeters == null)
    check('비탈면, 가운데 값이 없는 경우: 엔진의 결과에서 가운데 두 칸만 비어 있음 (대조군)', blank.join() === 'false,true,true,false', blank.join())
    for (const [view] of HOLLOW) { const { big = '', marks, joined = '', says = '', note = '' } = seen.hollow[view] ?? {}, change = last.metrics.heightChangeMeters * 1000; check(`비탈면, 가운데 값이 없는 경우 ${view}: 양 끝의 높이 변화가 엔진과 같음`, big !== '' && Math.abs(number(big) - change) < 0.0501, `${big} mm, ${change}`); check(`비탈면, 가운데 값이 없는 경우 ${view}: 위치별 그래프가 값이 있는 칸만 그리고 빈 칸을 말함`, marks === 2 && !/L/.test(joined) && says.endsWith('없음') && /값 없는 칸 2/.test(note), JSON.stringify({ marks, joined, says })) }
    const reports = []; for (const job of all.filter((job) => job.status === 'successful' && ['analysis.regions', 'analysis.plates', 'analysis.slope'].includes(job.process))) for (const { path } of (await call('job.results', { projectId: job.projectId, jobId: job.id })).products) if (path.endsWith('.json')) reports.push([job.process, readFileSync(path, 'utf8')])
    check('구역, 침하판, 비탈면의 결과 파일에 이 PC의 경로가 없음', new Set(reports.map(([kind]) => kind)).size === 3 && reports.every(([, text]) => !/[A-Za-z]:\\{1,2}/.test(text)), `보고서 ${reports.length}개`)
    const { found: many } = await load((job) => job.process === 'analysis.regions' && job.parameters.k === 12), twelve = order((await read(many)).labels); check('구역이 12개여도 칸 수가 한 줄에 다 보이고 번호 순서대로 나옴', seen.many?.whole && twelve.length === 12 && seen.many.list === listed(twelve) && seen.many.text === `구역별 칸 수 최소 ${Math.min(...twelve)}, 최대 ${Math.max(...twelve)}`, JSON.stringify(seen.many))
    const ends = {}; for (const maxK of [50, 51]) { const jobId = crypto.randomUUID(); await call('analysis.regions', { projectId: two.projectId, jobId, datasetId: two.parameters.datasetId, options: { ...two.parameters.options, maxK } }); ends[maxK] = (await call('job.wait', { projectId: two.projectId, jobId })).status }
    const { regionMaxK } = await call('system.limits', {}); check('구역 수의 위 한도가 엔진과 같음', regionMaxK === 50 && ends[50] === 'successful' && ends[51] === 'failed' && seen.limit?.[50] === false && seen.limit[51] === true, JSON.stringify({ 알린_한도: regionMaxK, 엔진: ends, 막음: seen.limit }))
  } finally { await e.close() }
})
await clean(data); finish()
