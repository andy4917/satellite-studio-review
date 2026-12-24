import { execFileSync } from 'node:child_process'
import { existsSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import { check, clean, dist, finish, folder, launch, plan, sameEngine } from '../desktop/verify/app.mjs'
import { hands } from '../desktop/verify/hands.mjs'

const data = folder()
const file = join(dist, 'examples', 'network', 'timeseries.h5')
const workspace = join(data, 'workspace')
const cases = [
  '첫 자료 연결 요청 전에 취소',
  '취소 직후 목록과 파일',
  '새 프로세스로 목록 조회',
  '다시 열면 등록된 지도 하나',
  '두 창 모두 실행 오류 없음'
]
plan(cases)

function projects() {
  const input = JSON.stringify({ version: 1, id: 'check', method: 'project.list', params: {} }) + '\n'
  const out = execFileSync(join(dist, 'engine', 'SatSonar.Engine.exe'), ['--offline', '--workspace', workspace, '--batch'],
    { input, encoding: 'utf8', windowsHide: true })
  const reply = JSON.parse(out)
  if (!reply.ok || reply.result.unreadable.length) throw Error('WORKSPACE_UNREADABLE')
  return reply.result.projects
}

async function delayCreate(page) {
  await page.evaluate(() => {
    const view = window.chrome.webview, send = view.postMessage.bind(view)
    const report = window.capture = { calls: [], responses: [], ready: false }
    const decode = (line) => typeof line === 'string' && /^L\d+\t/.test(line) ? JSON.parse(line.slice(line.indexOf('\t') + 1)) : null
    view.addEventListener('message', (event) => {
      const r = decode(event.data)
      if (r?.method === 'project.create' || r?.method === 'project.list')
        report.responses.push({ method: r.method, ok: r.ok, count: r.result?.projects?.length })
    })
    view.postMessage = (line) => {
      const r = decode(line)
      if (r) report.calls.push(r.method)
      if (r?.method !== 'project.create') return send(line)
      report.ready = true
      window.resumeRequest = () => { view.postMessage = send; send(line) }
    }
  })
}

let app
try {
  app = await launch({ data })
  const h = hands(app), { page } = app
  await h.ready()
  await h.drop(file)
  const go = page.getByRole('button', { name: /지도.*열/ })
  await go.waitFor({ timeout: 20000 })
  await h.still()
  await delayCreate(page)
  await go.click()
  await page.waitForFunction(() => window.capture.ready)
  await page.getByRole('button', { name: /취소/ }).click()
  await page.evaluate(() => window.resumeRequest())
  await page.waitForFunction(() => {
    const replies = window.capture.responses
    const i = replies.findIndex((r) => r.method === 'project.create' && r.ok)
    return i >= 0 && replies.slice(i + 1).some((r) => r.method === 'project.list' && r.ok)
  })
  await h.still()
  const { calls, responses } = await page.evaluate(() => window.capture)
  const latest = responses.at(-1)
  check(cases[0], sameEngine(app.pid) && calls.filter((m) => m === 'project.create').length === 1 && !calls.includes('dataset.attach'), calls)
  const path = join(workspace, 'projects')
  check(cases[1], latest.method === 'project.list' && latest.count === 0 && existsSync(path) && readdirSync(path).length === 0)
  const first = app.errors
  await app.close()
  app = null
  check(cases[2], projects().length === 0)
  app = await launch({ data })
  const retry = hands(app)
  await retry.ready()
  await retry.openSeries(file)
  await retry.settled()
  const second = app.errors
  await app.close()
  app = null
  const saved = projects()
  check(cases[3], saved.length === 1 && saved[0].datasetCount === 1, saved.map((p) => p.datasetCount))
  check(cases[4], first.length + second.length === 0)
} finally {
  if (app) await app.close()
  await clean(data)
}
finish()
