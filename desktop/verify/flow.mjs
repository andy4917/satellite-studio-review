// 핵심 흐름을 실제 앱과 실제 엔진으로 확인한다. 앱을 닫은 뒤 같은 저장 폴더를 엔진으로 직접 열어, 화면이 보인 값을 저장된 결과와 대조한다.
import { createHash } from 'node:crypto'
import { copyFileSync, existsSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { alive, check, children, clean, dist, finish, launch, plan, sleep } from './app.mjs'
import { engine as direct } from './engine.mjs'
import { comparisonMetrics, hands } from './hands.mjs'
import { observeSource, savedMap } from './changed-source.mjs'

plan([
  '엔진이 앱 옆에서 숨은 자식 프로세스로 실행됨', '저장된 지도가 없으면 시작 안내를 보여줌', '예제를 열면 가상 자료라고 밝힘',
  '0행 3열의 연평균 속도', '값 없는 칸이 4칸', '관측된 0은 0으로 읽힘', '값이 없는 칸은 0이 아니라 이유로 읽힘', '표가 0과 값 없는 이유를 구분',
  '마지막 관측일까지 −30 mm', '저장하면 저장 완료으로 바뀜', '조건을 바꾸면 저장 완료이 아니라고 표시', '되돌리면 다시 저장 완료으로 표시',
  '기준점을 바꾸면 그 칸이 0이 됨', '기준점을 바꾼 사실을 표시', '원래 기준점으로 돌아옴',
  '빠진 입력의 이유를 알려줌', '현장 대조의 RMSE와 날짜 수', '보간값을 뺀 사실을 표시', '비탈면 결과', '비탈면 결과가 안전 판단이 아님을 밝힘', '비탈면: A를 고르면 이어서 B를 고르게 함', '비탈면: 다시 계산할 때 앞의 조건에서 시작', '현장 대조: 같은 파일에 답한 것을 다시 묻지 않음', '구역을 나누기 전에는 경계가 없음', '구역 경계를 지도에 그림', '구역: 그래프가 꺾이는 곳으로 바로 나눔', '구역: 나누기 전의 비교를 잠깐 보였다 바꾸지 않음', '침하판 위치',
  '모든 작업이 기록에 남음', '기록을 누르면 그 결과가 열림', '화면 오류 없음', '앱을 닫으면 엔진도 끝남',
  '저장된 지도의 값이 화면과 같음', '저장된 대조가 화면과 같음', '저장된 비탈면이 화면과 같음', '저장된 구역이 화면과 같음', '저장된 침하판 위치가 화면과 같음',
  '다시 켜면 지도가 있음', '다시 열면 마지막 저장한 조건으로 열림', '다시 열어도 기록이 남음', '바뀌지 않은 예제 사본은 다시 씀', '고친 예제 파일을 덮어쓰지 않음', '새 예제는 별도 사본에서 시작', '이전 예제가 모두 남고 이름으로 구분됨', '이전 예제의 기록이 남음', '원본이 바뀐 사실을 알림', '원본이 바뀌면 저장할 수 없음', '변경된 원본의 내보내기 거부와 기존 결과 보존'
])
const hash = (path) => createHash('sha256').update(readFileSync(path)).digest('hex')
const app = await launch(), { data } = app, h = hands(app), { page, button, radio, nav, summary, controls, flat, line, cell, spot, step } = h
let engine, original; const shown = {}
const boundaryPixel = async () => {
  await h.still()
  const [left, y] = await spot(0, 0, 2, 4), [right] = await spot(0, 1, 2, 4)
  // The hover outline shares the boundary canvas. Leave the map before sampling.
  await page.mouse.move(right, y)
  await page.mouse.move(0, 0)
  return page.evaluate(async ([x, y]) => {
    await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))
    const canvas = window.__layers().at(-1), box = canvas.getBoundingClientRect()
    const px = Math.round((x - box.left) * canvas.width / box.width)
    const py = Math.round((y - box.top) * canvas.height / box.height)
    if (px < 0 || py < 0 || px >= canvas.width || py >= canvas.height) throw Error('BOUNDARY_OUTSIDE_MAP')
    return [...canvas.getContext('2d').getImageData(px, py, 1, 1).data]
  }, [(left + right) / 2, y + 30])
}
try {
  await step('첫 화면', async () => {
    await h.ready(); await page.waitForFunction(() => !document.querySelector('.item[aria-disabled]'), null, { timeout: 30_000 })
    engine = children(app.pid).find((item) => item.name === 'SatSonar.Engine.exe')
    check('엔진이 앱 옆에서 숨은 자식 프로세스로 실행됨', engine?.path?.toLowerCase() === join(dist, 'engine', 'SatSonar.Engine.exe').toLowerCase())
    check('저장된 지도가 없으면 시작 안내를 보여줌', await page.getByRole('heading', { name: 'InSAR 시계열과 속도 지도' }).isVisible())
  })
  await step('예제 지도', async () => {
    await button('예제 열기').click(); await h.settled()
    check('예제를 열면 가상 자료라고 밝힘', (await flat(page.locator('.name'))).includes('가상 자료'))
    shown.velocity = await cell(0, 3); check('0행 3열의 연평균 속도', shown.velocity.startsWith('−304.4 mm/년'), shown.velocity)
    check('값 없는 칸이 4칸', await line('값 없는 칸') === '4', await line('값 없는 칸'))
    const zero = await cell(0, 0); check('관측된 0은 0으로 읽힘', zero.startsWith('0.0 mm/년') && !zero.includes('없'), zero)
    const none = await cell(0, 1); check('값이 없는 칸은 0이 아니라 이유로 읽힘', none.startsWith('값 없음') && none.length > 8 && !/^[+−]?\d/.test(none), none)
    await button('표로 보기').click(); const table = await flat(page.getByRole('table', { name: /표$/ })); check('표가 0과 값 없는 이유를 구분', /0행 0열 0\.00/.test(table) && /0행 1열 관측일 연결 끊김/.test(table) && /0행 2열 간섭쌍 없음/.test(table) && /1행 1열 관측일 부족/.test(table), table.slice(0, 160)); await button('지도로 보기').click()
    await radio('기간 이동거리').click(); await h.settled(); shown.change = await cell(0, 3); check('마지막 관측일까지 −30 mm', shown.change.startsWith('−30.0 mm'), shown.change); await radio('연평균 속도').click(); await h.settled()
  })
  await step('저장과 되돌리기', async () => {
    await h.save(); check('저장하면 저장 완료으로 바뀜', await page.locator('[aria-label="저장 완료"]').isVisible() && await page.locator('.save button[aria-label=내보내기]').getAttribute('aria-haspopup') === 'dialog')
    await radio('기간 이동거리').click(); await h.settled(); check('조건을 바꾸면 저장 완료이 아니라고 표시', await button('지도 저장').isVisible() && await page.locator('[aria-label="저장 완료"]').count() === 0)
    await page.keyboard.press('Control+z'); await h.settled(); check('되돌리면 다시 저장 완료으로 표시', await page.locator('[aria-label="저장 완료"]').isVisible() && await radio('연평균 속도').getAttribute('aria-checked') === 'true')
  })
  await step('기준점', async () => {
    await controls.locator('.line', { hasText: '기준점' }).click(); await button('지도에서 기준점 고르기').click(); await page.locator('.picking-bar').waitFor(); await page.mouse.click(...await spot(0, 3, 2, 4)); await h.settled()
    const now = await cell(0, 3); check('기준점을 바꾸면 그 칸이 0이 됨', now.startsWith('0.0 mm/년'), now); check('기준점을 바꾼 사실을 표시', (await line('기준점')).startsWith('0행 3열'), await line('기준점'))
    await page.keyboard.press('Control+z'); await h.settled(); check('원래 기준점으로 돌아옴', (await line('기준점')).startsWith('0행 0열') && (await cell(0, 3)).startsWith('−304.4'))
  })
  await step('현장 대조', async () => {
    await nav('현장 대조'); const go = button('대조하기'); await go.waitFor(); const why = await go.getAttribute('data-tip'); check('빠진 입력의 이유를 알려줌', await go.getAttribute('aria-disabled') === 'true' && /현장 기록/.test(why), why)
    await button('예제 현장 기록 사용하기').click(); await page.getByLabel('위성 입사각').waitFor(); await go.click(); await button('CSV로 내보내기').waitFor({ timeout: 30_000 }); await sleep(400)
    shown.compare = await comparisonMetrics(summary)
    check('현장 대조의 RMSE와 날짜 수', shown.compare.rmse === 1.29 && shown.compare.count === 3, JSON.stringify(shown.compare))
    const pairs = await h.popup(summary.locator('.line', { hasText: '날짜별 값' }), '날짜별 침하량'); await button('조건 바꾸기').click(); await page.getByLabel('위성 입사각').waitFor(); await sleep(400); const again = [await page.getByLabel('위성 입사각').inputValue(), await page.getByRole('checkbox', { name: /수평 이동은/ }).isChecked(), await go.getAttribute('aria-disabled')]; check('현장 대조: 같은 파일에 답한 것을 다시 묻지 않음', again.join() === '60,true,', again.join()); check('보간값을 뺀 사실을 표시', /제외한 현장값: 계산으로 채운 값 1건/.test(pairs), pairs.slice(-60))
  })
  await step('비탈면', async () => {
    await nav('비탈면'); await h.pick('A', [0, 3]); const asks = page.locator('.picking-bar'); check('비탈면: A를 고르면 이어서 B를 고르게 함', await asks.count() === 1 && (await asks.innerText()).includes('아래쪽 B 고르기')); await h.pick('B', [0, 0])
    await page.getByLabel('위성 입사각').fill('60'); await page.getByRole('checkbox', { name: /수평 이동은/ }).check(); await button('비탈면 계산하기').click(); await summary.locator('.big').waitFor({ timeout: 30_000 })
    shown.slope = await flat(summary.locator('.reading')); check('비탈면 결과', shown.slope.startsWith('−60.0 mm') && shown.slope.includes('B 대비 A가 내려갔습니다'), shown.slope)
    await button('조건 바꾸기').click(); await page.getByLabel('위성 입사각').waitFor(); const kept = await flat(summary), angle = await page.getByLabel('위성 입사각').inputValue(), held = await page.getByRole('checkbox', { name: /수평 이동은/ }).isChecked(); check('비탈면: 다시 계산할 때 앞의 조건에서 시작', /A 0행 3열/.test(kept) && /B 0행 0열/.test(kept) && angle === '60' && held, `${kept} ${angle}`); await button('이전 결과로').click(); await summary.locator('.big').waitFor()
    const basis = await h.popup(summary.locator('.line', { hasText: '적용한 가정' }), '적용한 가정'); check('비탈면 결과가 안전 판단이 아님을 밝힘', basis.includes('안전 판정 아님') && !/[a-z]{4,} [a-z]{3,}/i.test(basis), basis.slice(0, 200))
  })
  await step('구역', async () => {
    await nav('구역'); await sleep(400); const before = await boundaryPixel(); check('구역을 나누기 전에는 경계가 없음', before[3] === 0, before.join())
    await page.evaluate(() => { const seen = window.__cards = []; const look = () => { if (window.__cards !== seen) return; const counts = document.querySelector('.summary .counts'), says = !counts ? '조건' : counts.querySelector('[aria-checked=true]') ? '나눈 결과' : '고르기 전'; if (seen.at(-1) !== says) seen.push(says); requestAnimationFrame(look) }; look() })
    await button('구역 나누기').click(); await button('침하판 위치 찾기').waitFor({ timeout: 30_000 }); await sleep(400); const cards = await page.evaluate(() => { const seen = window.__cards; window.__cards = null; return seen }); check('구역: 나누기 전의 비교를 잠깐 보였다 바꾸지 않음', cards.join() === '조건,나눈 결과', cards.join(' → ')); shown.split = await page.locator('.counts [aria-checked=true]').textContent(); const after = await boundaryPixel(); check('구역 경계를 지도에 그림', after[3] > 200, `${before.join()} → ${after.join()}`)
    shown.regions = await flat(summary); await summary.locator('.line', { hasText: '침하판 반경' }).click(); await page.getByRole('dialog', { name: '조건' }).getByLabel('침하판 반경').fill('30'); await page.keyboard.press('Escape'); await button('침하판 위치 찾기').click(); await button('다시 찾기').waitFor({ timeout: 60_000 }); await sleep(400); shown.plates = await flat(summary); check('침하판 위치', /\d+ 곳/.test(shown.plates) && shown.plates.includes('30 m'), shown.plates.slice(0, 80))
  })
  await step('기록', async () => {
    await nav('기록'); const rows = page.locator('.records li'); await rows.first().waitFor(); const names = await rows.allInnerTexts(); check('모든 작업이 기록에 남음', names.length === 6 && ['침하판 위치', `구역 ${shown.split}개`, '구역 수 비교', '비탈면', '현장 대조', '연평균 속도'].every((name, i) => names[i].startsWith(name)), names.map((name) => name.split('\n')[0]).join(', '))
    await rows.filter({ hasText: /^비탈면/ }).click(); await summary.locator('.big').waitFor({ timeout: 10_000 }); check('기록을 누르면 그 결과가 열림', (await flat(summary.locator('.reading'))) === shown.slope)
  })
  check('화면 오류 없음', app.errors.length === 0, app.errors.join(' | ').slice(0, 300))
} finally { await app.close() }
check('앱을 닫으면 엔진도 끝남', engine && !alive(engine.pid))

