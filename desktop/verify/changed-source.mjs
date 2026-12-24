import { strict as assert } from 'node:assert'
import { createHash } from 'node:crypto'
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { explain } from '../ui/src/engine/text.ts'
import { engine } from './engine.mjs'

function filesIn(dir) {
  return readdirSync(dir, { recursive: true, withFileTypes: true }).filter(f => f.isFile()).map(f => {
    const file = join(f.parentPath, f.name)
    return [file, createHash('sha256').update(readFileSync(file)).digest('hex')]
  }).sort(([a], [b]) => a.localeCompare(b))
}

export async function savedMap(workspace, call, map, jobs) {
  const { projectId, datasetId } = map.parameters.draft
  const saved = { projectId, jobId: map.id }
  const key = { projectId, datasetId }
  const before = await call('study.review', saved)
  const draft = { ...map.parameters.draft, period: { ...map.parameters.draft.period, measure: 'change' } }
  const pending = await call('study.plan', draft)
  assert.ok(before.source === 'current' && before.canExport && pending.canRun && pending.planId !== before.plan.planId)
  assert.equal(jobs.length, 6)
  assert.ok(jobs.every(job => job.projectId === projectId && job.status === 'successful'))
  const dir = join(workspace, 'projects', projectId.replaceAll('-', ''), 'jobs')
  const files = filesIn(dir)
  assert.ok(files.length > jobs.length)
  return {
    key,
    async verify() {
      const other = engine(workspace)
      try {
        const verify = await other.raw('dataset.verify', key)
        assert.ok(!verify.ok && verify.error.code === 'source_changed')
        const review = await other.call('study.review', saved)
        assert.ok(review.source === 'changed' && !review.canExport && review.plan.planId === before.plan.planId)
        const listed = await other.call('job.list', { projectId })
        assert.deepEqual(listed.unreadableJobs, [])
        assert.deepEqual(listed.jobs.map(j => j.id).sort(), jobs.map(j => j.id).sort())
        for (const job of jobs) {
          const { job: result } = await other.call('job.results', { projectId, jobId: job.id })
          assert.equal(result.status, job.status)
          assert.equal(result.process, job.process)
          assert.deepEqual(result.outputs, job.outputs)
        }
        assert.deepEqual(filesIn(dir), files)
        return { jobs: jobs.length, files: files.length, source: review.source, canExport: review.canExport }
      } finally { await other.close() }
    }
  }
}

export async function observeSource(page, key) {
  await page.evaluate(({ projectId, datasetId }) => {
    const view = window.chrome.webview, send = view.postMessage
    const requests = new Map(), answers = []
    const read = (line) => {
      if (typeof line !== 'string' || !/^L\d+\t/.test(line)) return
      const at = line.indexOf('\t'), data = JSON.parse(line.slice(at + 1))
      return { data, id: line.slice(0, at + 1) + data.id }
    }
    const reply = (event) => {
      const frame = read(event.data)
      if (!frame || !requests.has(frame.id)) return
      const method = requests.get(frame.id)
      if (frame.data.method === method) answers.push({ method, code: frame.data.error?.code, ok: frame.data.ok })
      requests.delete(frame.id)
    }
    view.addEventListener('message', reply)
    view.postMessage = (line) => {
      const frame = read(line)
      if (frame) {
        const { method, params } = frame.data, target = params?.draft ?? params
        if (target?.projectId === projectId && target?.datasetId === datasetId) requests.set(frame.id, method)
      }
      return send.call(view, line)
    }
    window.__sourceCheck = { answers, stop() {
      view.removeEventListener('message', reply)
      view.postMessage = send
      delete window.__sourceCheck
    } }
  }, key)
  return {
    async changed(locator) {
      await locator.waitFor({ state: 'visible', timeout: 20_000 })
      const messages = await page.evaluate(() => window.__sourceCheck.answers)
      const title = explain({ code: 'source_changed', message: '' }).title
      return !!title.trim() && (await locator.innerText()).includes(title) &&
        messages.some(m => m.ok === false && m.code === 'source_changed')
    },
    reset: () => page.evaluate(() => { window.__sourceCheck.answers.length = 0 }),
    stop: () => page.evaluate(() => window.__sourceCheck.stop())
  }
}
