import { spawn } from 'node:child_process'
import readline from 'node:readline'
import { enginePath } from './assemble.mjs'

/** 화면 없이 같은 엔진에 직접 묻는다. 화면이 보인 값과 대조할 때만 쓴다.
 *  오래 걸리는 계산을 무응답으로 오해하지 않도록, patience가 지나면 시간으로 끊지 않고 가벼운 조회를 보내 살아 있는지 확인한다. */
export function engine(workspace, { exe = enginePath(), patience = 30_000 } = {}) {
  const child = spawn(exe, ['--workspace', workspace, '--offline'], { windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'] })
  const waiting = new Map(); let n = 0, closing = false, broken = null, notes = ''
  child.stderr.setEncoding('utf8').on('data', (text) => { notes = (notes + text).slice(-2000) })
  const fail = (reason) => { broken ??= new Error(`${reason}${notes.trim() ? `\n엔진의 말: ${notes.trim()}` : ''}`); for (const { reject } of waiting.values()) reject(broken); waiting.clear() }
  const ended = new Promise((resolve) => {
    child.on('error', (error) => { fail(`엔진을 시작하지 못했습니다: ${exe} ${error.message}`); resolve(null) })
    child.on('close', (code, signal) => { if (!closing || waiting.size || code !== 0) fail(`엔진이 도중에 끝났습니다. 종료 코드 ${code ?? signal}, 답을 받지 못한 요청 ${waiting.size}개`); resolve(code) })
  })
  child.stdin.on('error', () => {})
  readline.createInterface({ input: child.stdout }).on('line', (line) => {
    let answer; try { answer = JSON.parse(line) } catch { fail(`엔진이 읽을 수 없는 줄을 보냈습니다: ${line.slice(0, 200)}`); child.kill(); return }
    const entry = waiting.get(answer.id)
    if (!entry || typeof answer.ok !== 'boolean') { fail(`엔진이 묻지 않은 답을 보냈습니다: ${line.slice(0, 200)}`); child.kill(); return }
    waiting.delete(answer.id); entry.resolve(answer)
  })
  const send = (method, params) => new Promise((resolve, reject) => {
    if (broken) return reject(broken)
    const id = `v${++n}`; waiting.set(id, { resolve, reject }); child.stdin.write(`${JSON.stringify({ version: 1, id, method, params })}\n`)
  })
  const raw = async (method, params = {}) => {
    const answer = send(method, params); let settled = false
    answer.catch(() => {}).finally(() => { settled = true })
    while (!settled) {
      let timer; await Promise.race([answer.catch(() => {}), new Promise((resolve) => { timer = setTimeout(resolve, patience) })]); clearTimeout(timer)
      if (settled || broken) break
      const alive = send('system.describe', {}); alive.catch(() => {})
      const heard = await Promise.race([alive.then(() => true, () => true), answer.then(() => true, () => true), new Promise((resolve) => { timer = setTimeout(resolve, patience, false) })]); clearTimeout(timer)
      if (!heard) { fail(`엔진이 응답하지 않습니다. ${method} 요청 뒤 살아 있는지 묻는 조회에도 ${patience / 1000}초 동안 답이 없습니다.`); child.kill() }
    }
    return answer
  }
  const call = async (method, params) => { const answer = await raw(method, params); if (!answer.ok) throw Object.assign(new Error(`${method}: ${answer.error.code} ${answer.error.message}`), answer.error); return answer.result }
  /** 정상 종료 코드 0까지 확인한다. 이미 죽었거나 끝나지 않으면 오류다. */
  const close = async () => {
    closing = true; child.stdin.end()
    let timer; const done = await Promise.race([ended.then(() => true), new Promise((resolve) => { timer = setTimeout(resolve, 20_000, false) })]); clearTimeout(timer)
    if (!done) { child.kill(); throw new Error('엔진이 닫으라는 신호 뒤 20초 안에 끝나지 않았습니다.') }
    if (broken) throw broken
  }
  return { raw, call, pid: child.pid, close }
}
