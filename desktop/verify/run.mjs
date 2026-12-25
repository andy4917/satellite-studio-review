// 개발자용 전체 확인. SATSONAR_DIST가 있으면 그 해제본을, 없으면 임시 폴더에 앱을 한 번 만들어 모든 검사를 차례로 실행한다.
// 하나라도 실패하거나 끝까지 실행되지 않으면 그 종료 코드를 그대로 돌려준다.
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { assemble, discard, enginePath } from './assemble.mjs'

const ALL = ['start', 'align', 'parity', 'flow', 'results', 'conditions', 'tasks', 'layout', 'order', 'exports', 'velocity', 'forms', 'p0', 'errors', 'reading', 'window', 'motion', 'look', 'relief', 'height-source', 'waiting', 'ground', 'keyboard']
const names = process.argv.length > 2 ? process.argv.slice(2) : ALL
const unknown = names.find((name) => !ALL.includes(name))
let made = null, code = 0
try {
  if (unknown) throw new Error(`없는 검사입니다: ${unknown}. 쓸 수 있는 이름은 ${ALL.join(', ')} 입니다.`)
  if (process.env.SATSONAR_DIST) enginePath(); else made = assemble()
  const env = { ...process.env, SATSONAR_DIST: process.env.SATSONAR_DIST || made.app }, ended = []
  for (const name of names) {
    console.log(`\n== ${name}`)
    const { status, signal, error } = spawnSync(process.execPath, [fileURLToPath(new URL(`${name}.mjs`, import.meta.url))], { env, stdio: 'inherit' })
    const result = status ?? 1
    ended.push(`${result === 0 ? 'PASS' : 'FAIL'}  ${name}  종료 코드 ${status ?? signal ?? error?.message}`)
    code ||= result
  }
  console.log(`\n${ended.join('\n')}`)
} catch (error) { console.error(error.message); code = 1 }
finally { if (made) discard(made.folder) }
process.exit(code)
