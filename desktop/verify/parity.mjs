// 미리보기, 묶음 미리보기, 저장된 결과가 같은 조건에서 같은 값을 주는지 엔진에 직접 확인한다.
import { randomUUID } from 'node:crypto'
import { join } from 'node:path'
import { discard, fresh, root, testInput } from './assemble.mjs'
import { check, finish, plan } from './checks.mjs'
import { engine } from './engine.mjs'

const inputs = testInput('품질/timeseries.h5', '품질/flags.h5', '품질/weights.h5', '실측 대조/등간격.h5')
const box = fresh('satsonar 일치 확인 '), e = engine(join(box, '작업 저장소'))
const { call, raw } = e
const files = [
  ['가상 예제', { path: join(root, 'examples', 'network', 'timeseries.h5') }, true],
  ['품질', { path: join(inputs, '품질', 'timeseries.h5'), maskPath: join(inputs, '품질', 'flags.h5'), coherencePath: join(inputs, '품질', 'weights.h5'), coherenceThreshold: 0.8 }, false],
  ['등간격', { path: join(inputs, '실측 대조', '등간격.h5') }, false]
]
const CASES = ['연간 속도', '기간 변화', '관측일 변위', '기준점', '기준일', '기준점과 기준일', '제외일', '최소 관측 수']
// 자료마다 표시와 판정 2개, 조건 8가지에 2개씩, 묶음 실패 1개. 앞뒤로 한도와 칸 상태가 하나씩.
plan(['한도', ...files.flatMap(([name]) => [`${name}: isExample`, `${name}: 판정과 값이 어긋나지 않음`, ...CASES.flatMap((title) => [`${name}, ${title}: 묶음과 하나씩이 같음`, `${name}, ${title}: 미리보기와 저장된 지도가 같음`]), `${name}: 범위를 벗어난 창이 섞이면 묶음 전체가 실패`]), '칸 상태 8가지가 모두 나타남'])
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
    ['연간 속도', { measure: 'velocity' }, null], ['기간 변화', { measure: 'change', start: dates[0], end: dates.at(-1) }, null], ['관측일 변위', { measure: 'epoch', end: dates.at(-1) }, null],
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
}
check('칸 상태 8가지가 모두 나타남', seen.size === 8, [...seen].join(', '))
await e.close(); discard(box); finish()
