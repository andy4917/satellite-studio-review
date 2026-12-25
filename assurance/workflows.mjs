import assert from 'node:assert/strict'
import { spawn, execFileSync } from 'node:child_process'
import { randomUUID, createHash } from 'node:crypto'
import { once } from 'node:events'
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, realpathSync, renameSync, rmSync, statSync, utimesSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'

if (process.argv.length !== 3) throw new Error('node assurance/workflows.mjs <SatSonar.Engine.exe>')
const exe = realpathSync(process.argv[2])
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const sample = join(root, 'examples', 'network', 'timeseries.h5')
const digest = (file) => createHash('sha256').update(readFileSync(file)).digest('hex')
const temp = realpathSync(tmpdir())
const dir = mkdtempSync(join(temp, 'SatSonarWorkflow-'))
const json = (file) => JSON.parse(readFileSync(file, 'utf8').replace(/^\uFEFF/, ''))
const contract = json(join(root, 'contracts', 'studio-v1.schema.json'))
assert.deepEqual(JSON.parse(execFileSync(exe, ['--schema'], { encoding: 'utf8', windowsHide: true, maxBuffer: 32 << 20 })), contract)
const methods = contract.oneOf.filter(r => r.properties.params).map(r => r.properties.method.const).sort()

async function session(name, test, options = []) {
  const child = spawn(exe, ['--offline', '--workspace', join(dir, name), ...options], { windowsHide: true, stdio: ['pipe', 'pipe', 'inherit'] })
  const closed = once(child, 'close')
  const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]()
  let stalled = false
  async function ask(method, params = {}, error) {
    const id = randomUUID()
    child.stdin.write(JSON.stringify({ id, version: 1, method, params }) + '\n')
    const { done, value } = await lines.next()
    assert.equal(done, false, method)
    const response = JSON.parse(value)
    assert.equal(response.id, id)
    assert.equal(response.ok, !error, method + ' ' + (response.error?.code ?? ''))
    if (error) assert.equal(response.error.code, error)
    return response.result
  }
  async function together(requests) {
    const pending = new Map(requests.map(([method, params]) => [randomUUID(), { method, params }]))
    const timeout = setTimeout(() => { stalled = true; child.kill() }, 30000)
    try {
      for (const [id, message] of pending)
        child.stdin.write(JSON.stringify({ id, version: 1, ...message }) + '\n')
      while (pending.size) {
        const { value, done } = await lines.next()
        assert.equal(done, false, 'catalog_parallel_incomplete')
        const reply = JSON.parse(value)
        assert.equal(reply.method, pending.get(reply.id)?.method)
        assert.equal(reply.ok, true, reply.error?.code)
        assert.ok(pending.delete(reply.id))
      }
    } finally { clearTimeout(timeout) }
  }
  try { await test(ask, together) }
  finally {
    child.stdin.end()
    const status = await closed
    assert.ok(!stalled, 'catalog_parallel_timeout')
    assert.deepEqual(status, [0, null])
  }
}

async function catalog(source) {
  const compact = id => id.replaceAll('-', '')
  const root = join(dir, 'catalog')
  const project = join(root, 'projects', compact(source.projectId))
  const original = join(dir, 'source', 'projects', compact(source.projectId))
  const card = join(project, 'project.json')
  mkdirSync(project, { recursive: true })
  const item = json(join(original, 'jobs', compact(source.jobId), 'job.json'))
  const entry = { ...json(join(original, 'project.json')), name: 'A' }
  writeFileSync(card, JSON.stringify(entry))
  const paths = []
  for (let i = 0; i < 256; i++) {
    const id = randomUUID()
    const folder = join(project, 'jobs', compact(id))
    mkdirSync(folder, { recursive: true })
    const file = join(folder, 'job.json')
    writeFileSync(file, JSON.stringify({
      ...item, id, parameters: { ...item.parameters, jobId: id }, status: 'failed', outputs: [],
      finishedUtc: new Date(Date.UTC(2025, 0, i + 1)).toISOString(),
      error: { code: 'interrupted', message: 'test', retryable: true }
    }))
    paths.push(file)
  }
  const index = join(root, '.studio-catalog-v1.sqlite')
  const refresh = () => execFileSync(exe, ['projects', 'index', '--workspace', root], { windowsHide: true })
  refresh()
  assert.ok(statSync(index).size > 0)
  const lookup = async q => (await q('project.recent', { limit: 1 })).jobs[0]
  await session('catalog', async q => assert.equal((await lookup(q)).jobId, json(paths.at(-1)).id))
  const newest = paths[0], saved = statSync(newest)
  writeFileSync(newest, JSON.stringify({ ...json(newest), finishedUtc: '2031-01-01T00:00:00.000Z' }))
  utimesSync(newest, saved.atime, saved.mtime)
  assert.equal(statSync(newest).size, saved.size)
  writeFileSync(card, JSON.stringify({ ...entry, name: 'B' }))
  await session('catalog', async q => {
    const result = await lookup(q)
    assert.equal(result.jobId, json(newest).id)
    assert.equal(result.projectName, 'B')
    const file = paths[3]
    const valid = readFileSync(file)
    writeFileSync(file, '?')
    assert.equal((await q('project.recent')).projects[0].unreadableJobs, 1)
    writeFileSync(file, valid)
    assert.equal((await q('project.recent')).projects[0].unreadableJobs, 0)
  })
  console.log('CHECK catalog_unavailable with foreign index content')
  writeFileSync(index, 'foreign')
  const hash = digest(index)
  await session('catalog', async q => assert.equal((await lookup(q)).jobId, json(newest).id))
  assert.equal(digest(index), hash)
  console.log('PASS catalog warmup, replacement, unreadable records and independent fallback')
}