await step('저장된 결과와 대조', async () => {
  const e = direct(join(data, 'workspace')), { call } = e
  try {
    const project = (await call('project.list')).projects[0], { jobs } = await call('job.list', { projectId: project.id }), of = (process, test = () => true) => jobs.find((job) => job.process === process && test(job)), base = (job) => ({ projectId: project.id, jobId: job.id })
    const map = of('study.run'), files = await call('job.results', base(map)), tif = files.products.find((item) => item.artifact.name === 'map.tif').path, value = (await call('geotiff.window', { path: tif, window: { row: 0, column: 3, height: 1, width: 1 } })).values[0]
    original = await savedMap(join(data, 'workspace'), call, map, jobs)
    check('저장된 지도의 값이 화면과 같음', shown.velocity.startsWith(`−${Math.abs(value).toFixed(1)}`), value)
    const survey = await call('result.comparison', base(of('study.compare'))), station = survey.stations[0]
    const rms = Math.sqrt(station.pairs.reduce((sum, pair) => sum + (pair.satelliteDownMm - pair.measuredDownMm) ** 2, 0) / station.pairs.length)
    check('저장된 대조가 화면과 같음', Math.abs(rms - station.rmseMm) < 1e-8 &&
      shown.compare.rmse === Number(station.rmseMm.toFixed(2)) && shown.compare.count === station.pairs.length, JSON.stringify({ ...shown.compare, rms }))
    const slope = await call('result.slope', base(of('analysis.slope'))), change = slope.result.strips[0].epochs.at(-1).metrics.heightChangeMeters * 1000; check('저장된 비탈면이 화면과 같음', change < 0 && shown.slope.startsWith(`−${Math.abs(change).toFixed(1)} mm`), change)
    const regions = await call('result.regions', base(of('analysis.regions', (job) => job.parameters.k))), sizes = regions.selected.blocks.flatMap((block) => block.groupSizes); check('저장된 구역이 화면과 같음', shown.regions.includes(`${regions.validCells}칸, ${regions.selected.k}구역 (`) && shown.regions.includes(`최소 ${Math.min(...sizes)}, 최대 ${Math.max(...sizes)}`), JSON.stringify(sizes))
    const { scores } = regions, [head, tail] = [scores[0], scores.at(-1)], below = scores.map(({ k, sse }) => head.sse + (tail.sse - head.sse) * (k - head.k) / (tail.k - head.k || 1) - sse), bend = scores[below.indexOf(Math.max(...below))].k; check('구역: 그래프가 꺾이는 곳으로 바로 나눔', Number(shown.split) === bend && regions.selected.k === bend, `${shown.split}구역, 직선 아래 ${below.map((value) => value.toFixed(2)).join()}`)
    const plates = (await call('result.plates', base(of('analysis.plates')))).layouts[0]; check('저장된 침하판 위치가 화면과 같음', shown.plates.includes(`${plates.stations.length} 곳`) && shown.plates.includes(plates.coverageComplete ? `${plates.cells}칸 모두 포함` : `${plates.coveredCount}칸 포함`), `${plates.stations.length}곳, ${plates.coveredCount}/${plates.cells}`)
  } finally { await e.close() }
})

