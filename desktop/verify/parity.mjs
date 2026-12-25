import { randomUUID } from 'node:crypto'
import { copyFileSync, readdirSync, statSync, utimesSync } from 'node:fs'
import { extname, join } from 'node:path'
import { registerHooks } from 'node:module'
import { discard, fresh, root, testInput } from './assemble.mjs'
import { check, finish, plan } from './checks.mjs'
import { engine } from './engine.mjs'

registerHooks({ resolve: (name, context, next) => next(name.startsWith('.') && !extname(name) ? name + '.ts' : name, context) })
const { unpack } = await import('../ui/src/map/unpack.ts')
const { NETWORK_ORDER, SUPPORT_ORDER } = await import('../ui/src/engine/text.ts')

function matches(tile, source) {
  const eq = (data, values, names) => data && values && values.every((v, i) => {
    const n = data[data.length === 1 ? 0 : i]
    return names ? names[n] === v : v === null ? Number.isNaN(n) : Object.is(n, v)
  })
  return eq(tile.value, source.values) && eq(tile.samples, source.samples) &&
    eq(tile.support, source.support, SUPPORT_ORDER) && eq(tile.network, source.network, NETWORK_ORDER) &&
    (source.fitRmseMm === null ? tile.rmse === undefined : eq(tile.rmse, source.fitRmseMm))
}

const inputs = testInput('품질/timeseries.h5', '품질/flags.h5', '품질/weights.h5', '실측 대조/등간격.h5', '실측 대조/상행.h5', '실측 대조/방향중복.h5')
const box = fresh('satsonar 일치 확인 '), e = engine(join(box, '작업 저장소'))
const { call, raw } = e
const files = [
  ['가상 예제', { path: join(root, 'examples', 'network', 'timeseries.h5') }, true],
  ['품질', { path: join(inputs, '품질', 'timeseries.h5'), maskPath: join(inputs, '품질', 'flags.h5'), coherencePath: join(inputs, '품질', 'weights.h5'), coherenceThreshold: 0.8 }, false],
  ['등간격', { path: join(inputs, '실측 대조', '등간격.h5') }, false]
]
const CASES = ['연평균 속도', '기간 이동거리', '누적 이동거리', '기준점', '기준일', '기준점과 기준일', '제외일', '최소 관측 수']
const staleChecks = ['같은 길이와 시각의 시계열 변경 탐지', '이전 조건 실행의 결과 미게시', '새 원본으로 별도 등록한 계산값']
async function replacedSeries() {
  const workspace = join(box, '작업 저장소')
  const path = join(box, '관측값.h5'), when = 1704067200
  const replace = (name) => {
    copyFileSync(join(inputs, '실측 대조', name), path)
    utimesSync(path, when, when)
    const { size, mtimeMs } = statSync(path)
    return [size, mtimeMs]
  }
  const attach = async name => {
    const key = { projectId: randomUUID(), datasetId: randomUUID() }
    await call('project.import', { ...key, name, input: { path } })
    const draft = { ...key, period: { measure: 'change' }, focus: { row: 2, column: 3 } }
    const ready = await call('study.plan', draft)
    return { key, draft, ready }
  }
  const stamp = replace('상행.h5')
  const { key, draft, ready } = await attach('원본')
  const changed = replace('방향중복.h5')
  const verify = await raw('dataset.verify', key), review = await raw('study.plan', draft)
  check(staleChecks[0], ready.canRun && ready.focus.value === -11 &&
    stamp[0] === changed[0] && stamp[1] === changed[1] && [verify, review].every(r => !r.ok && r.error.code === 'source_changed'))
  const job = { projectId: key.projectId, jobId: randomUUID() }
  await call('study.run', { jobId: job.jobId, draft, planId: ready.planId })
  const end = await call('job.wait', job), results = await raw('job.results', job)
  const folder = join(workspace, 'projects', job.projectId.replaceAll('-', ''), 'jobs', job.jobId.replaceAll('-', ''))
  const leftover = readdirSync(folder, { recursive: true })
  check(staleChecks[1], end.status === 'failed' && end.error?.code === 'source_changed' && end.outputs.length === 0 &&
    !results.ok && results.error.code === 'result_unavailable' && leftover.length === 1 && leftover[0] === 'job.json',
    JSON.stringify({ status: end.status, code: end.error?.code, files: leftover }))
  const { ready: next } = await attach('다른 관측값')
  check(staleChecks[2], next.canRun && next.focus.value === -5 && next.evidence.sourceSha256 !== ready.evidence.sourceSha256,
    JSON.stringify([ready.focus.value, next.focus.value]))
}

