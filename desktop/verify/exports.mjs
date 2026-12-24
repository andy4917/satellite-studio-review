// GeoTIFF, ZIP, CSV를 실제 Windows 저장 창으로 내보내고, 만들어진 파일의 내용을 화면의 값과 엔진의 기록에 대조한다. 저장 창에서 취소하는 경우도 본다.
import { createHash } from 'node:crypto'
import { existsSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { inflateRawSync } from 'node:zlib'
import { check, clean, finish, folder, launch, plan, sleep } from './app.mjs'
import { engine } from './engine.mjs'
import { hands } from './hands.mjs'

plan([
  '저장 창이 기억한 폴더에서 열리고 원본 폴더에는 아무것도 생기지 않음', 'GeoTIFF: 취소하면 파일이 생기지 않고 화면도 그대로', 'ZIP: 취소하면 파일이 생기지 않고 화면도 그대로', 'CSV: 취소하면 파일이 생기지 않고 화면도 그대로',
  'GeoTIFF를 고른 자리에 저장하고 알림', 'ZIP을 고른 자리에 저장하고 알림', 'CSV를 고른 자리에 저장하고 알림',
  '내보낸 GeoTIFF의 모든 칸이 화면의 표와 같음', '내보낸 GeoTIFF의 좌표계와 크기가 자료와 같음', '저장한 결과와 같은 바이트의 GeoTIFF',
  'ZIP 안에 지도, 조건, 근거가 있음', 'ZIP 안의 GeoTIFF가 따로 내보낸 것과 같은 바이트', 'ZIP에 적힌 조건이 화면의 조건과 같음', 'ZIP에 이 PC의 사용자 경로가 없음', '엔진의 확인을 통과하는 ZIP',
  'CSV의 날짜와 값이 화면의 표와 같음', 'CSV에 이 PC의 사용자 경로가 없음', '내보낸 사면 결과가 화면과 같음', '내보낸 사면 결과에 이 PC의 사용자 경로가 없고, 있다는 말도 하지 않음', '저장한 뒤 다른 칸을 고르고 내보낸 ZIP에는 지금 고른 칸과 화면의 값이 적힘', '칸을 닫고 내보낸 ZIP에는 어느 칸도 적히지 않음', '칸이 달라도 ZIP 안의 지도는 같은 바이트', '같은 칸으로 다시 내보낼 때는 지도도 ZIP도 새로 만들지 않음', '기록의 ZIP마다 어느 칸이 적혔는지 보임',
  '내보낸 GeoTIFF를 다시 열면 같은 값', '내보낸 ZIP을 다시 열면 기록과 같다고 확인', '내용이 바뀐 ZIP은 기록과 다르다고 거절', '화면 오류 없음', '저장된 결과 파일은 내보낸 뒤에도 그대로'
])
const hash = (bytes) => createHash('sha256').update(bytes).digest('hex')
/** ZIP의 목차를 읽어 파일을 꺼낸다. 앱이나 엔진을 거치지 않고 따로 읽는다. */
function unzip(path) {
  const bytes = readFileSync(path), end = bytes.lastIndexOf(Buffer.from([0x50, 0x4b, 5, 6])), entries = {}; let at = bytes.readUInt32LE(end + 16)
  for (let i = bytes.readUInt16LE(end + 10); i > 0; i--) {
    const method = bytes.readUInt16LE(at + 10), size = bytes.readUInt32LE(at + 20), name = bytes.toString('utf8', at + 46, at + 46 + bytes.readUInt16LE(at + 28)), local = bytes.readUInt32LE(at + 42), from = local + 30 + bytes.readUInt16LE(local + 26) + bytes.readUInt16LE(local + 28), packed = bytes.subarray(from, from + size)
    entries[name] = method === 8 ? inflateRawSync(packed) : packed; at += 46 + bytes.readUInt16LE(at + 28) + bytes.readUInt16LE(at + 30) + bytes.readUInt16LE(at + 32)
  }
  return entries
}
/** 글자로 읽히는 파일에 이 PC의 사용자 폴더가 들어 있는지 본다. */
const personal = (bytes) => { const text = bytes.toString('utf8'); return /[A-Za-z]:\\{1,2}Users\\/i.test(text) || (process.env.USERNAME && text.includes(`\\${process.env.USERNAME}\\`)) }
const data = folder(), app = await launch({ data }), h = hands(app), { page, button, nav, summary, flat, cell, step } = h
const kept = () => readdirSync(app.out).sort(), toasts = () => page.locator('.toast').allInnerTexts(), shown = {}, example = () => readdirSync(join(data, 'examples', '1'), { recursive: true }).sort().join()
const tif = join(app.out, '속도 지도.tif'), zip = join(app.out, '조건과 근거.zip'), csv = join(app.out, '현장 대조.csv'), slope = join(app.out, '사면 결과.json')
try {
  await h.ready(); await page.waitForFunction(() => !document.querySelector('.item[aria-disabled]'), null, { timeout: 30_000 })
  await step('지도 내보내기', async () => {
    await button('합성 자료로 해 보기').click(); await h.settled(); await cell(0, 3); await button('표로 보기').click(); shown.table = await page.getByRole('table').locator('tbody tr').allInnerTexts(); await button('지도로 보기').click(); const source = example()
    await h.save(); const same = async (name) => check(`${name}: 취소하면 파일이 생기지 않고 화면도 그대로`, kept().length === 0 && (await toasts()).length === 0 && await page.locator('.opener.saved').isVisible() && await page.locator('.trouble').count() === 0, (await toasts()).join())
    await h.exported('GeoTIFF로 내보내기', null); await same('GeoTIFF')
    await h.exported('조건과 근거까지 ZIP으로', null); await same('ZIP')
    await h.exported('GeoTIFF로 내보내기', '속도 지도.tif'); await page.locator('.toast', { hasText: '속도 지도.tif 파일로 내보냈습니다' }).waitFor({ timeout: 15_000 }); check('GeoTIFF를 고른 자리에 저장하고 알림', existsSync(tif) && h.plain((await toasts()).join()), (await toasts()).join().replace(/\n/g, ' '))
    check('저장 창이 기억한 폴더에서 열리고 원본 폴더에는 아무것도 생기지 않음', kept().join() === '속도 지도.tif' && example() === source, kept().join())
    await h.exported('조건과 근거까지 ZIP으로', '조건과 근거.zip'); await page.locator('.toast', { hasText: '조건과 근거.zip 파일로 내보냈습니다' }).waitFor({ timeout: 15_000 }); check('ZIP을 고른 자리에 저장하고 알림', existsSync(zip)); await page.keyboard.press('Escape')
  })
  await step('다른 칸을 고른 ZIP', async () => {
    const packed = async (name) => { const list = page.locator('.opener.saved'); if (!await button('조건과 근거까지 ZIP으로').isVisible()) await list.click(); await h.dialog(() => button('조건과 근거까지 ZIP으로').click(), name); await page.locator('.toast', { hasText: `${name} 파일로 내보냈습니다` }).waitFor({ timeout: 30_000 }); await page.keyboard.press('Escape'); const inside = unzip(join(app.out, name)), names = Object.keys(inside); return { map: hash(inside[names.find((entry) => entry.endsWith('map.tif'))]), focus: JSON.parse(inside[names.find((entry) => entry.endsWith('study.json'))].toString('utf8').replace(/^\uFEFF/, '')) } }
    const focus = ({ focus }) => { const plan = focus.plan ?? focus; return plan.focus ? [plan.focus.series.row, plan.focus.series.column, plan.focus.value] : null }, records = async () => { await nav('기록'); await page.locator('.records li').first().waitFor(); const all = await page.locator('.records li strong').allInnerTexts(); await button('기록 닫기').click(); await h.settled(); return all }
    const value = await cell(1, 2), other = await packed('다른 칸.zip'), wrote = focus(other); await page.keyboard.press('Escape'); await button('고른 칸 닫기').click(); await h.settled(); const none = await packed('칸 없음.zip'); await cell(0, 3); const before = await records(), again = await packed('앞의 칸.zip'), after = await records()
    check('저장한 뒤 다른 칸을 고르고 내보낸 ZIP에는 지금 고른 칸과 화면의 값이 적힘', wrote?.[0] === 1 && wrote[1] === 2 && Math.abs(wrote[2] - Number(value.split(' ')[0].replace('−', '-').replaceAll(',', ''))) < 0.0501, `화면 ${value}, ZIP ${JSON.stringify(wrote)}`)
    check('칸을 닫고 내보낸 ZIP에는 어느 칸도 적히지 않음', focus(none) === null, JSON.stringify(focus(none))); check('칸이 달라도 ZIP 안의 지도는 같은 바이트', new Set([hash(readFileSync(tif)), other.map, none.map, again.map]).size === 1)
    check('같은 칸으로 다시 내보낼 때는 지도도 ZIP도 새로 만들지 않음', before.length === after.length && focus(again)?.join().startsWith('0,3,'), `기록 ${before.length}개 → ${after.length}개`); const zips = after.filter((name) => name.startsWith('ZIP')); check('기록의 ZIP마다 어느 칸이 적혔는지 보임', zips.length === 3 && zips.some((name) => name.endsWith('1행 2열')) && zips.some((name) => name.endsWith('0행 3열')) && zips.some((name) => !/행/.test(name)), zips.join(' / '))
    for (const name of ['다른 칸.zip', '칸 없음.zip', '앞의 칸.zip']) rmSync(join(app.out, name))
  })
  await step('현장 대조 내보내기', async () => {
    await nav('현장 대조'); await button('예제 현장 기록 쓰기').click(); await page.getByLabel('위성 입사각').waitFor(); await button('대조하기').click(); await button('CSV로 내보내기').waitFor({ timeout: 30_000 }); await summary.locator('.line', { hasText: '날짜별 값' }).click(); const rows = page.getByRole('table', { name: '날짜별 내려간 양' }).locator('tbody tr'); await rows.first().waitFor(); shown.pairs = await rows.allInnerTexts(); await page.keyboard.press('Escape')
    const before = kept().length; await h.dialog(() => button('CSV로 내보내기').click(), null); await sleep(500); check('CSV: 취소하면 파일이 생기지 않고 화면도 그대로', kept().length === before && await button('CSV로 내보내기').isVisible() && await summary.locator('.trouble').count() === 0)
    await h.dialog(() => button('CSV로 내보내기').click(), '현장 대조.csv'); await page.locator('.toast', { hasText: '현장 대조.csv 파일로 내보냈습니다' }).waitFor({ timeout: 15_000 }); check('CSV를 고른 자리에 저장하고 알림', existsSync(csv))
  })
  await step('사면 내보내기', async () => {
    await nav('사면'); await h.pick('A', [0, 3]); await h.pick('B', [0, 0]); await page.getByLabel('위성 입사각').fill('60'); await page.getByRole('checkbox', { name: /옆으로는/ }).check(); await button('사면 계산하기').click(); await summary.locator('.big').waitFor({ timeout: 30_000 })
    const seen = (await flat(summary.locator('.big strong'))).replace('−', '-'); await h.dialog(() => button('파일로 내보내기').click(), '사면 결과.json'); await page.locator('.toast', { hasText: '사면 결과.json 파일로 내보냈습니다' }).waitFor({ timeout: 15_000 }); const change = JSON.stringify(JSON.parse(readFileSync(slope, 'utf8').replace(/^\uFEFF/, ''))).match(/"heightChangeMeters":(-?[\d.eE+-]+)/gi)?.map((entry) => Number(entry.split(':')[1]) * 1000).at(-1)
    check('내보낸 사면 결과가 화면과 같음', Math.abs(change - Number(seen)) < 0.0501, `${seen} mm, ${change}`)
    const says = await button('파일로 내보내기').getAttribute('data-tip'); check('내보낸 사면 결과에 이 PC의 사용자 경로가 없고, 있다는 말도 하지 않음', !personal(readFileSync(slope)) && !says, says ?? '')
  })
  await step('다시 열기', async () => {
    await h.drop(tif); await page.locator('.name', { hasText: '속도 지도.tif' }).waitFor({ timeout: 15_000 }); await h.settled(); const value = await cell(0, 3); check('내보낸 GeoTIFF를 다시 열면 같은 값', value.startsWith('−304.38 mm/년'), value); await app.shot('내보낸-GeoTIFF')
    await h.drop(zip); await page.getByRole('table', { name: '묶음에 든 파일' }).waitFor({ timeout: 15_000 }); const text = await flat(page.locator('.pane')); check('내보낸 ZIP을 다시 열면 기록과 같다고 확인', text.includes('기록과 같습니다') && text.includes('map.tif'), text.slice(0, 160))
    const bytes = Buffer.from(readFileSync(zip)), local = bytes.indexOf(Buffer.from('study.json')), start = local + 10 + bytes.readUInt16LE(local - 2); bytes[start + 12] ^= 0x55; const wrong = join(data, '바뀐 묶음.zip'); writeFileSync(wrong, bytes)
    await h.drop(wrong); const box = page.locator('.ask .trouble'); await box.waitFor({ timeout: 15_000 }); const why = await flat(box); check('내용이 바뀐 ZIP은 기록과 다르다고 거절', why.includes('기록과 다릅니다') && h.plain(why), why)
  })
  check('화면 오류 없음', app.errors.length === 0, app.errors.join(' | ').slice(0, 300))
} finally { await app.close() }

// 앱을 닫은 뒤 파일만으로 확인한다.
await step('파일의 내용', async () => {
  const e = engine(join(data, 'workspace')), { call } = e
  try {
    const project = (await call('project.list')).projects[0], { jobs } = await call('job.list', { projectId: project.id }), map = jobs.find((job) => job.process === 'study.run'), results = await call('job.results', { projectId: project.id, jobId: map.id }), product = results.products.find((item) => item.artifact.name === 'map.tif')
    const info = await call('geotiff.inspect', { path: tif }), { grid } = info, { values } = await call('geotiff.window', { path: tif, window: { row: 0, column: 0, height: grid.height, width: grid.width } }), detail = await call('project.open', { projectId: project.id }), want = detail.project.datasets[0].grid
    // 표의 줄은 "칸, 값, …"이다. 값이 없는 칸은 이유를 적고, GeoTIFF에는 값이 없어야 한다.
    const rows = shown.table.map((row) => row.split('\t').map((part) => part.trim())), wrong = rows.filter(([place, text]) => { const [, r, c] = /(\d+)행 (\d+)열/.exec(place), value = values[Number(r) * grid.width + Number(c)], number = Number(text.replace('−', '-').replace('+', '').replaceAll(',', '')); return Number.isNaN(number) ? value !== null : value === null || Math.abs(value - number) > 0.005001 })
    check('내보낸 GeoTIFF의 모든 칸이 화면의 표와 같음', rows.length === grid.height * grid.width && wrong.length === 0, wrong.length ? JSON.stringify(wrong) : `${rows.length}칸, 값 없음 ${values.filter((value) => value === null).length}칸`)
    check('내보낸 GeoTIFF의 좌표계와 크기가 자료와 같음', ['height', 'width', 'epsg'].every((key) => grid[key] === want[key]) && ['xFirst', 'yFirst', 'xStep', 'yStep'].every((key) => Math.abs(grid[key] - want[key]) < 1e-6), JSON.stringify(grid))
    check('저장한 결과와 같은 바이트의 GeoTIFF', hash(readFileSync(tif)) === product.artifact.sha256.toLowerCase() && hash(readFileSync(product.path)) === product.artifact.sha256.toLowerCase(), product.artifact.sha256)
    const inside = unzip(zip), names = Object.keys(inside), find = (end) => names.find((name) => name.endsWith(end)); check('ZIP 안에 지도, 조건, 근거가 있음', !!find('map.tif') && !!find('study.json') && names.length >= 3, names.join())
    check('ZIP 안의 GeoTIFF가 따로 내보낸 것과 같은 바이트', hash(inside[find('map.tif')]) === hash(readFileSync(tif)))
    const study = JSON.parse(inside[find('study.json')].toString('utf8').replace(/^\uFEFF/, '')), text = JSON.stringify(study); check('ZIP에 적힌 조건이 화면의 조건과 같음', text.includes('2024-01-01') && text.includes('2024-02-06') && /velocity/i.test(text), Object.keys(study).join())
    const leaks = names.filter((name) => personal(inside[name])); check('ZIP에 이 PC의 사용자 경로가 없음', leaks.length === 0, leaks.join())
    const verified = await call('study.verify', { path: zip }); check('엔진의 확인을 통과하는 ZIP', verified.length > 0 && verified.every((entry) => names.includes(entry.name) && hash(inside[entry.name]) === entry.sha256.toLowerCase()), `${verified.length}개`)
    const table = readFileSync(csv, 'utf8').replace(/^\uFEFF/, '').trim().split(/\r?\n/).map((row) => row.split(',')), comparison = await call('result.comparison', { projectId: project.id, jobId: jobs.find((job) => job.process === 'study.compare').id }), pairs = comparison.stations.flatMap((station) => station.pairs), near = (text, value) => Math.abs(Number(text) - value) < 1e-6
    const lines = table.slice(1).filter((row) => row.some((part) => /^\d{4}-\d\d-\d\d$/.test(part))), screen = shown.pairs.map((row) => row.split('\t').map((part) => part.trim()))
    check('CSV의 날짜와 값이 화면의 표와 같음', lines.length === pairs.length && screen.length === pairs.length && pairs.every((pair, i) => { const row = lines.find((entry) => entry.includes(pair.date)); return row && [pair.measuredDownMm, pair.satelliteDownMm, pair.residualMm].every((value) => row.some((part) => part !== '' && near(part, value))) && screen[i][0] === pair.date && Math.abs(Number(screen[i][2].replaceAll(',', '')) - pair.satelliteDownMm) < 0.0501 }), `${table[0].join()} / ${lines.length}줄`)
    check('CSV에 이 PC의 사용자 경로가 없음', !personal(readFileSync(csv)))
    const every = []; for (const job of jobs.filter((job) => job.status === 'successful')) for (const item of (await call('job.results', { projectId: project.id, jobId: job.id })).products) every.push(hash(readFileSync(item.path)) === item.artifact.sha256.toLowerCase()); check('저장된 결과 파일은 내보낸 뒤에도 그대로', every.length > 4 && every.every(Boolean), `${every.length}개`)
  } finally { await e.close() }
})
await clean(data)
finish()
