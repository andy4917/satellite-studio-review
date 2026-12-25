import { strict as assert } from 'node:assert'
import { execFile } from 'node:child_process'
import { registerHooks } from 'node:module'
import { mock } from 'node:test'
import { fileURLToPath } from 'node:url'

const cells = [null, { row: 0, column: 0 }, { row: 1, column: 2 }, { row: 0, column: 3 }]
const dates = ['2024-01-01', '2024-01-13', '2024-01-25', '2024-02-06']
const project = { id: 'history', datasets: ['first', 'second'].map(id => ({ id, dates })) }
const plans = [
  { period: { measure: 'change', start: dates[0], end: dates[3] }, relativeTo: null },
  { period: { measure: 'velocity', start: dates[0], end: dates[3], minimumSamples: 3, exclude: [dates[2]] }, relativeTo: { point: cells[3], date: dates[1] } }
]
const job = ([d, plan, cell]) => ({ process: 'study.run', status: 'successful', projectId: project.id,
  parameters: { draft: { projectId: project.id, datasetId: project.datasets[d].id, ...plans[plan], focus: cells[cell] } } })

function traces() {
  const events = [[0], [1], [2], [3], [0, 0, 2], [0, 1, 1], [0, 1, 0], [1, 0, 2], [1, 1, 0], [1, 1, 3]]
  const all = []
  function add(trace) {
    if (trace.length) all.push(trace)
    if (trace.length < 3) for (const event of events) add([...trace, event])
  }
  add([])
  let seed = 4917
  for (let i = 0; i < 4; i++) all.push(Array.from({ length: 1024 }, () => events[(seed = seed * 48271 % 2147483647) % events.length]))
  return all
}

async function expected(input) {
  const file = fileURLToPath(new URL('./proof/History.lean', import.meta.url))
  const { stdout, stderr } = await new Promise((resolve, reject) => {
    const run = execFile(process.env.LEAN || 'lean', ['--run', file], { windowsHide: true, maxBuffer: 1 << 22 },
      (err, stdout, stderr) => err ? reject(err) : resolve({ stdout, stderr }))
    run.stdin.on('error', reject)
    run.stdin.end(input.map(trace => trace.join(' ') + '\n').join(''))
  })
  assert.deepEqual(stderr.trim().split(/\r?\n/).map(row => row.split(' ')[0]),
    ['History.restores', 'History.requests', 'History.resets', 'History.lastWins', 'History.selects'])
  const rows = stdout.trimEnd().split(/\r?\n/)
  assert.equal(rows.length, input.reduce((sum, trace) => sum + trace.length, 0))
  return rows.map(row => row.split(',').map(Number))
}

let writes, calls, delay
export const useApp = { getState: () => ({ settings: { left: {} } }) }
export const updateSettings = value => writes.push(value.left[project.id])
export function call(method, params, options) {
  calls.push({ method, params, signal: options?.signal })
  if (method === 'analysis.reading' && delay) return delay.promise
  return Promise.resolve({ isExample: true })
}

async function load() {
  const self = JSON.stringify(import.meta.url)
  const imports = {
    '../engine/client': 'export { call } from ' + self + '; export const asError=x=>x,isAbort=()=>false',
    './app': 'export { useApp, updateSettings } from ' + self + '; export const onConnected=()=>{},go=null,markOpened=null,toast=null',
    '../ui/morph': 'export const calm=null,morph=null',
    '../engine/text': 'export const count=null,explain=null,isActive=null,MEASURES=null,place=null,PROCESSES=null'
  }
  const file = new URL('../ui/src/state/study.ts', import.meta.url).href
  const hooks = registerHooks({ resolve(name, ctx, next) {
    if (ctx.parentURL !== file || !Object.hasOwn(imports, name)) return next(name, ctx)
    return { shortCircuit: true, url: 'data:text/javascript,' + encodeURIComponent(imports[name]) }
  } })
  try { return await import(file) } finally { hooks.deregister() }
}

export async function compareHistory() {
  const input = traces(), rows = await expected(input)
  const { openJob, select, useStudy, defaults, periodOf, relativeOf } = await load()
  const { getState, setState } = useStudy
  const empty = getState(), datasetId = project.datasets[0].id, conditions = { ...defaults(project.datasets[0]), measure: 'change' }
  const reset = () => setState({ ...empty, project, datasetId, conditions, point: cells[3],
    reading: { state: 'ready', value: { cell: cells[3], conditions, details: {} } } }, true)
  let step = 0
  mock.timers.enable({ apis: ['setTimeout'] })
  try {
    for (const trace of input) {
      reset()
      for (const event of trace) {
        writes = []; calls = []
        if (event.length === 1) select(cells[event[0]])
        else openJob(job(event))
        mock.timers.runAll()
        await Promise.resolve()
        const [d, plan, point, depth, persist, reload, request] = rows[step++]
        const now = getState(), target = project.datasets[d].id, focus = cells[point]
        const at = 'HISTORY_STEP ' + step + ' ' + event.join()
        assert.deepEqual([now.datasetId, now.conditions.datasetId, now.point, now.past.length], [target, target, focus, depth], at)
        assert.deepEqual([periodOf(now.conditions), relativeOf(now.conditions)], [plans[plan].period, plans[plan].relativeTo], at)
        assert.deepEqual(writes, persist ? [{ conditions: now.conditions, point: focus }] : [], at)
        const methods = reload ? ['analysis.preview', 'dataset.bounds'] : []
        if (request) methods.push('analysis.reading')
        assert.deepEqual(calls.map(c => c.method), methods, at)
        assert.ok(calls.every(c => c.params.datasetId === target && c.params.projectId === project.id), at)
        if (request) assert.deepEqual(calls.at(-1).params, { projectId: project.id, datasetId: target, point: cells[request], ...plans[plan] }, at)
        assert.equal(now.reading.state, focus ? 'ready' : 'idle', at)
        assert.deepEqual(now.reading.value?.cell ?? null, focus, at)
        if (focus) assert.deepEqual(now.reading.value.conditions, now.conditions, at)
      }
    }
    for (const target of [[0, 0, 2], [1, 0, 2], [1, 1, 0]]) {
      reset()
      calls = []; writes = []; delay = Promise.withResolvers()
      select(cells[1]); mock.timers.runAll()
      const old = delay; delay = null
      openJob(job(target)); mock.timers.runAll()
      await Promise.resolve()
      const current = getState().reading
      assert.ok(calls[0].signal.aborted)
      old.resolve({ value: -100 })
      await Promise.resolve()
      assert.equal(getState().reading, current, 'HISTORY_LATE_REPLY')
      assert.deepEqual(current.value?.cell ?? null, cells[target[2]])
    }
  } finally { mock.timers.reset(); setState(empty, true) }
  return step
}