async function verify() {
  const first = { projectId: randomUUID(), datasetId: randomUUID() }
  const key = { projectId: first.projectId }
  const focus = { row: 1, column: 2 }
  const before = { measure: 'velocity' }, after = { measure: 'change' }
  let zip, saved, original
  await session('source', async q => {
    assert.deepEqual((await q('system.describe')).methods, methods)
    assert.ok((await q('help.search', { query: 'Ｓ k A t e R' })).some(t => t.method === 'analysis.regions'))
    const plateTasks = (await q('help.search', { query: '침하판' })).map(t => t.method)
    assert.ok(plateTasks.includes('survey.compare') && plateTasks.includes('analysis.plates'))
    const demo = await q('help.example')
    assert.equal(demo.velocity.value, -517.4375)
    assert.equal(demo.change.value, -50)
    assert.equal((await q('project.list')).projects.length, 0)
    await q('settings.language', { language: 'ja' })
    await q('project.import', { ...first, name: 'Sample', input: { path: sample } })
    const page = await q('analysis.coverageChange', { ...first, before, after, focus })
    assert.deepEqual([page.both, page.gained, page.lost, page.neither], [4, 1, 0, 3])
    assert.deepEqual(page.cells.map(c => [c.row, c.column, c.before, c.after]), [[1, 1, 'insufficientObservations', 'observed']])
    const draft = { ...first, period: after, focus }
    const details = await q('analysis.reading', { ...first, period: after, point: focus })
    assert.deepEqual(details.observations.map(d => [d.millimetres, d.used]), [[0, true], [20, false], [0, false], [-50, true]])
    const point = { row: 1, column: 1 }
    for (const [period, used] of [[before, 0], [after, 2]]) {
      const cell = await q('analysis.reading', { ...first, point, period })
      const savedCell = (await q('study.plan', { ...first, focus: point, period })).focus
      assert.equal(cell.availableCount, 2)
      assert.equal(savedCell.samples, cell.availableCount)
      assert.equal(savedCell.value, cell.value)
      assert.equal(cell.value === null, used === 0)
      assert.equal(cell.usedCount, used)
      assert.equal(cell.observations.filter(d => d.used).length, used)
    }
    assert.equal(details.network, 'unknown')
    const plan = await q('study.plan', draft)
    saved = { ...key, jobId: randomUUID() }
    await q('study.run', { jobId: saved.jobId, draft, planId: plan.planId })
    assert.equal((await q('job.wait', saved)).status, 'successful')
    original = (await q('job.results', saved)).job.outputs
    await q('job.retry', { ...key, sourceJobId: saved.jobId, jobId: randomUUID() }, 'retry_unavailable')
    await q('project.delete', { ...key, expectedRevision: 2 }, 'revision_conflict')
    await q('project.delete', { ...key, expectedRevision: 1 })
    assert.equal((await q('project.list')).projects.length, 0)
    assert.equal((await q('project.removed')).projects[0].project.id, key.projectId)
  })
  await session('source', async q => {
    assert.equal((await q('settings.language')).language, 'ja')
    const project = await q('project.restore', { ...key, expectedRevision: 2 })
    assert.deepEqual((await q('job.results', saved)).job.outputs, original)
    zip = await q('project.package', { ...key, expectedRevision: project.revision, includeSources: true })
    assert.equal(digest(zip.path), zip.sha256)
  })
  await session('restored', async q => {
    await q('project.unpack', { path: zip.path, sha256: zip.sha256 })
    assert.deepEqual((await q('job.results', saved)).job.outputs, original)
    assert.equal((await q('study.review', saved)).source, 'current')
  })

  await catalog(saved)

  const reference = { point: { row: 0, column: 3 }, date: '2024-01-13' }
  const maps = []
  await session('history', async q => {
    await q('project.import', { ...first, name: 'Same period', input: { path: sample } })
    for (const relativeTo of [null, reference]) {
      const draft = { ...first, period: before, relativeTo, focus }
      const plan = await q('study.plan', draft)
      const job = { ...key, jobId: randomUUID() }
      await q('study.run', { jobId: job.jobId, draft, planId: plan.planId })
      assert.equal((await q('job.wait', job)).status, 'successful')
      maps.push({ ...job, relativeTo })
    }
  })
  await session('history', async q => {
    const { jobs } = await q('project.recent')
    assert.equal(jobs.length, maps.length)
    for (const map of maps) {
      const job = jobs.find(entry => entry.jobId === map.jobId)
      assert.equal(job.datasetId, first.datasetId)
      assert.deepEqual(job.focus, focus)
      assert.deepEqual(job.relativeTo, map.relativeTo)
      assert.equal(job.period.measure, before.measure)
      assert.equal((await q('study.review', { ...key, jobId: map.jobId })).canExport, true)
    }
    assert.deepEqual((await q('project.recent', { limit: 1 })).jobs, jobs.slice(0, 1))
  })

  await session('desktop', async q => {
    const request = { ...key, name: 'Reserved' }
    const pending = await q('project.create', request)
    assert.deepEqual(await q('project.create', request), pending)
    assert.equal((await q('project.open', key)).project.id, key.projectId)
    await q('project.rename', { ...key, expectedRevision: 1, name: 'Changed' }, 'project_pending')
    await q('project.delete', { ...key, expectedRevision: 1 }, 'project_pending')
    await q('project.copy', { ...key, expectedRevision: 1, name: 'Other', newProjectId: randomUUID() }, 'project_pending')
    await q('project.package', { ...key, expectedRevision: 1 }, 'project_pending')
    await q('project.unpack', { path: zip.path, sha256: zip.sha256 }, 'id_conflict')
    await q('project.import', { ...first, name: 'Other', input: { path: sample } }, 'id_conflict')
    const attach = { ...first, expectedRevision: 1, input: { path: sample } }
    await q('dataset.attach', { ...attach, input: { path: join(dir, 'absent.h5') } }, 'not_found')
    assert.deepEqual((await q('project.list')).projects, [])
    assert.deepEqual((await q('project.recent')).projects, [])
    assert.deepEqual((await q('project.removed')).projects, [])
    const ready = await q('dataset.attach', attach)
    assert.equal(ready.revision, 2)
    assert.deepEqual(await q('dataset.attach', attach), ready)
    await q('project.create', { projectId: randomUUID(), name: 'Cancelled before attachment' })
    await q('project.create', { projectId: randomUUID(), name: 'Empty', preserveEmptyOnCancel: true })
  }, ['--draft-projects'])
  await session('desktop', async q => {
    const after = (await q('project.list')).projects.map(p => [p.name, p.datasetCount]).sort()
    assert.deepEqual(after, [['Empty', 0], ['Reserved', 1]])
  })

  await session('reserved', async q => {
    assert.deepEqual((await q('project.list')).projects, [])
    const projects = join(dir, 'reserved', 'projects')
    for (const before of [true, false]) {
      for (const folder of [true, false]) {
        const projectId = randomUUID(), request = { projectId, name: 'Hold' }
        const dest = join(projects, projectId.replaceAll('-', ''))
        if (!before) await q('project.create', request)
        if (folder) mkdirSync(dest)
        else writeFileSync(dest, 'existing', { flag: 'wx' })
        if (before) await q('project.create', request, 'id_conflict')
        else await q('dataset.attach', { projectId, expectedRevision: 1, datasetId: randomUUID(), input: { path: sample } }, 'id_conflict')
        if (folder) assert.deepEqual(readdirSync(dest), [])
        else assert.equal(readFileSync(dest, 'utf8'), 'existing')
      }
    }
    assert.equal(readdirSync(projects).length, 4)
  }, ['--draft-projects'])

  await session('collision', async q => {
    await q('project.create', { ...key, name: 'Unpublished' })
    const part = join('projects', key.projectId.replaceAll('-', ''), 'jobs', saved.jobId.replaceAll('-', ''))
    const other = join(dir, 'collision', part)
    mkdirSync(other, { recursive: true })
    const foreignJob = join(other, 'job.json')
    const record = json(join(dir, 'source', part, 'job.json'))
    writeFileSync(foreignJob, JSON.stringify({ ...record, status: 'accepted', startedUtc: null, finishedUtc: null, outputs: [] }))
    const stamp = digest(foreignJob)
    await q('project.open', key, 'id_conflict')
    await q('job.status', saved, 'id_conflict')
    await q('job.list', key, 'id_conflict')
    assert.equal(digest(foreignJob), stamp)
    assert.deepEqual(readdirSync(other), ['job.json'])
    assert.deepEqual((await q('project.list')).unreadable, [key.projectId])
  }, ['--draft-projects'])

  const legacy = join(dir, 'legacy')
  mkdirSync(legacy)
  const path = join(legacy, 'source.h5')
  const maskPath = join(legacy, 'numInvIfgram.h5')
  copyFileSync(sample, path)
  copyFileSync(join(dirname(sample), 'maskTempCoh.h5'), maskPath)
  const manifest = join(legacy, 'project.json')
  writeFileSync(manifest, JSON.stringify({
    schema_version: 1, id: randomUUID(), name: 'V11', module: 'insar', insar_settings: {},
    datasets: [{ id: randomUUID(), location: { scope: 'project', path: 'source.h5' } }], results: [], runs: []
  }))
  const version = digest(manifest)
  await session('parallel-import', async (q, together) => {
    for (let i = 0; i < 64; i++) await q('project.create', { projectId: randomUUID(), name: 'P' + i })
    const { entries, projectVersion } = await q('project.inspectV11', { path: manifest })
    const { key, series } = entries[0]
    const pick = () => ({
      path: manifest, projectVersion, projectId: randomUUID(), name: 'Imported',
      selections: [{ key, datasetId: randomUUID(), sourceVersion: series.sourceVersion }]
    })
    const request = pick()
    assert.equal((await q('project.list')).projects.length, 64)
    await together([['project.list', {}], ['project.importV11', request], ['project.recent', {}]])
    await q('project.importV11', pick(), 'v11_name_conflict')
    const result = await q('project.list')
    assert.equal(result.projects.length, 65)
    assert.deepEqual(result.unreadable, [])
    assert.equal(result.projects.find(p => p.id === request.projectId)?.datasetCount, 1)
  })
  console.log('PASS simultaneous V11 import, project list and recent activity')
  await session('legacy-read', async q => {
    const inspected = await q('project.inspectV11', { path: manifest })
    assert.equal(inspected.entries[0].series.readNetwork, false)
    assert.equal(inspected.entries[0].series.network.unknown, 8)
    const opt = { projectId: randomUUID(), datasetId: randomUUID() }
    const data = await q('project.import', { ...opt, name: 'Mask only', input: { path, maskPath, readNetwork: false } })
    const draft = { ...opt, period: after }
    const plan = await q('study.plan', draft)
    assert.equal(plan.evidence.maskSha256, digest(maskPath))
    assert.equal(plan.evidence.observationCountsSha256, null)
    assert.equal(plan.evidence.stackSha256, null)
    const moved = join(legacy, 'mask.h5')
    renameSync(maskPath, moved)
    await q('dataset.relink', { ...opt, expectedRevision: data.revision, path, maskPath: moved })
    assert.equal((await q('study.plan', draft)).planId, plan.planId)
  })
  assert.equal(digest(manifest), version)
  console.log('PASS schema, terminology, example, support, saved map, reference history, removal, restore, transfer and source-role separation')
}

try {
  await verify()
  if (dirname(realpathSync(dir)) !== temp) throw new Error('Unsafe temporary location')
  rmSync(dir, { recursive: true })
} catch (error) {
  console.error('Preserved failing example in', dir)
  throw error
}
