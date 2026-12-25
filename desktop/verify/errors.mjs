// 오류, 취소, 연결 끊김, 창 닫기, 여러 종류의 파일을 실제 앱과 실제 엔진으로 확인한다.
import { execFileSync } from 'node:child_process'
import { appendFileSync, copyFileSync, cpSync, existsSync, mkdirSync, readdirSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { basename, join } from 'node:path'
import { alive, check, children, clean, dist, finish, folder, launch, plan, sleep } from './app.mjs'
import { discard, fresh } from './assemble.mjs'
import { asked } from './dialogs.mjs'
import { engine } from './engine.mjs'
import { hands } from './hands.mjs'
import { decoy, inputs } from './inputs.mjs'

plan([
  '미끼가 실행되면 표시가 남음 (대조군)', '엔진이 없으면 없는 상태를 보여줌', '상위 폴더의 같은 이름 프로그램을 실행하지 않음', 'SATSONAR_ENGINE_PATH로 지정한 엔진을 씀',
  '깨진 파일을 거절하고 이유를 알려줌', '깨진 파일의 이유에 영어 원문과 전체 경로가 없음', '엔진이 깨진 파일을 따로 구별해 알려 줌 (대조군)', 'TIFF와 ZIP을 각각 거절하고 엔진 진단을 노출하지 않음 (대조군)', '없는 파일은 깨진 파일과 다르게 말함', '없는 파일의 이유에 영어 원문과 전체 경로가 없음', '확장자만 맞는 GeoTIFF와 ZIP도 쉬운 말로 거절', '이전 project.json을 놓으면 열 수 없다고 말하고 고를 파일을 알려줌', '이전 project.json을 창에서 직접 골라도 같은 말을 함', '이전 project.json은 엔진에 보내지 않음', '파일을 고르는 창이 JSON을 열 수 있다고 하지 않음', '거절한 자리에서 알려 준 HDF5를 골라 엶', '속도와 표준편차의 격자가 다르면 그렇게 말함', '지도 없이 놓은 현장 기록은 순서를 알려줌',
  '속도 HDF5를 구분해 엶', '속도 지도를 닫으면 모든 지도', '자료를 여는 중에 취소하면 모든 지도로 돌아옴', '취소한 다음 같은 자료를 다시 열 수 있음', '여는 단추가 하나이고 가려지지 않음', '내 파일로 지도를 엶',
  '읽는 중에는 저장할 수 없고 이유를 말함', '원본을 확인하는 중에 취소하면 아무것도 남지 않음', '저장 도중 취소하면 저장되지 않음', '취소 요청과 취소을 구분', '저장과 취소: 단추와 진행이 같은 자리에서 겹쳐 이어짐', '취소한 지도를 같은 조건으로 다시 저장', '확대한 지도에서 칸을 고름',
  '같은 격자의 다른 GeoTIFF로 바뀌면 값이 실제로 다름 (대조군)', '읽는 사이에 GeoTIFF가 바뀌면 두 파일을 섞지 않고 알림', '바뀐 GeoTIFF를 다시 읽으면 모두 새 파일의 값', '저장한 지도가 읽는 사이에 바뀌면 원본이 아니라 결과가 달라졌다고 알림', '계산 중에 창을 닫으면 묻고 닫지 않음', '계속하기를 누르면 계산이 이어짐', '묻는 사이에 작업이 끝나면 그렇게 바꿔 말함', '작업을 취소하고 닫으면 앱이 끝남', '닫으며 취소한 작업은 취소으로 남음',
  '잘못된 현장 기록을 거절', '잘못된 현장 기록의 이유에 영어 원문과 전체 경로가 없음', '처리 프로그램 미설정을 연결 끊김과 다르게 표시',
  '엔진이 끊기면 화면 값이 이전 것임을 알림', '끊긴 동안 저장할 수 없고 이유를 말함', '다시 연결', '다시 연결한 뒤 저장할 수 있음', '앞 엔진이 끝났다는 알림이 새 엔진의 답보다 늦게 와도 멈췄다고 하지 않음', '새 엔진이 끝난 것은 그대로 알림 (대조군)', '화면 오류 없음', '앱이 강제로 끝나도 엔진이 남지 않음',
  '흉내: 그릴 수 없는 답이 오면 그 카드에만 말하고 나갈 길을 둠', '흉내: 그 뒤에도 지도와 다른 도구를 쓸 수 있음', '흉내: 그리지 못한 까닭이 콘솔에 남음', '흉내: 그리지 못한 채로도 창이 닫힘',
  '화면이 멈춘 채 닫으면 창이 스스로 물음', '기다리면 끝내지 않고, 화면이 돌아오면 하던 대로 닫힘', '멈춘 화면을 닫으면 앱과 엔진이 끝남', '화면 프로그램이 통째로 끝나도 창과 엔진이 닫힘'
])
const engineOf = (app) => children(app.pid).find((item) => item.name === 'SatSonar.Engine.exe')

// 1. 엔진 없음. 상위 폴더의 같은 이름 프로그램을 실행하지 않는다.
{
  const box = fresh('satsonar 엔진 없음 '), place = join(box, '배포 폴더', 'SatSonar')
  mkdirSync(place, { recursive: true })
  for (const name of ['SatSonar.exe', 'contracts', 'examples']) cpSync(join(dist, name), join(place, name), { recursive: true })
  const traps = [box, join(box, '배포 폴더')].flatMap((parent) => [parent, join(parent, 'engine'), join(parent, 'artifacts', 'engine')]).map((where) => { mkdirSync(where, { recursive: true }); return join(where, 'SatSonar.Engine.exe') })
  traps.forEach(decoy)
  execFileSync(traps[0]); check('미끼가 실행되면 표시가 남음 (대조군)', existsSync(`${traps[0]}.ran`)); rmSync(`${traps[0]}.ran`)
  const run = await launch({ exe: join(place, 'SatSonar.exe') }), h = hands(run)
  await h.step('엔진 없음', async () => {
    const title = run.page.getByRole('heading', { name: '계산 엔진을 찾을 수 없습니다' }); await title.waitFor({ timeout: 20_000 }); await h.button('다시 찾기').click(); await sleep(1500); await run.shot('엔진-없음')
    check('엔진이 없으면 없는 상태를 보여줌', await title.isVisible())
    check('상위 폴더의 같은 이름 프로그램을 실행하지 않음', traps.every((trap) => !existsSync(`${trap}.ran`)) && !engineOf(run), `미끼 ${traps.length}개`)
  })
  await run.close(); await clean(run.data)
  // 개발용 환경 변수는 그대로 쓸 수 있다.
  const dev = await launch({ exe: join(place, 'SatSonar.exe'), env: { SATSONAR_ENGINE_PATH: join(dist, 'engine', 'SatSonar.Engine.exe') } }), d = hands(dev)
  await d.step('환경 변수로 지정한 엔진', async () => { await dev.page.getByRole('heading', { name: 'InSAR 시계열과 속도 지도' }).waitFor({ timeout: 30_000 }); check('SATSONAR_ENGINE_PATH로 지정한 엔진을 씀', !!engineOf(dev)) })
  await dev.close(); await clean(dev.data); await sleep(500); discard(box)
}

const { work, folder: files } = inputs(), data = folder(), file = (name) => join(files, name)
for (const extension of ['tif', 'zip']) copyFileSync(file('깨진 파일.h5'), file(`깨진 파일.${extension}`))
let app = await launch({ data }), h = hands(app)
const answered = () => app.page.evaluate(() => { const view = window.chrome.webview; window.__said = []; view.addEventListener('message', (event) => { const text = String(event.data); if (text.includes('"error"')) window.__said.push(text) }) })
/** GeoTIFF 조각을 몇 개만 읽히고 나머지 요청을 붙잡는다. 답은 꾸미지 않는다. */
const holdTiles = (some) => app.page.evaluate((some) => { const view = window.chrome.webview, send = view.postMessage.bind(view); window.__tiles = []; let on = true, passed = 0; view.postMessage = (message) => { if (on && String(message).includes('geotiff.window') && passed++ >= some) window.__tiles.push(message); else send(message) }; window.__free = () => { on = false; window.__tiles.splice(0).forEach((message) => send(message)); view.postMessage = send } }, some)
const trouble = async () => { const box = app.page.locator('.ask .trouble').first(); await box.waitFor({ timeout: 15_000 }); await h.still(); return h.flat(app.page.locator('.ask').first()) }
/** 지도 조각 요청을 잠시 붙잡는다. 답을 꾸미지 않고 시점만 늦춘다. */
const hold = (what) => app.page.evaluate((what) => { const view = window.chrome.webview, send = view.postMessage.bind(view); window.__held = []; let on = true; view.postMessage = (message) => { if (on && JSON.stringify(message).includes(what)) window.__held.push(message); else send(message) }; window.__release = () => { on = false; window.__held.splice(0).forEach((message) => send(message)); view.postMessage = send } }, what)
function diagnosis({ sent, received }, method, path, visible) {
  const frame = (line) => {
    const at = line.indexOf('\t')
    return { ...JSON.parse(line.slice(at + 1)), epoch: line.slice(0, at) }
  }
  const requests = sent.map(frame).filter((r) => r.method === method && r.params?.path === path)
  if (requests.length !== 1 || !requests[0].id) return false
  const replies = received.map(frame).filter((r) => r.epoch === requests[0].epoch && r.id === requests[0].id)
  if (replies.length !== 1 || replies[0].method !== method || replies[0].ok !== false) return false
  const { code, message } = replies[0].error ?? {}
  const flat = (s) => s.normalize('NFKC').replace(/\s+/g, ' ').trim().toLowerCase()
  const shown = flat(visible)
  if (!shown || !shown.includes(flat(basename(path)))) return false
  return code === 'invalid_data' && typeof message === 'string' && !!flat(message)
    && !shown.includes(flat(message)) && !shown.includes(code) && !shown.replaceAll('/', '\\').includes(flat(path).replaceAll('/', '\\'))
}

async function rejectedFile(path, method) {
  await app.page.evaluate(() => {
    const view = window.chrome.webview, send = view.postMessage
    const sent = [], received = []
    const record = (lines, line) => { if (typeof line === 'string' && /^L\d+\t/.test(line)) lines.push(line) }
    const onReply = (event) => record(received, event.data)
    view.addEventListener('message', onReply)
    view.postMessage = (line) => { record(sent, line); return send.call(view, line) }
    window.__endCapture = () => {
      view.removeEventListener('message', onReply)
      view.postMessage = send
      delete window.__endCapture
      return { sent, received }
    }
  })
  let text, frames
  try {
    await h.drop(path)
    await app.page.locator('.which', { hasText: basename(path) }).waitFor()
    text = await trouble()
  } finally {
    frames = await app.page.evaluate(() => window.__endCapture())
  }
  const matched = diagnosis(frames, method, path, text)
  await h.button('닫기').click()
  await app.page.locator('.ask .trouble').first().waitFor({ state: 'hidden' })
  return { text, matched, method }
}

try {
  await h.ready(); await app.page.waitForFunction(() => !document.querySelector('.item[aria-disabled]'), null, { timeout: 30_000 })
  await h.step('깨진 파일', async () => {
    await answered(); await h.drop(file('깨진 파일.h5')); const text = await trouble(), said = await app.page.evaluate(() => window.__said.join(' ')); await app.shot('깨진-파일')
    check('깨진 파일을 거절하고 이유를 알려줌', text.includes('깨진 파일.h5') && text.includes('손상됐습니다'), text); check('깨진 파일의 이유에 영어 원문과 전체 경로가 없음', h.plain(text), text)
    check('엔진이 깨진 파일을 따로 구별해 알려 줌 (대조군)', said.includes('raster_hdf5_decode'), said.slice(0, 160)); await h.button('닫기').click()
    const checks = [await rejectedFile(file('깨진 파일.tif'), 'geotiff.inspect'), await rejectedFile(file('깨진 파일.zip'), 'study.verify')]
    const others = checks.map((item) => item.text)
    check('TIFF와 ZIP을 각각 거절하고 엔진 진단을 노출하지 않음 (대조군)', checks.every((item) => item.matched), checks.map(({ method, matched }) => `${method} ${matched}`).join(', '))
    check('확장자만 맞는 GeoTIFF와 ZIP도 쉬운 말로 거절', others.every((text) => h.plain(text) && text.length > 30), others.join(' / '))
    await h.drop(file('날짜 없는 기록.csv')); const order = await trouble(); check('지도 없이 놓은 현장 기록은 순서를 알려줌', order.includes('대조할 지도를 먼저 여세요'), order); await h.button('닫기').click()
  })
  await h.step('이전 프로젝트', async () => {
    const { page } = app, old = join(work, 'project.json'), right = (text) => /열 수 없습니다/.test(text) && /HDF5나 GeoTIFF/.test(text) && h.plain(text)
    writeFileSync(old, JSON.stringify({ schema: 1, name: '이전 프로젝트', dataset: 'C:\\이전\\timeseries.h5', runs: [] }))
    await page.evaluate(() => { const view = window.chrome.webview, send = view.postMessage.bind(view); window.__sent = []; view.postMessage = (message) => { window.__sent.push(String(message)); send(message) } })
    await h.drop(old); const dropped = await trouble(); await app.shot('이전-프로젝트'); check('이전 project.json을 놓으면 열 수 없다고 말하고 고를 파일을 알려줌', right(dropped), dropped); await h.button('닫기').click()
    await h.dialog(() => h.nav('자료 열기'), old); const picked = await trouble(); check('이전 project.json을 창에서 직접 골라도 같은 말을 함', right(picked) && picked === dropped, picked)
    const sent = await page.evaluate(() => window.__sent), lines = sent.filter((line) => line[0] === 'L'); check('이전 project.json은 엔진에 보내지 않음', !lines.some((line) => line.includes('project.json')), lines.join(' ').slice(0, 200))
    const open = sent.find((line) => line.includes('dialog.open')) ?? ''; check('파일을 고르는 창이 JSON을 열 수 있다고 하지 않음', open.includes('*.h5') && !/json/i.test(open), open.slice(0, 200))
    await h.dialog(() => h.nav('자료 열기'), file('velocity.h5')); await h.settled(); check('거절한 자리에서 알려 준 HDF5를 골라 엶', (await h.flat(page.locator('.app'))).includes('velocity.h5') && await page.locator('.trouble').count() === 0)
    await h.drop(file('어긋난 표준편차.h5')); const uneven = await trouble(); check('속도와 표준편차의 격자가 다르면 그렇게 말함', uneven.includes('표준편차의 격자가 서로 다릅니다') && h.plain(uneven), uneven); await h.button('닫기').click()
  })
  await h.step('속도 지도', async () => {
    const copy = join(work, '옮길 속도.h5'); copyFileSync(file('velocity.h5'), copy); await h.drop(copy); await h.settled(); const text = await h.flat(app.page.locator('.app'))
    check('속도 HDF5를 구분해 엶', text.includes('옮길 속도.h5') && text.includes('mm/년')); await h.nav('모든 지도'); const tile = app.page.locator('.tile:not(.add)', { hasText: '옮길 속도.h5' }); await tile.waitFor(); check('속도 지도를 닫으면 모든 지도', await app.page.locator('.map-canvas').count() === 0)
    renameSync(copy, `${copy}.옮김`); await tile.click(); const gone = await trouble(); await app.shot('없는-파일')
    check('없는 파일은 깨진 파일과 다르게 말함', gone.includes('찾을 수 없습니다') && !gone.includes('손상'), gone); check('없는 파일의 이유에 영어 원문과 전체 경로가 없음', h.plain(gone), gone); await h.button('닫기').click()
  })
  await h.step('여는 중 취소', async () => {
    const copy = join(work, '열다가 그만둘 자료.h5'), { page } = app; copyFileSync(file('넓은 시계열.h5'), copy); await h.drop(copy); await h.button('지도 열기').waitFor({ timeout: 20_000 }); await h.still(); await h.button('지도 열기').click(); await h.button('취소').click({ timeout: 5000 }); await sleep(2500)
    const text = await h.flat(page.locator('main')); await app.shot('여는-중-취소'); check('자료를 여는 중에 취소하면 모든 지도로 돌아옴', text.startsWith('모든 지도') && await page.locator('.ask, .trouble').count() === 0, text.slice(0, 120))
    await h.openSeries(copy); check('취소한 다음 같은 자료를 다시 열 수 있음', (await h.flat(page.locator('.name'))).startsWith('열다가 그만둘 자료')); await h.nav('모든 지도'); await h.still()
  })
  await h.step('넓은 시계열', async () => {
    await h.openSeries(file('넓은 시계열.h5'), async () => { const add = h.button('지도 열기'); await h.still(); check('여는 단추가 하나이고 가려지지 않음', await add.count() === 1 && await add.evaluate((e) => { const r = e.getBoundingClientRect(); return e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)) })) })
    check('내 파일로 지도를 엶', (await h.flat(app.page.locator('.name'))).startsWith('넓은 시계열') && !(await h.flat(app.page.locator('.name'))).includes('가상'))
  })
  await h.step('읽는 중 저장', async () => {
    await hold('analysis.previewBatch'); await h.radio('기간 이동거리').click(); await sleep(700); const button = h.button('지도 저장'), why = await button.getAttribute('data-tip'); await button.click({ force: true }); await sleep(400)
    check('읽는 중에는 저장할 수 없고 이유를 말함', await button.getAttribute('aria-disabled') === 'true' && !!why && await app.page.locator('.save.busy').count() === 0, why); await app.page.evaluate(() => window.__release()); await h.settled()
  })
  const records = async () => { await h.nav('기록'); await app.page.locator('.records li').first().waitFor(); return app.page.locator('.records li').allInnerTexts() }
  await h.step('취소와 다시 하기', async () => {
    const cancel = app.page.locator('.save.busy').getByRole('button', { name: '취소' }), busy = (text) => app.page.locator('.save.busy', { hasText: text }).waitFor({ timeout: 15_000 })
    await app.page.evaluate(() => { window.__rows = []; document.addEventListener('transitionend', ({ target, propertyName }) => { if (propertyName === 'opacity' && target.matches('.swap > *') && target.querySelector(':scope > .save')) window.__rows.push(`${target.querySelector('.busy') ? '진행' : '단추'} ${getComputedStyle(target).opacity}`) }, true) })
    await h.button('지도 저장').click(); await busy('원본을 확인하고 있습니다'); await sleep(400); await cancel.click(); await h.button('지도 저장').waitFor({ timeout: 20_000 }); await sleep(3000)
    const rows = await app.page.evaluate(() => window.__rows); check('저장과 취소: 단추와 진행이 같은 자리에서 겹쳐 이어짐', ['단추 0', '진행 1', '진행 0', '단추 1'].every((one) => rows.includes(one)), rows.join(', ')); const quiet = await app.page.locator('.controls .trouble').count() === 0 && await app.page.locator('[aria-label="저장 완료"]').count() === 0; await h.nav('기록'); await sleep(400); check('원본을 확인하는 중에 취소하면 아무것도 남지 않음', quiet && await app.page.locator('.records li').count() === 0); await h.nav('지도')
    await h.button('지도 저장').click(); await busy('저장하고 있습니다'); await cancel.click()
    const seen = new Set(); for (let i = 0; i < 1500; i++) { const text = await app.page.locator('.controls').innerText(); if (text.includes('멈추고 있습니다')) seen.add('멈추고 있습니다'); if (await h.button('지도 저장').isVisible()) break; await sleep(20) }
    await sleep(500); check('저장 도중 취소하면 저장되지 않음', await h.button('지도 저장').isVisible() && await app.page.locator('[aria-label="저장 완료"]').count() === 0)
    const [first] = await records(); check('취소 요청과 취소을 구분', seen.has('멈추고 있습니다') && first.includes('취소'), `${[...seen].join()} → ${first.replace(/\n/g, ' ')}`)
    await h.nav('지도'); await h.save(); await h.settled(); check('취소한 지도를 같은 조건으로 다시 저장', (await records())[0].startsWith('기간 이동거리') && !(await records())[0].includes('취소')); await h.nav('지도')
  })
  await h.step('확대와 끌기', async () => {
    await h.nav('지도'); const { page } = app, box = await page.locator('.map-canvas').boundingBox(), [x, y] = [box.x + box.width * 0.35, box.y + box.height * 0.45]
    await page.mouse.move(x, y); for (let i = 0; i < 8; i++) { await page.mouse.wheel(0, -240); await sleep(40) }
    await page.mouse.down(); for (let i = 0; i < 10; i++) { await page.mouse.move(x + i * 9, y + i * 4); await sleep(16) } await page.mouse.up(); await sleep(900); await page.mouse.click(x, y); await sleep(1200)
    check('확대한 지도에서 칸을 고름', /^\d+행 \d+열/.test(await h.flat(h.summary.locator('h2'))), await h.flat(h.summary.locator('h2')))
  })
  await h.step('계산 중 창 닫기', async () => {
    const { page } = app, ask = page.getByRole('dialog', { name: '아직 작업하고 있습니다' }).or(page.locator('dialog[open]')).first()
    await h.radio('연평균 속도').click(); await h.settled(); await h.button('지도 저장').click(); await page.locator('.save.busy').waitFor({ timeout: 10_000 }); app.closeWindow(); await ask.waitFor({ timeout: 10_000 }); await sleep(300); await app.shot('닫을지-묻기')
    check('계산 중에 창을 닫으면 묻고 닫지 않음', (await h.flat(ask)).includes('아직 작업하고 있습니다') && alive(app.pid), await h.flat(ask)); await h.button('계속하기').click(); await page.locator('[aria-label="저장 완료"]').waitFor({ timeout: 90_000 }); check('계속하기를 누르면 계산이 이어짐', alive(app.pid))
    await page.keyboard.press('Control+z'); await h.settled(); await h.radio('연평균 속도').click(); await h.settled(); await page.getByRole('slider', { name: '시작일' }).focus(); await page.keyboard.press('ArrowRight'); await h.settled(); await h.button('지도 저장').click(); await page.locator('.save.busy').waitFor({ timeout: 10_000 }); app.closeWindow(); await ask.waitFor({ timeout: 10_000 })
    await page.getByRole('heading', { name: '작업이 끝났습니다' }).waitFor({ timeout: 90_000 }); check('묻는 사이에 작업이 끝나면 그렇게 바꿔 말함', !(await h.flat(ask)).includes('아직 작업') && alive(app.pid), await h.flat(ask)); await h.button('계속하기').click()
    await h.radio('누적 이동거리').click(); await h.settled(); await h.button('지도 저장').click(); await page.locator('.save.busy', { hasText: '저장하고 있습니다' }).waitFor({ timeout: 10_000 }); app.closeWindow(); await ask.waitFor({ timeout: 10_000 }); await h.button('작업을 취소하고 닫기').click()
    check('작업을 취소하고 닫으면 앱이 끝남', await app.ended(30_000)); await app.close()
    app = await launch({ data }); h = hands(app); await app.page.locator('.tile:not(.add)', { hasText: '넓은 시계열' }).click({ timeout: 30_000 }); await h.settled(); const [first] = await records(); check('닫으며 취소한 작업은 취소으로 남음', first.startsWith('누적 이동거리') && /취소|중단/.test(first), first.replace(/\n/g, ' '))
  })
  await h.step('읽는 사이에 바뀐 GeoTIFF', async () => {
    const { page } = app, own = join(work, '바뀌는 지도.tif'), box = page.locator('.on-map .trouble'), all = readdirSync(join(data, 'workspace'), { recursive: true }).filter((name) => /map\.tif$/.test(name)).map((name) => join(data, 'workspace', name)), e = engine(join(work, '대조')), at = async (path, row, column) => (await e.call('geotiff.window', { path, window: { row, column, height: 1, width: 1 } })).values[0]
    // 첫 조각의 칸과 마지막 조각의 칸. 두 파일은 같은 자료의 기간 이동거리와 연평균 속도라 격자가 같다.
    const cells = [[200, 40], [1000, 1500]], files = []; for (const path of all) { const info = await e.call('geotiff.inspect', { path }); files.push({ path, unit: info.unit, values: await Promise.all(cells.map((cell) => at(path, ...cell))) }) }
    const a = files.find(({ unit }) => unit === 'mm'), b = files.find(({ unit }) => unit !== 'mm'), shown = (text) => Number(text.split(' ')[0].replace('−', '-').replaceAll(',', '')), near = (text, value) => Math.abs(shown(text) - value) < 0.00501
    check('같은 격자의 다른 GeoTIFF로 바뀌면 값이 실제로 다름 (대조군)', cells.every((_, i) => Math.abs(a.values[i] - b.values[i]) > 0.02), JSON.stringify([a.values, b.values])); await e.close()
    copyFileSync(a.path, own); await holdTiles(2); await h.drop(own); await page.waitForFunction(() => window.__tiles.length > 0, null, { timeout: 15_000 }); await sleep(800); copyFileSync(b.path, own); await page.evaluate(() => window.__free()); const said = await box.waitFor({ timeout: 10_000 }).then(() => h.flat(box), () => ''); await app.shot('errors-읽는 사이에 바뀐 파일')
    check('읽는 사이에 GeoTIFF가 바뀌면 두 파일을 섞지 않고 알림', said.includes('읽는 사이에 파일이 바뀌었습니다') && h.plain(said), said || '알리지 않음')
    if (said) await h.button('다시 읽기').click(); await h.settled(); const values = []; for (const cell of cells) values.push(await h.cell(...cell)); check('바뀐 GeoTIFF를 다시 읽으면 모두 새 파일의 값', values.every((text, i) => near(text, b.values[i])) && await box.count() === 0, `${values.join(' / ')}, 새 파일 ${b.values.join(' / ')}`)
    await h.nav('모든 지도'); await page.locator('.tile:not(.add)', { hasText: '넓은 시계열' }).click(); await h.settled(); await holdTiles(2); await h.radio('연평균 속도').click(); await page.waitForFunction(() => window.__tiles.length > 0, null, { timeout: 15_000 }).catch(() => {}); await sleep(800); const [held] = await page.evaluate(() => window.__tiles), reading = held && JSON.parse(held.slice(held.indexOf('\t'))).params.path; if (reading) appendFileSync(reading, 'x'); await page.evaluate(() => window.__free()); const saved = await box.waitFor({ timeout: 10_000 }).then(() => h.flat(box), () => '')
    check('저장한 지도가 읽는 사이에 바뀌면 원본이 아니라 결과가 달라졌다고 알림', saved.includes('저장한 결과 파일이 바뀌었습니다') && await h.button('다시 계산하기').isVisible(), saved || '알리지 않음'); if (saved) await h.button('다시 계산하기').click(); await h.settled()
  })
  await h.step('잘못된 현장 기록', async () => {
    // 다시 연 지도는 마지막에 보던 누적 이동거리다. 현장 대조는 기간이 있는 지도로 한다.
    await h.nav('지도'); await h.radio('연평균 속도').click(); await h.settled(); await h.drop(file('날짜 없는 기록.csv')); const box = h.summary.locator('.trouble'); await box.waitFor({ timeout: 15_000 }); await sleep(300); const text = await h.flat(box); await app.shot('잘못된-현장-기록')
    check('잘못된 현장 기록을 거절', (await app.page.getByLabel('현장 기록 (CSV, Excel)').inputValue()) === '날짜 없는 기록.csv' && text.length > 20, text); check('잘못된 현장 기록의 이유에 영어 원문과 전체 경로가 없음', h.plain(text), text)
  })
  await h.step('처리 프로그램', async () => { await h.nav('위성자료'); await h.radio('시계열 만들기').click(); await sleep(600); const text = await h.flat(app.page.locator('.pane')); await app.shot('처리-프로그램-없음'); check('처리 프로그램 미설정을 연결 끊김과 다르게 표시', !text.includes('끊') && text.includes('MintPy가 설치된 Python이 필요합니다'), text.slice(0, 160)) })
  await h.step('연결 끊김', async () => {
    const { page } = app; await h.nav('모든 지도'); await page.locator('.tile:not(.add)', { hasText: '넓은 시계열' }).click(); await h.settled(); const start = page.getByRole('slider', { name: '시작일' }); await start.focus(); await page.keyboard.press('ArrowRight'); await h.settled()
    const before = engineOf(app); process.kill(before.pid); const cut = page.locator('.cut'); await cut.waitFor({ timeout: 10_000 }); await sleep(500); await app.shot('엔진-끊김'); check('엔진이 끊기면 화면 값이 이전 것임을 알림', (await h.flat(cut)).includes('마지막으로 읽은 값') && h.plain(await h.flat(cut)), await h.flat(cut))
    const save = h.button('지도 저장'), why = await save.getAttribute('data-tip'); await save.click({ force: true }); await sleep(400); check('끊긴 동안 저장할 수 없고 이유를 말함', await save.getAttribute('aria-disabled') === 'true' && !!why && await page.locator('.save.busy, [aria-label="저장 완료"]').count() === 0, why)
    await h.button('다시 연결').click(); await cut.waitFor({ state: 'hidden', timeout: 30_000 }); await sleep(800); check('다시 연결', engineOf(app)?.pid !== before.pid && !!engineOf(app))
    await h.settled(); await h.save(); check('다시 연결한 뒤 저장할 수 있음', await page.locator('[aria-label="저장 완료"]').isVisible())
    await page.addInitScript(() => {
      const view = window.chrome?.webview; if (!view) return
      const listen = view.addEventListener.bind(view); window.__late = []
      view.addEventListener = (kind, listener) => listen(kind, (event) => { if (kind === 'message' && String(event.data).includes('"event":"engine.exit"')) { window.__late.push(event.data); setTimeout(() => listener(event), window.__wait ?? 40) } else listener(event) })
    })
    const old = engineOf(app).pid; await page.reload(); await page.waitForFunction(() => window.__late?.length, null, { timeout: 20_000 }); await sleep(2500); await h.ready(); const now = engineOf(app)?.pid; check('앞 엔진이 끝났다는 알림이 새 엔진의 답보다 늦게 와도 멈췄다고 하지 않음', !!now && now !== old && !/멈췄습니다|끊겼습니다/.test(await h.flat(page.locator('body'))), `엔진 ${old} → ${now}`)
    process.kill(now); await page.getByText('계산 엔진이 멈췄습니다').first().waitFor({ timeout: 10_000 }); check('새 엔진이 끝난 것은 그대로 알림 (대조군)', true); await h.button('다시 연결').or(h.button('다시 읽기')).first().click(); await h.ready()
  })
  check('화면 오류 없음', app.errors.length === 0, app.errors.join(' | ').slice(0, 300))
} finally {
  const engine = engineOf(app)
  app.kill(); await sleep(1500); check('앱이 강제로 끝나도 엔진이 남지 않음', !!engine && !alive(engine.pid))
}
await clean(data); await sleep(300); discard(work)

