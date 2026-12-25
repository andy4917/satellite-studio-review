// 제공된 artifacts/test-input 자료로 P0 항목을 실제 앱에서 확인한다. 기대값은 화면에 보인 엔진 계산과 대조할 때만 쓴다.
import { writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { check, clean, finish, plan, folder, launch, sleep } from './app.mjs'
import { testInput } from './assemble.mjs'
import { comparisonMetrics, hands } from './hands.mjs'

const inputs = testInput('실측 대조/수직.h5', '실측 대조/침하.csv', '실측 대조/침하.xlsx', '실측 대조/중복.xlsx', '실측 대조/단위충돌.csv', '실측 대조/좌표계누락.h5', '실측 대조/등간격.h5', '실측 대조/상행.h5', '실측 대조/하행.h5', '실측 대조/방향중복.h5', '품질/timeseries.h5', '품질/flags.h5', '품질/weights.h5'), survey = (name) => join(inputs, '실측 대조', name), quality = (name) => join(inputs, '품질', name)
// 1행의 칸마다 엔진이 다른 이유로 값을 내지 않는다. 화면의 큰 글자와 설명을 열 순서대로 적는다.
// 문장 전체가 아니라 그 이유를 가리키는 말만 본다. 첫 칸은 0이라 이유도 방향도 말하면 안 된다.
const QUALITY = [['값이 0', /^0\.0 (?!.*(값 없음|멀어|가까|침하|융기|움직이지 않))/], ['관측이 없음', /^값 없음.*관측이 없습니다/], ['마스크로 제외', /^값 없음.*마스크/], ['긴밀도가 낮음', /^값 없음.*긴밀도/], ['간섭쌍이 없음', /^값 없음.*간섭쌍/], ['관측망이 끊김', /^값 없음.*이어지지/], ['관측 수가 모자람', /^값 없음 관측일이 3일 이상 필요합니다\(현재 2일\)\./]]
const REFUSED = [['중복.xlsx', /중복/], ['단위충돌.csv', /단위/]]
plan([
  '좌표계가 없는 자료를 이유와 함께 거절',
  '수직 자료의 2행 3열 기간 이동거리',
  '실제 자료 여부를 단정하지 않고 연습용 표시도 없음',
  ...REFUSED.flatMap(([file]) => [`${file} 거절, 위치를 알려줌`, `${file}로는 대조를 시작할 수 없음`]),
  'CSV 대조, 잔차 0',
  '좁은 창에서도 현장 대조 수치가 한 줄에 들어감',
  '위치가 없는 엑셀은 좌표 표를 요구',
  '방향이 적히지 않은 엑셀은 양수 방향을 묻기',
  '엑셀 cm 대조, 잔차 0',
  '전체 기간 속도 −3.8',
  '2020-01-01까지 −2.0',
  '기준점 1행 2열 기준 −5.8',
  '저장된 결과도 같은 기준의 −5.8',
  '방향이 같은 두 자료는 분해를 거절',
  '분해: 뺄 가장자리에 놓인 기준점은 계산하기 전에 막음',
  '분해: 고른 기준점과 날짜가 결과에 보임',
  '분해: 연 지도의 기준점이 분해에 쓴 칸과 같음',
  '동서 성분의 2행 3열 변화',
  '수직 성분의 2행 3열 변화',
  ...QUALITY.map(([why], i) => `1행 ${i + 2}열: ${why}`),
  '1행 9열: 관측된 값',
  '값이 없는 이유마다 칸 수를 보여줌',
  '표에서도 같은 이유를 말함',
  '관측이 모두 제외된 범위도 등록됨',
  '계산할 수 없는 이유를 보여줌',
  '지도 저장이 막힘',
  '막힌 단추를 눌러도 작업이 생기지 않음',
  '화면 오류 없음'
])
const data = folder(), app = await launch({ data }), h = hands(app), { page, button, radio, nav, summary, controls, flat, line, cell, step } = h
const input = (name) => page.getByLabel(name, { exact: true })
const register = (path, before) => h.openSeries(path, before)
/** 현재 지도에 자료를 더한다. 파일은 실제 Windows 열기 창에서 고른다. */
const add = async (path) => { await page.locator('.opener.title').click(); await h.dialog(() => button('자료 추가').click(), path); await page.getByText('추가할 지도').waitFor({ timeout: 20_000 }); await button('자료 추가').click(); await page.getByText('추가할 지도').waitFor({ state: 'hidden', timeout: 20_000 }); await h.settled() }
const pickCell = async (row, column) => { await page.locator('.picking-bar').waitFor(); for (let i = 0; i < 16; i++) { await page.keyboard.press('ArrowUp'); await page.keyboard.press('ArrowLeft') } for (let i = 0; i < row; i++) await page.keyboard.press('ArrowDown'); for (let i = 0; i < column; i++) await page.keyboard.press('ArrowRight'); await page.keyboard.press('Enter'); await page.locator('.picking-bar').waitFor({ state: 'hidden' }); await h.settled() }
try {
  await h.ready(); await page.waitForFunction(() => !document.querySelector('.item[aria-disabled]'), null, { timeout: 30_000 })
  await step('좌표계 누락', async () => { await h.drop(survey('좌표계누락.h5')); const box = page.locator('.ask .trouble'); await box.waitFor({ timeout: 15_000 }); const text = await flat(box); check('좌표계가 없는 자료를 이유와 함께 거절', text.includes('좌표계(EPSG)') && h.plain(text), text); await button('닫기').click() })
  await step('실측 대조', async () => {
    await register(survey('수직.h5')); await radio('기간 이동거리').click(); await h.settled()
    const value = await cell(2, 3); check('수직 자료의 2행 3열 기간 이동거리', value.startsWith('−12.0 mm'), value)
    check('실제 자료 여부를 단정하지 않고 연습용 표시도 없음', !(await flat(page.locator('.app'))).match(/가상 자료|가상 예제|연습용|실제 자료/))
    await nav('현장 대조'); const record = input('현장 기록 (CSV, Excel)'), go = button('저장하고 대조하기').or(button('대조하기'))
    for (const [file, words] of REFUSED) {
      await record.fill(survey(file)); await page.waitForFunction((pattern) => new RegExp(pattern).test(document.querySelector('.summary .trouble')?.innerText ?? ''), words.source, { timeout: 15_000 }); const text = await flat(summary.locator('.trouble')); await app.shot(`현장-${file}`)
      check(`${file} 거절, 위치를 알려줌`, words.test(text) && /행/.test(text) && h.plain(text), text); check(`${file}로는 대조를 시작할 수 없음`, await go.getAttribute('aria-disabled') === 'true')
    }
    const compare = async () => { await go.click(); await button('CSV로 내보내기').waitFor({ timeout: 40_000 }); await sleep(400); return flat(summary) }
    const zeroResidual = async () => {
      const { rmse, count } = await comparisonMetrics(summary)
      return rmse === 0 && count === 4
    }
    const ready = go.and(page.locator(':not([aria-disabled=true])'))
    await record.fill(survey('침하.csv')); await ready.waitFor({ timeout: 15_000 })
    let text = await compare(); check('CSV 대조, 잔차 0', await zeroResidual(), text.slice(0, 120))
    const original = await page.evaluate(() => [innerWidth, innerHeight, devicePixelRatio])
    await app.view(1000, 639)
    try {
      await page.waitForFunction(() => innerWidth === 1000 && innerHeight === 639)
      await h.settled()
      const fit = await summary.locator('.reading .big strong').evaluate(async (number) => {
        await document.fonts.ready
        const range = document.createRange()
        range.selectNodeContents(number)
        const lines = new Set([...range.getClientRects()].map(r => Math.round(r.top))).size
        const style = getComputedStyle(number)
        const verticalBar = number.offsetWidth - number.clientWidth - parseFloat(style.borderLeftWidth) - parseFloat(style.borderRightWidth)
        return { lines, width: number.clientWidth, content: number.scrollWidth, verticalBar }
      })
      check('좁은 창에서도 현장 대조 수치가 한 줄에 들어감', fit.lines === 1 && fit.verticalBar < 1 && fit.width > 0 && fit.content <= fit.width + 1 && await zeroResidual(), JSON.stringify(fit))
    } finally { await app.view(...original) }
    await button('조건 바꾸기').click(); await record.fill(survey('침하.xlsx'))
    const coordinates = input('측점 좌표 (CSV)')
    await coordinates.waitFor({ timeout: 15_000 })
    const rows = summary.locator('p').filter({ hasText: /\b4\s*건/ })
    const unlocated = /(?:위치|좌표)[^.]*1\s*곳/
    const missing = await go.getAttribute('data-tip')
    text = await flat(rows)
    check('위치가 없는 엑셀은 좌표 표를 요구', await coordinates.isEditable() && await go.isDisabled() && /좌표|위치/.test(missing) && unlocated.test(text), text.slice(0, 200))
    const table = join(data, '측점 좌표.csv'); writeFileSync(table, 'gauge_id,lon,lat\nP1,126.035,36.975\n')
    await coordinates.fill(table)
    const sign = page.getByRole('radiogroup', { name: '현장값의 + 방향' })
    await sign.waitFor({ timeout: 15_000 })
    await rows.filter({ hasNotText: unlocated }).waitFor({ timeout: 15_000 })
    const reason = await go.getAttribute('data-tip')
    check('방향이 적히지 않은 엑셀은 양수 방향을 묻기', await sign.isVisible() && await go.isDisabled() && !!reason && reason !== missing && !await sign.locator('[aria-checked=true]').count(), reason)
    await radio('아래쪽').click(); await ready.waitFor({ timeout: 15_000 })
    text = await compare(); check('엑셀 cm 대조, 잔차 0', await zeroResidual(), text.slice(0, 120))
  })
  await step('기준과 기간', async () => {
    await register(survey('등간격.h5')); let value = await cell(2, 3); check('전체 기간 속도 −3.8', value.startsWith('−3.8 mm/년'), value); const end = page.getByRole('slider', { name: '종료일' })
    await end.focus(); await page.keyboard.press('ArrowLeft'); await h.settled(); value = await cell(2, 3); check('2020-01-01까지 −2.0', value.startsWith('−2.0 mm/년') && await end.getAttribute('aria-valuetext') === '2020-01-01', value)
    await end.focus(); await page.keyboard.press('ArrowRight'); await h.settled(); await controls.locator('.line', { hasText: '기준점' }).click(); await button('지도에서 기준점 고르기').click(); await pickCell(1, 2)
    value = await cell(2, 3); check('기준점 1행 2열 기준 −5.8', value.startsWith('−5.8 mm/년') && (await line('기준점')).startsWith('1행 2열'), value)
    await h.save(); await h.settled(); value = await cell(2, 3); check('저장된 결과도 같은 기준의 −5.8', value.startsWith('−5.8 mm/년') && await page.locator('[aria-label="저장 완료"]').isVisible(), value)
  })
  await step('방향별 이동거리', async () => {
    await register(survey('상행.h5')); await add(survey('방향중복.h5')); await nav('방향별 이동거리')
    const angles = { '상향 입사각': 36.86989764584402, '상향 방위각': 90, '하향 입사각': 36.86989764584402 }, choose = async (label, name) => { const list = page.getByRole('combobox', { name: label, exact: true }); await list.selectOption(await list.locator('option', { hasText: name }).first().getAttribute('value')) }
    const fill = async (down, azimuth) => {
      await choose('상향 자료', '상행.h5'); await choose('하향 자료', down); for (const [label, value] of Object.entries({ ...angles, '하향 방위각': azimuth })) await page.getByLabel(new RegExp(`^${label}`)).fill(String(value))
      await page.getByRole('button', { name: /^기준점 / }).click(); await pickCell(1, 1); await page.getByRole('checkbox', { name: /남북 이동은/ }).check(); await summary.locator('.line', { hasText: '기준일' }).click(); await page.getByRole('dialog', { name: '조건' }).getByRole('combobox').selectOption('2019-12-31'); await page.keyboard.press('Escape')
    }
    await fill('방향중복.h5', 90); await button('동서·수직 이동거리 계산하기').click(); const wrong = summary.locator('.trouble'); await wrong.waitFor({ timeout: 20_000 }); const text = await flat(wrong); await app.shot('방향-중복'); check('방향이 같은 두 자료는 분해를 거절', /방향|궤도/.test(text) && h.plain(text), text)
    await add(survey('하행.h5')); await nav('방향별 이동거리'); await fill('하행.h5', -90); const go = button('동서·수직 이동거리 계산하기'), point = page.getByRole('button', { name: /^기준점 / }); await point.click(); await pickCell(0, 2); const edge = await go.getAttribute('data-tip'); check('분해: 뺄 가장자리에 놓인 기준점은 계산하기 전에 막음', await go.getAttribute('aria-disabled') === 'true' && /가장자리/.test(edge), edge); await point.click(); await pickCell(1, 1)
    await go.click(); await button('동서 방향 지도 열기').waitFor({ timeout: 30_000 }); await sleep(400); const used = await flat(summary.locator('.line', { hasText: '기준점' })); check('분해: 고른 기준점과 날짜가 결과에 보임', used === '기준점 1행 1열, 2019-12-31', used); const own = []; await app.shot('방향-분해')
    for (const [name, title, expected] of [['동서 방향', '동서', '+5.0 mm'], ['수직 방향', '수직', '−10.0 mm']]) {
      await nav('기록'); await page.locator('.records button', { hasText: '방향별 이동거리' }).first().click(); await button(`${name} 지도 열기`).click(); await page.locator('.which-file', { hasText: name === '동서 방향' ? 'east.h5' : 'up.h5' }).waitFor({ timeout: 20_000 }); await h.settled(); await nav('지도'); own.push(await line('기준점')); await radio('기간 이동거리').click(); await h.settled()
      const value = await cell(2, 3); check(`${title} 성분의 2행 3열 변화`, value.startsWith(expected), value)
    }
    check('분해: 연 지도의 기준점이 분해에 쓴 칸과 같음', own.length === 2 && own.every((text) => text.startsWith('1행 1열')), own.join())
  })
  await step('품질', async () => {
    const conditions = (window) => async () => {
      await h.quality(); await input('마스크 파일 (선택)').fill(quality('flags.h5')); await input('긴밀도 파일 (선택)').fill(quality('weights.h5')); await page.getByLabel('최소 긴밀도').fill('0.8')
      if (window) { await page.getByRole('checkbox', { name: '일부 영역만 열기' }).check(); for (const [label, value] of Object.entries(window)) await input(label).fill(String(value)) }
      await page.keyboard.press('Escape')
    }
    await register(quality('timeseries.h5'), conditions())
    for (const [i, [why, says]] of QUALITY.entries()) { const value = await cell(1, i + 2); check(`1행 ${i + 2}열: ${why}`, says.test(value), value) }
    const measured = await cell(1, 9); check('1행 9열: 관측된 값', /^[+−]?[\d.,]+ mm/.test(measured), measured); await app.shot('품질')
    const names = ['마스크로 제외', '긴밀도 부족', '간섭쌍 없음', '관측일 연결 끊김', '관측 없음', '관측일 부족'], why = await h.popup(controls.locator('.line', { hasText: '값 없는 칸' }), '값이 없는 이유'); check('값이 없는 이유마다 칸 수를 보여줌', names.every((name) => new RegExp(`${name} \\d+`).test(why)), why)
    await button('표로 보기').click(); await radio('위치 순').click(); const table = await flat(page.getByRole('table')); check('표에서도 같은 이유를 말함', names.every((name) => table.includes(name)) && /1행 2열 0\.00/.test(table), table.slice(0, 200)); await button('지도로 보기').click()
    // 모든 관측이 제외된 범위
    await register(quality('timeseries.h5'), conditions({ '시작 행': 1, '시작 열': 4, '행 수': 1, '열 수': 2 }))
    check('관측이 모두 제외된 범위도 등록됨', (await page.locator('.map-canvas').getAttribute('aria-label')).includes('1행 2열') && await line('값 없는 칸') === '2')
    const none = await h.popup(controls.locator('.line', { hasText: '값 없는 칸' }), '값이 없는 이유'); await app.shot('모두-제외'); check('계산할 수 없는 이유를 보여줌', none.includes('마스크로 제외') && none.includes('긴밀도 부족'), none)
    const save = button('지도 저장'); check('지도 저장이 막힘', await save.getAttribute('aria-disabled') === 'true' && (await save.getAttribute('data-tip')).includes('저장할 값이 없습니다'), await save.getAttribute('data-tip')); await save.click({ force: true }); await sleep(700)
    await nav('기록'); await sleep(300); check('막힌 단추를 눌러도 작업이 생기지 않음', await page.locator('.records li').count() === 0 && (await flat(summary)).includes('기록이 없습니다'))
  })
  check('화면 오류 없음', app.errors.length === 0, app.errors.join(' | ').slice(0, 300))
} finally { await app.close() }
await clean(data); finish()
