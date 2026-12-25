// 사용자가 정한 조건과 기준이 화면을 거치는 동안 사라지거나 다른 자료의 것으로 바뀌지 않는지, 막힌 자리에서 빠져나올 수 있는지 본다.
import { appendFileSync, truncateSync, statSync, copyFileSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { check, clean, dist, finish, folder, launch, plan, sleep } from './app.mjs'
import { discard } from './assemble.mjs'
import { engine } from './engine.mjs'
import { hands } from './hands.mjs'
import { inputs } from './inputs.mjs'

plan([
  '기간을 좁혔다 넓혀도 뺀 관측일은 빠진 채로 남음', '기간을 좁혔다 넓혀도 최소 관측일 수가 그대로', '기간을 좁혔다 넓히면 값도 처음과 같음',
  '일부 영역: 원본의 기준점을 불러온 영역의 칸 번호로 보임', '일부 영역: 원본 번호와 같은 숫자의 칸도 기준점으로 고를 수 있음', '일부 영역: 방향별 이동거리의 기준점도 불러온 영역의 칸 번호로 시작', '영역 밖의 기준점을 원본에 없다고 하지 않음',
  '기준을 바꿔도 날짜별 이동거리가 엔진의 답과 같음', '기준을 바꾼 날짜별 이동거리를 읽느라 지도 전체를 계산하지 않음',
  '현장값의 + 방향을 고른 뒤에도 고칠 수 있음', '다른 현장 기록을 놓으면 + 방향을 다시 물음', '키보드만으로 + 방향을 고름', '실측으로 표시된 값이 없으면 대조를 막고 이유를 말함',
  '관측 간격마다 직선을 맞추는 구역은 엔진도 계산하지 못함 (대조군)', '관측 간격마다 직선을 맞추는 구역은 막고 이유를 말함',
  '다른 자료의 침하판 위치를 기록에서 열면 그 자료로 옮겨 감', '같은 조건으로 저장한 지도가 두 개 있음 (대조군)', '저장한 파일이 달라진 동안 단위를 바꿔 적거나 저장됐다고 하지 않음', '저장한 파일이 모두 달라져도 한 번에 다시 계산해 저장할 수 있음', '자료가 없는 지도는 없다고 말하고 자료를 더할 수 있음', '엔진이 읽지 못한 지도를 따로 알려 줌 (대조군)', '읽지 못한 지도가 있으면 모든 지도에서 몇 개인지 알림', '읽을 수 있는 지도가 없어도 처음 쓰는 것처럼 보이지 않음', '파일이 돌아오면 다시 읽어 목록에 놓음', '쉼표로 적은 정수 좌표로도 그 자리에 감',
  '연평균 속도로 저장할 수 있는 칸을 넘으면 엔진이 거절함 (대조군)', '저장할 수 없는 크기를 열기 전에 알림', '저장할 수 없는 크기의 연평균 속도는 저장을 막고 이유와 할 일을 말함', '같은 크기의 기간 이동거리는 저장을 막지 않음', '대조하려고 저장하는 동안 그렇게 말하고 취소할 수 있음', '대조하려고 저장하다 실패하면 그 까닭을 말함', '도구를 펼친 채 저장한 결과도 알려 줌', '한 덩어리가 읽기 한도를 넘으면 엔진이 그 코드로 거절함 (대조군)', '한 덩어리가 너무 큰 속도 파일은 그 이유와 할 일을 말함', '한 덩어리가 너무 큰 시계열은 영역을 줄이라고 하지 않고 이유를 말함', '화면 오류 없음'
])
const { work, folder: files } = inputs('large'), wide = join(files, '넓은 시계열.h5'), large = join(files, '큰 시계열.h5'), data = folder(), store = join(data, 'workspace')
const START = { row: 40, column: 10 }, WINDOW = { ...START, height: 984, width: 200 }, NATIVE = { row: 940, column: 80 }, OWN = `${NATIVE.row - START.row}행 ${NATIVE.column - START.column}열`
const total = { period: 'total', network: 'change', cut: 'change', maxK: 4, adjacency: 'rook', includePartial: true, maxGapDays: 0, start: '2024-01-01', end: '2024-02-06' }
let refused = null, asked = null, over = null, limits = null, chunky = null
/** 화면으로 만들면 오래 걸리는 지도를 엔진에 직접 만들어 둔다. */
{
  const e = engine(store), { call } = e, made = async (name, ...inputs) => { const projectId = crypto.randomUUID(); let { revision } = await call('project.create', { projectId, name }); const ids = []; for (const input of inputs) { const datasetId = crypto.randomUUID(); ({ revision } = await call('dataset.attach', { projectId, expectedRevision: revision, datasetId, input })); ids.push(datasetId) } return { projectId, ids } }
  const run = async (method, params) => { const jobId = crypto.randomUUID(); await call(method, { ...params, jobId }); return call('job.wait', { projectId: params.projectId, jobId }) }
  await made('일부 영역', { path: wide, window: WINDOW }, { path: wide, window: WINDOW }); await made('기준점 밖', { path: wide, window: { row: 0, column: 0, height: 500, width: 100 } }); await made('자료 없는 지도')
  const small = ['첫 자료.h5', '둘째 자료.h5'].map((name) => { const path = join(work, name); copyFileSync(join(dist, 'examples', 'network', 'timeseries.h5'), path); return { path } }), { projectId, ids } = await made('두 자료', ...small)
  const region = await run('analysis.regions', { projectId, datasetId: ids[0], options: total, k: 2 }); await run('analysis.plates', { projectId, regionJobId: region.id, options: { start: total.start, end: total.end, radiiMeters: [20], coverage: 'cell', timeLimitSeconds: 10 } })
  limits = await call('system.limits', {}); const { projectId: big, ids: [one] } = await made('큰 지도', { path: large }); over = await call('study.plan', { projectId: big, datasetId: one, period: { measure: 'velocity', start: '2022-01-03', end: '2022-01-27' } }).then(() => null, (error) => error); chunky = await call('raster.velocity', { path: join(files, '큰 덩어리 속도.h5') }).then(() => null, (error) => error)
  refused = await run('analysis.regions', { projectId, datasetId: ids[0], options: { ...total, period: 'observed', network: 'ols', cut: 'ols' } }); await e.close()
}
check('관측 간격마다 직선을 맞추는 구역은 엔진도 계산하지 못함 (대조군)', refused.status === 'failed', refused.error?.message)

let app = await launch({ data }), h = hands(app); const errors = [], extra = []
const start = async () => { await h.ready(); await app.page.waitForFunction(() => !document.querySelector('.item[aria-disabled]'), null, { timeout: 30_000 }) }
const open = async (name) => { await h.nav('모든 지도'); await app.page.locator('.tile:not(.add)', { hasText: name }).click(); await h.settled() }
const line = (name) => h.controls.locator('.line', { hasText: name })
/** 화면이 엔진에 보내는 요청과 받은 답을 적는다. 바꾸지는 않는다. */
const listen = () => app.page.evaluate(() => { const view = window.chrome.webview, send = view.postMessage.bind(view); window.__asked = []; window.__heard = {}; view.postMessage = (message) => { if (message[0] === 'L') window.__asked.push(JSON.parse(message.slice(message.indexOf('\t') + 1))); send(message) }; view.addEventListener('message', ({ data }) => { if (data[0] === 'L') { const answer = JSON.parse(data.slice(data.indexOf('\t') + 1)); window.__heard[answer.id] = answer.result } }) })
try {
  await start(); await h.button('예제 열기').click(); await h.settled()
  await h.step('기간을 좁혔다 넓힘', async () => {
    const { page } = app, end = page.getByRole('slider', { name: '종료일' }), days = () => page.evaluate(() => [...document.querySelectorAll('.day')].map((e) => e.classList.contains('left-out') ? '뺌' : e.classList.contains('on') ? '씀' : '밖').join(' '))
    const least = async () => { await h.button('기간과 날짜').click(); const value = await page.getByLabel('최소 관측일').inputValue(); await page.keyboard.press('Escape'); await sleep(200); return value }
    await h.radio('연평균 속도').click(); await h.settled(); const first = await h.cell(1, 2), count = await least(), trip = async () => { await end.focus(); for (let i = 0; i < 2; i++) { await page.keyboard.press('ArrowLeft'); await h.settled() } const between = await days(); await page.keyboard.press('End'); await h.settled(); return between }
    await trip(); const back = await least(); check('기간을 좁혔다 넓혀도 최소 관측일 수가 그대로', count === '3' && back === count, `${count} → ${back}`)
    await page.locator('.day').nth(1).click({ force: true }); await h.settled(); const out = await days(), value = await h.flat(h.summary.locator('.reading')), between = await trip(), now = await days(), after = await h.flat(h.summary.locator('.reading'))
    check('기간을 좁혔다 넓혀도 뺀 관측일은 빠진 채로 남음', out === '씀 뺌 씀 씀' && !between.includes('뺌') && now === out, `${out} → ${between} → ${now}`); check('기간을 좁혔다 넓히면 값도 처음과 같음', value !== first && after === value, `${first} / ${value} → ${after}`)
  })
  await h.step('일부 영역', async () => {
    await open('일부 영역'); await listen(); const { page } = app, own = await h.flat(line('기준점')); check('일부 영역: 원본의 기준점을 불러온 영역의 칸 번호로 보임', own.includes(OWN), own)
    const same = `${NATIVE.row}행 ${NATIVE.column}열`; await h.cell(NATIVE.row, NATIVE.column); await page.evaluate(() => { window.__asked = [] }); await line('기준점').click(); await h.button(`고른 칸 ${same}을 기준점으로`).click({ timeout: 5000 }); await h.settled(); const now = await h.flat(line('기준점')), value = await h.flat(h.summary.locator('.big'))
    check('일부 영역: 원본 번호와 같은 숫자의 칸도 기준점으로 고를 수 있음', now.includes(same) && /^0\.0 /.test(value), `${now}, 기준점의 값 ${value}`)
    await h.cell(400, 60); await sleep(500); const { sent, heard } = await page.evaluate(() => ({ sent: window.__asked, heard: window.__heard })), reads = sent.filter(({ method }) => method === 'analysis.reading'), last = reads.at(-1), plans = sent.filter(({ method }) => method === 'study.plan')
    check('기준을 바꾼 날짜별 이동거리를 읽느라 지도 전체를 계산하지 않음', reads.length > 0 && reads.every(({ params }) => params.relativeTo?.point?.row === NATIVE.row) && plans.length === 0, `analysis.reading ${reads.length}번, study.plan ${plans.length}번`)
    asked = last && { params: last.params, series: { ...heard[last.id].point, millimetres: heard[last.id].observations.map(({ millimetres }) => millimetres) } }
    await line('기준점').click(); await page.getByRole('button', { name: `원래 기준점 ${OWN}로` }).click(); await h.settled()
    await h.nav('방향별 이동거리'); await sleep(500); const pick = await h.summary.getByRole('button', { name: /^기준점 / }).getAttribute('aria-label'); check('일부 영역: 방향별 이동거리의 기준점도 불러온 영역의 칸 번호로 시작', pick.includes(OWN), pick)
  })
  await h.step('영역 밖의 기준점', async () => { await open('기준점 밖'); const text = await h.flat(line('기준점')); check('영역 밖의 기준점을 원본에 없다고 하지 않음', !text.includes('정보 없음') && text.includes('영역 밖'), text) })
  await h.step('좌표로 찾기', async () => {
    // 이 지도의 왼쪽 위는 경도 129도, 위도 37.05도다. 경도 129, 위도 37은 왼쪽 끝 열의 칸이다.
    const { page } = app; await page.keyboard.press('Control+k'); await page.keyboard.type('129, 37'); const spot = page.getByRole('option', { name: /^경도 129, 위도 37로 가기/ }); await sleep(300); const found = await page.getByRole('option').allInnerTexts(); await spot.click({ timeout: 5000 }); await sleep(1200)
    const text = await h.flat(h.summary.locator('h2')); check('쉼표로 적은 정수 좌표로도 그 자리에 감', found.some((name) => name.startsWith('129행 37열로 가기')) && /^2\d\d행 0열/.test(text), `${found.join(' / ').replace(/\n/g, ' ')} → ${text}`)
  })
  await h.step('현장 기록의 부호', async () => {
    const { page } = app, dir = join(work, '현장'), text = (id, extra = ['', '']) => `gauge_id,date,ground_mm,row,col${extra[0]}\n${id},20240101,0,0,3${extra[1]}\n${id},20240113,10,0,3${extra[1]}\n${id},20240206,59,0,3${extra[1]}\n`
    mkdirSync(dir); const [a, b, none] = ['부호 없음 가.csv', '부호 없음 나.csv', '표시 없음.csv'].map((name) => join(dir, name)); writeFileSync(a, text('A', [',is_actual', ',1'])); writeFileSync(b, text('B', [',is_actual', ',1'])); writeFileSync(none, text('C', [',input_positive', ',down']))
    await open('가상 예제'); await h.radio('기간 이동거리').click(); await h.settled(); await h.drop(a); await h.radio('위쪽').click({ timeout: 15_000 }); await sleep(900); const stays = await h.radio('아래쪽').count(); check('현장값의 + 방향을 고른 뒤에도 고칠 수 있음', stays === 1 && await h.radio('위쪽').getAttribute('aria-checked') === 'true', `방향 단추 ${stays}개`)
    await h.drop(b); await page.waitForFunction(() => [...document.querySelectorAll('.summary input')].some((e) => e.value === '부호 없음 나.csv')); await sleep(1200); const asks = await h.radio('위쪽').count() ? await h.radio('위쪽').getAttribute('aria-checked') : null, why = await page.getByRole('button', { name: /대조하기$/ }).getAttribute('data-tip')
    check('다른 현장 기록을 놓으면 + 방향을 다시 물음', asks === 'false' && /방향/.test(why ?? ''), `고름 ${asks}, 막힌 이유 ${why}`)
    await page.getByRole('button', { name: '현장 기록 고르기' }).focus(); await page.keyboard.press('Tab'); await page.keyboard.press('Space'); await sleep(300); const chosen = await page.evaluate(() => document.activeElement.getAttribute('role') === 'radio' && document.activeElement.getAttribute('aria-checked')); check('키보드만으로 + 방향을 고름', chosen === 'true', await page.evaluate(() => document.activeElement.textContent || document.activeElement.tagName))
    await h.drop(none); await sleep(1500); await page.getByLabel('위성 입사각').fill('60'); await page.getByRole('checkbox', { name: /수평 이동은/ }).check(); await sleep(300); const go = page.getByRole('button', { name: /대조하기$/ }), tip = await go.getAttribute('data-tip'); check('실측으로 표시된 값이 없으면 대조를 막고 이유를 말함', await go.getAttribute('aria-disabled') === 'true' && /실측 표시/.test(tip ?? ''), tip ?? '막지 않음'); await h.button('현장 대조 닫기').click()
  })
  await h.step('맞지 않는 구역 조건', async () => {
    const { page } = app; await h.nav('구역'); await h.summary.locator('.line', { hasText: '조건' }).click(); await page.getByLabel('비교할 값').selectOption('ols'); await page.getByLabel('구간 단위').selectOption('observed'); await page.keyboard.press('Escape'); await sleep(250); const go = h.button('구역 나누기'), why = await go.getAttribute('data-tip')
    check('관측 간격마다 직선을 맞추는 구역은 막고 이유를 말함', await go.getAttribute('aria-disabled') === 'true' && /3일 이상/.test(why ?? ''), why ?? '막지 않음')
  })
  await h.step('다른 자료의 침하판', async () => {
    const { page } = app; await open('두 자료'); const before = await h.flat(page.locator('.which-file')); await h.nav('기록'); await page.locator('.records button', { hasText: '침하판 위치' }).first().click(); await page.waitForFunction(() => /다시 찾기|구역 나누기/.test(document.querySelector('.summary')?.innerText ?? ''), null, { timeout: 15_000 }).catch(() => {}); await sleep(600); const after = await h.flat(page.locator('.which-file')), text = await h.flat(h.summary)
    check('다른 자료의 침하판 위치를 기록에서 열면 그 자료로 옮겨 감', before === '둘째 자료.h5' && after === '첫 자료.h5' && text.startsWith('침하판 위치') && await h.button('다시 찾기').count() === 1, `${before} → ${after}, ${text.slice(0, 60)}`)
  })
  await h.step('저장할 수 없는 크기', async () => {
    const { page } = app, most = limits.velocityMapCells.toLocaleString('en-US'); check('연평균 속도로 저장할 수 있는 칸을 넘으면 엔진이 거절함 (대조군)', over?.code === 'map_cell_limit', `${most}칸, ${over?.message ?? '계획이 만들어짐'}`)
    await h.drop(large); await h.button('지도 열기').waitFor({ timeout: 20_000 }); await h.still(); const ask = await h.flat(page.locator('.ask')); check('저장할 수 없는 크기를 열기 전에 알림', ask.includes(`연평균 속도 지도는 ${most}칸까지 저장할 수 있습니다`), ask.slice(-120)); await h.button('닫기').click()
    await open('큰 지도'); const tip = () => h.button('지도 저장').getAttribute('data-tip'), measure = await h.radio('연평균 속도').getAttribute('aria-checked'), why = await tip(); await page.keyboard.press('Control+s'); await sleep(600)
    check('저장할 수 없는 크기의 연평균 속도는 저장을 막고 이유와 할 일을 말함', measure === 'true' && !!why?.includes(`${most}칸 이하`) && why.includes('영역을 줄이세요') && await h.button('지도 저장').getAttribute('aria-disabled') === 'true' && await h.controls.locator('.busy, .trouble').count() === 0, why ?? '막지 않음'); await app.shot('conditions-저장할 수 없는 크기')
    await h.radio('기간 이동거리').click(); await h.settled(120_000); check('같은 크기의 기간 이동거리는 저장을 막지 않음', await h.button('지도 저장').getAttribute('aria-disabled') !== 'true', await tip() ?? '')
  })
  await h.step('대조하며 저장', async () => {
    const { page } = app, csv = join(work, '큰 지도의 기록.csv'), go = page.getByRole('button', { name: /대조하기$/ }), cancel = h.summary.getByRole('button', { name: '취소', exact: true }); writeFileSync(csv, 'gauge_id,date,ground_mm,row,col,is_actual,input_positive\n' + ['20220103,0', '20220115,3', '20220127,5'].map((line) => `A,${line},100,100,1,down\n`).join(''))
    await h.drop(csv); await page.getByLabel('위성 입사각').fill('40'); await page.getByRole('checkbox', { name: /수평 이동은/ }).check(); await go.click(); const seen = await cancel.waitFor({ timeout: 5000 }).then(() => h.flat(h.summary.locator('.busy')), () => ''); if (seen) await cancel.click(); const back = await go.waitFor({ timeout: 30_000 }).then(() => true, () => false)
    check('대조하려고 저장하는 동안 그렇게 말하고 취소할 수 있음', /확인하고|저장하고 있습니다/.test(seen) && back && await h.summary.locator('.trouble').count() === 0, seen || '취소할 단추가 없음')
    const { size } = statSync(large); appendFileSync(large, 'x'); await go.click(); const wrong = h.summary.locator('.trouble'), why = await wrong.waitFor({ timeout: 60_000 }).then(() => h.flat(wrong), () => ''); await app.shot('conditions-대조하려다 저장 실패'); truncateSync(large, size)
    check('대조하려고 저장하다 실패하면 그 까닭을 말함', why.includes('원본 파일이 바뀌었습니다') && h.plain(why), why || '아무 말도 없음')
    await open('두 자료'); await h.nav('지도'); await h.radio('누적 이동거리').click(); await h.settled(); await h.nav('비탈면'); await h.still(); await page.keyboard.press('Control+s'); const told = page.locator('.toasts', { hasText: '지도를 저장했습니다' }); check('도구를 펼친 채 저장한 결과도 알려 줌', await told.waitFor({ timeout: 20_000 }).then(() => true, () => false)); await h.nav('지도')
  })
  await h.step('한 덩어리가 큰 파일', async () => {
    const { page } = app, card = page.locator('.ask .trouble'), right = (text) => /청크 크기를 줄여 저장한 파일/.test(text) && !/영역|다시 시도/.test(text) && h.plain(text); check('한 덩어리가 읽기 한도를 넘으면 엔진이 그 코드로 거절함 (대조군)', chunky?.code === 'raster_memory_limit', `${chunky?.code} ${chunky?.message}`)
    await h.drop(join(files, '큰 덩어리 속도.h5')); await card.waitFor({ timeout: 20_000 }); const speed = await h.flat(card); check('한 덩어리가 너무 큰 속도 파일은 그 이유와 할 일을 말함', right(speed), speed); await app.shot('conditions-한 덩어리가 큰 파일'); await h.button('닫기').click(); await h.still()
    await h.drop(join(files, '큰 덩어리 시계열.h5')); await h.button('지도 열기').waitFor({ timeout: 20_000 }); await h.still(); for (const [label, value] of [['시작 행', 0], ['시작 열', 0], ['행 수', 100], ['열 수', 100]]) await page.getByLabel(label, { exact: true }).fill(String(value)); await h.button('지도 열기').click(); await card.waitFor({ timeout: 30_000 }); const series = await h.flat(card)
    check('한 덩어리가 너무 큰 시계열은 영역을 줄이라고 하지 않고 이유를 말함', right(series), series); await h.button('닫기').click(); await h.still()
  })
  await h.step('달라진 저장본', async () => {
    await open('두 자료'); await h.nav('지도').catch(() => {}); await h.radio('연평균 속도').click(); await h.settled(); const all = () => readdirSync(store, { recursive: true }).filter((name) => /map\.tif$/.test(name)), before = all(), maps = () => all().filter((name) => !before.includes(name)); await h.save(); await h.settled()
    // ZIP은 지금 고른 칸을 적어 같은 조건의 지도를 하나 더 저장한다.
    await h.cell(1, 2); await h.exported('ZIP', join(work, '달라진 저장본.zip')); const until = Date.now() + 20_000; while (maps().length < 2 && Date.now() < until) await sleep(200); await sleep(1500); const saved = maps(); check('같은 조건으로 저장한 지도가 두 개 있음 (대조군)', saved.length === 2, `${saved.length}개`); errors.push(...app.errors); await app.close(); for (const name of saved) appendFileSync(join(store, name), 'x')
    app = await launch({ data }); h = hands(app); await start(); await app.page.locator('.tile:not(.add)', { hasText: '두 자료' }).click(); const box = app.page.locator('.on-map .trouble'); await box.waitFor({ timeout: 15_000 }); const why = await h.flat(box), unit = await h.flat(h.controls.locator('.scale-head small')), kept = await app.page.locator('[aria-label="저장 완료"]').count(); check('저장한 파일이 달라진 동안 단위를 바꿔 적거나 저장됐다고 하지 않음', unit === 'mm/년' && kept === 0, `${unit}, 저장 완료 ${kept}개`)
    await h.button('다시 계산하기').click({ timeout: 5000 }); await h.settled(); const once = await box.count() === 0; if (once) { await h.save(); await h.settled() }
    check('저장한 파일이 모두 달라져도 한 번에 다시 계산해 저장할 수 있음', why.includes('저장한 결과 파일이 바뀌었습니다') && once && maps().length === 3, `${why}, ${once ? '' : '같은 안내가 다시 나옴, '}지도 파일 ${maps().length}개`)
  })
  await h.step('자료 없는 지도', async () => {
    const { page } = app; await h.nav('모든 지도'); await page.locator('.tile:not(.add)', { hasText: '자료 없는 지도' }).click(); await sleep(1500); const text = await h.flat(page.locator('main')); check('자료가 없는 지도는 없다고 말하고 자료를 더할 수 있음', text.includes('아직 자료가 없습니다') && await h.button('자료 추가').count() === 1, text)
  })
  await h.step('읽지 못한 지도', async () => {
    errors.push(...app.errors); await app.close(); const own = folder(), root = join(own, 'workspace'), e = engine(root), projectId = crypto.randomUUID(), other = crypto.randomUUID(); await e.call('project.create', { projectId, name: '멀쩡한 지도' }); await e.call('project.create', { projectId: other, name: '손상된 지도' }); await e.close()
    const at = (id) => join(root, 'projects', id.replaceAll('-', ''), 'project.json'), kept = [projectId, other].map((id) => readFileSync(at(id)))
    writeFileSync(at(other), kept[1].subarray(0, 40)); const f = engine(root), list = await f.call('project.list', {}); await f.close(); check('엔진이 읽지 못한 지도를 따로 알려 줌 (대조군)', list.projects.length === 1 && list.unreadable.join() === other)
    app = await launch({ data: own }); h = hands(app); await start(); const lost = () => app.page.getByRole('button', { name: /^읽지 못한 지도/ }), text = await lost().innerText({ timeout: 5000 }).catch(() => ''); check('읽지 못한 지도가 있으면 모든 지도에서 몇 개인지 알림', text.includes('1개') && await app.page.locator('.tile', { hasText: '멀쩡한 지도' }).count() === 1, text || '알리지 않음'); if (text) await h.popup(lost(), '읽지 못한 지도')
    errors.push(...app.errors); await app.close(); writeFileSync(at(projectId), '{'); app = await launch({ data: own }); h = hands(app); await start(); const none = await h.flat(app.page.locator('main')); check('읽을 수 있는 지도가 없어도 처음 쓰는 것처럼 보이지 않음', none.includes('읽지 못한 지도 2개'), none); await app.shot('conditions-읽지 못한 지도')
    ;[projectId, other].forEach((id, index) => writeFileSync(at(id), kept[index])); await lost().click({ timeout: 5000 }); await h.button('다시 읽기').click(); await app.page.locator('.tile', { hasText: '손상된 지도' }).waitFor({ timeout: 10_000 }); check('파일이 돌아오면 다시 읽어 목록에 놓음', await app.page.locator('.tile:not(.add)').count() === 2 && await lost().count() === 0); extra.push(own)
  })
  errors.push(...app.errors); check('화면 오류 없음', errors.length === 0, errors.join(' | ').slice(0, 300))
} finally { await app.close() }
if (asked) {
  const e = engine(store), { projectId, datasetId, relativeTo } = asked.params, { series } = asked
  try {
    const { dates } = (await e.call('project.open', { projectId })).project.datasets.find(({ id }) => id === datasetId), { focus } = await e.call('study.plan', { projectId, datasetId, relativeTo, focus: { row: 400, column: 60 }, period: { measure: 'change', start: dates[0], end: dates.at(-1) } })
    check('기준을 바꿔도 날짜별 이동거리가 엔진의 답과 같음', series.row === 400 && series.column === 60 && dates.length === 40 && JSON.stringify(series.millimetres) === JSON.stringify(focus.series.millimetres), `${series.millimetres.length}일, 마지막 ${series.millimetres.at(-1)} mm`)
  } finally { await e.close() }
}
for (const one of extra) await clean(one); await clean(data); discard(work); finish()