plan(['한도', ...files.flatMap(([name]) => [`${name}: isExample`, `${name}: 판정과 값이 어긋나지 않음`, ...CASES.flatMap((title) => [`${name}, ${title}: 묶음과 하나씩이 같음`, `${name}, ${title} 조각 전송과 개별 조회 일치`, `${name}, ${title}: 미리보기와 저장된 지도가 같음`]), `${name}: 범위를 벗어난 창이 섞이면 묶음 전체가 실패`, `${name} 잘못된 조각이 있으면 부분 결과를 게시하지 않음`]), '칸 상태 8가지가 모두 나타남', ...staleChecks])
const same = (a, b) => a.length === b.length && a.every((value, i) => value === null ? b[i] === null : b[i] !== null && Math.abs(value - b[i]) <= 1e-9 * Math.max(1, Math.abs(value)))
const limits = await call('system.limits')
check('한도', limits.previewWindows === 8 && limits.previewCells === 65536, JSON.stringify({ windows: limits.previewWindows, cells: limits.previewCells }))
const seen = new Set()
for (const [name, input, example] of files) {
  const projectId = randomUUID(), datasetId = randomUUID()
  await call('project.create', { projectId, name })
  const project = await call('dataset.attach', { projectId, expectedRevision: 1, datasetId, input })
  const { dates, grid } = project.datasets[0], whole = { row: 0, column: 0, height: grid.height, width: grid.width }
  const base = { projectId, datasetId }
  const plain = await call('analysis.preview', { ...base, period: { measure: 'velocity' }, window: whole })
  check(`${name}: isExample`, plain.isExample === example, plain.isExample)
  const counts = {}; for (const why of plain.support) { counts[why] = (counts[why] ?? 0) + 1; seen.add(why) }
  check(`${name}: 판정과 값이 어긋나지 않음`, plain.support.every((why, i) => (why === 'observed') === (plain.values[i] !== null)), JSON.stringify(counts))
  const at = plain.values.findLastIndex((value) => value !== null), point = { row: Math.floor(at / grid.width), column: at % grid.width }
  const mid = dates.slice(1, -1)
  const cases = [
    ['연평균 속도', { measure: 'velocity' }, null], ['기간 이동거리', { measure: 'change', start: dates[0], end: dates.at(-1) }, null], ['누적 이동거리', { measure: 'epoch', end: dates.at(-1) }, null],
    ['기준점', { measure: 'velocity' }, { point, date: null }], ['기준일', { measure: 'epoch', end: dates.at(-1) }, { point: null, date: dates[1] }], ['기준점과 기준일', { measure: 'change', start: dates[0], end: dates.at(-1) }, { point, date: dates[1] }],
    ['제외일', { measure: 'velocity', exclude: mid.slice(0, 1), minimumSamples: 2 }, null], ['최소 관측 수', { measure: 'velocity', minimumSamples: dates.length }, null]
  ]
  for (const [title, period, relativeTo] of cases) {
    const preview = await call('analysis.preview', { ...base, period, relativeTo, window: whole })
    preview.support.forEach((why) => seen.add(why))
    const windows = [whole, { row: 0, column: 0, height: 1, width: grid.width }, whole, { row: grid.height - 1, column: grid.width - 1, height: 1, width: 1 }]
    const batch = await call('analysis.previewBatch', { ...base, period, relativeTo, windows })
    const single = await Promise.all(windows.map((window) => call('analysis.preview', { ...base, period, relativeTo, window })))
    check(`${name}, ${title}: 묶음과 하나씩이 같음`, JSON.stringify(batch) === JSON.stringify(single), `${windows.length}개 창`)
    const packed = await call('analysis.previewTiles', { ...base, period, relativeTo, windows })
    const decoded = unpack(packed, windows, false)
    check(`${name}, ${title} 조각 전송과 개별 조회 일치`,
      decoded.every((tile, i) => packed[i].isExample === single[i].isExample && matches(tile, single[i])))
    const draft = { ...base, period, relativeTo }, ready = await call('study.plan', draft)
    if (!ready.canRun) { check(`${name}, ${title}: 미리보기와 저장된 지도가 같음`, false, `계산할 수 없음 ${ready.status}`); continue }
    const jobId = randomUUID(); await call('study.run', { jobId, draft, planId: ready.planId })
    const job = await call('job.wait', { projectId, jobId })
    const results = await call('job.results', { projectId, jobId }), path = (file) => results.products.find((item) => item.artifact.name === file).path
    const values = (await call('geotiff.window', { path: path('map.tif'), window: whole })).values, samples = (await call('geotiff.window', { path: path('map-samples.tif'), window: whole })).values
    check(`${name}, ${title}: 미리보기와 저장된 지도가 같음`, job.status === 'successful' && same(preview.values, values) && preview.samples.every((n, i) => n === (samples[i] ?? 0)) && ready.valid === values.filter((value) => value !== null).length, `값 ${ready.valid}칸`)
  }
  const bad = await raw('analysis.previewBatch', { ...base, period: { measure: 'velocity' }, windows: [whole, { row: grid.height, column: 0, height: 1, width: 1 }] })
  check(`${name}: 범위를 벗어난 창이 섞이면 묶음 전체가 실패`, !bad.ok, bad.error?.code)
  const refused = await raw('analysis.previewTiles', { ...base, period: { measure: 'velocity' }, windows: [whole, { ...whole, row: grid.height }] })
  check(`${name} 잘못된 조각이 있으면 부분 결과를 게시하지 않음`, !refused.ok && !('result' in refused) && refused.error.code === bad.error.code)
}
check('칸 상태 8가지가 모두 나타남', seen.size === 8, [...seen].join(', '))
await replacedSeries()
await e.close(); discard(box); finish()