const example = join(data, 'examples', '1'), intact = hash(join(example, 'network', 'timeseries.h5'))
{
  const again = await launch({ data }), g = hands(again)
  try {
    await g.step('다시 켜기', async () => {
      await again.page.locator('.tile:not(.add)').first().waitFor({ timeout: 30_000 }); check('다시 켜면 지도가 있음', await again.page.locator('.tile:not(.add)').count() === 1)
      await again.page.locator('.tile:not(.add)').first().click(); await g.settled(); await again.page.locator('[aria-label="저장 완료"]').waitFor({ timeout: 10_000 }); check('다시 열면 마지막 저장한 조건으로 열림', await g.radio('연평균 속도').getAttribute('aria-checked') === 'true')
      await g.nav('기록'); check('다시 열어도 기록이 남음', await again.page.locator('.records li').count() === 6)
      await g.nav('모든 지도'); await g.button('예제 열기').click(); await g.settled(); await sleep(500); check('바뀌지 않은 예제 사본은 다시 씀', !existsSync(join(data, 'examples', '2')))
    })
  } finally { await again.close() }
}
writeFileSync(join(example, 'field.csv'), '내가 고친 현장 기록\n')
copyFileSync(join(example, 'network', 'maskTempCoh.h5'), join(example, 'network', 'timeseries.h5'))
const mine = [hash(join(example, 'field.csv')), hash(join(example, 'network', 'timeseries.h5'))]
{
  const again = await launch({ data }), g = hands(again), p = again.page
  try {
    await g.step('고친 예제', async () => {
      await p.locator('.tile:not(.add)').first().waitFor({ timeout: 30_000 }); await g.button('예제 열기').click(); await g.settled(); await sleep(500)
      check('고친 예제 파일을 덮어쓰지 않음', mine[0] === hash(join(example, 'field.csv')) && mine[1] === hash(join(example, 'network', 'timeseries.h5')))
      check('새 예제는 별도 사본에서 시작', existsSync(join(data, 'examples', '2')) && hash(join(data, 'examples', '2', 'network', 'timeseries.h5')) === intact)
      await g.nav('모든 지도'); await p.locator('.tile:not(.add)').nth(2).waitFor(); const names = await p.locator('.tile:not(.add) strong').allInnerTexts(); check('이전 예제가 모두 남고 이름으로 구분됨', names.length === 3 && new Set(names).size === 3, names.join(', '))
      const source = await observeSource(p, original.key)
      await p.locator('.tile:not(.add)', { has: p.locator('strong', { hasText: /^가상 예제$/ }) }).click(); // 저장한 지도는 결과 파일로 다시 그리므로 그대로 보이고, 원본을 읽어야 하는 고른 칸에서 바뀐 사실을 알린다.
      try {
        check('원본이 바뀐 사실을 알림', await source.changed(g.summary.locator('.trouble')))
        await g.nav('기록')
        const records = p.locator('.records li')
        await records.first().waitFor()
        check('이전 예제의 기록이 남음', await records.count() === 6)
        await g.nav('지도')
        await g.still()
        await source.reset()
        await g.radio('기간 이동거리').click()
        const notice = p.locator('.on-map .trouble')
        const changed = await source.changed(notice)
        const saveButton = g.button('지도 저장')
        await saveButton.waitFor()
        await p.keyboard.press('Control+s')
        await p.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(true)))))
        const stopped = await saveButton.getAttribute('aria-disabled') === 'true'
        if (!stopped) {
          await saveButton.click()
          await p.locator('.controls .trouble').waitFor({ timeout: 20_000 })
        }
        check('원본이 바뀌면 저장할 수 없음', changed && await notice.isVisible() &&
          await p.locator('[aria-label="저장 완료"]').count() === 0 && again.errors.length === 0, JSON.stringify({ changed, stopped }))
      } finally { await source.stop() }
    })
  } finally { await again.close() }
}
await step('변경된 원본을 다시 확인', async () => {
  const preserved = await original.verify()
  check('변경된 원본의 내보내기 거부와 기존 결과 보존', preserved.jobs === 6 && !preserved.canExport, JSON.stringify(preserved))
})
await clean(data)
finish()