// 화면이 무너지거나 멈춰도 창은 닫을 수 있어야 한다. 무너짐은 계약에 맞지 않는 답을 흉내 내어 만든다. 앱이 어떤 답에도 버티는지 보려는 것이라 엔진이 실제로 하는 답은 아니다.
const begin = async () => { const run = await launch(), t = hands(run); await t.ready(); await run.page.waitForFunction(() => !document.querySelector('.item[aria-disabled]'), null, { timeout: 30_000 }); return [run, t] }
const end = async (run) => { run.kill(); await run.ended(); await run.close(); await clean(run.data) }
const gone = async (run, engine) => { const ended = await run.ended(20_000); await sleep(1000); return ended && !!engine && !alive(engine.pid) }
{
  const [run, t] = await begin(), { page } = run
  try {
    await t.step('그릴 수 없는 답', async () => {
      await t.button('예제 열기').click(); await t.settled(); await t.nav('비탈면'); await t.pick('A', [0, 3]); await t.pick('B', [0, 0]); await page.getByLabel('위성 입사각').fill('60'); await page.getByRole('checkbox', { name: /수평 이동은/ }).check()
      await page.evaluate(() => { const parse = JSON.parse; JSON.parse = (...all) => { const value = parse(...all); for (const strip of value?.result?.result?.strips ?? []) delete strip.epochs; return value } }); await t.button('비탈면 계산하기').click()
      const box = page.locator('.card.summary .trouble'), shown = await box.waitFor({ timeout: 15_000 }).then(() => true, () => false), text = shown ? await t.flat(box) : await page.evaluate(() => document.body.innerText.trim().slice(0, 80) || '화면이 비었음'); await run.shot('그리지-못함')
      check('흉내: 그릴 수 없는 답이 오면 그 카드에만 말하고 나갈 길을 둠', shown && text.includes('이 내용을 표시하지 못했습니다') && await page.locator('.map-canvas').isVisible(), text)
      if (shown) { await t.button('닫기').click(); await t.settled(); const value = await t.cell(1, 2); await t.nav('구역'); await t.button('구역 나누기').waitFor({ timeout: 5000 }); check('흉내: 그 뒤에도 지도와 다른 도구를 쓸 수 있음', value.startsWith('−517.4'), value); await t.nav('비탈면'); await box.waitFor({ timeout: 10_000 }) }
      check('흉내: 그리지 못한 까닭이 콘솔에 남음', run.errors.some((text) => text.includes('TypeError')), run.errors.join(' ').slice(0, 120))
    })
    const engine = engineOf(run); run.closeWindow(); check('흉내: 그리지 못한 채로도 창이 닫힘', await gone(run, engine))
  } finally { await end(run) }
}
/** 화면을 정한 시간만큼 실제로 멈춘다. */
const freeze = (run, ms) => run.page.evaluate((ms) => { setTimeout(() => { for (const until = Date.now() + ms; Date.now() < until;); }, 20) }, ms)
{
  const [run, t] = await begin()
  try { await t.step('멈춘 화면에서 기다리기', async () => {
    await freeze(run, 15_000); await sleep(200); run.closeWindow(); const says = await asked(run.pid, '기다리기'); check('화면이 멈춘 채 닫으면 창이 스스로 물음', says.some((text) => text.includes('화면이 응답하지 않습니다')) && says.includes('닫기'), says.join(' / '))
    const engine = engineOf(run); await sleep(1500); check('기다리면 끝내지 않고, 화면이 돌아오면 하던 대로 닫힘', says.length > 0 && alive(run.pid) && !!engine && await gone(run, engine))
  }) } finally { await end(run) }
}
{
  const [run, t] = await begin()
  try { await t.step('멈춘 화면 닫기', async () => { const engine = engineOf(run); await freeze(run, 120_000); await sleep(200); run.closeWindow(); const says = await asked(run.pid, '닫기'); check('멈춘 화면을 닫으면 앱과 엔진이 끝남', says.length > 0 && await gone(run, engine), says.join(' / ')) }) }
  finally { await end(run) }
}
{
  const [run, t] = await begin()
  try { await t.step('끝난 화면 프로그램', async () => { const engine = engineOf(run), view = children(run.pid).find(({ name }) => name === 'msedgewebview2.exe'); process.kill(view.pid); await sleep(1500); run.closeWindow(); await asked(run.pid, '닫기', 6).catch(() => {}); check('화면 프로그램이 통째로 끝나도 창과 엔진이 닫힘', await gone(run, engine)) }) }
  finally { await end(run) }
}
finish()
