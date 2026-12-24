const results = []
let planned = null, finished = false
/** 실행 전에 확인할 항목의 이름을 모두 선언한다. 반복되는 항목은 그 자료 목록에서 이름을 만든다. */
export function plan(names) {
  if (planned) throw new Error('계획은 한 번만 선언합니다.')
  if (!Array.isArray(names) || !names.length || names.some((name) => typeof name !== 'string' || !name) || new Set(names).size !== names.length) throw new Error('확인할 항목의 이름을 겹치지 않는 목록으로 선언하세요.')
  planned = names
}
export function check(name, ok, detail = '') {
  results.push({ name, ok: !!ok })
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail === '' ? '' : `  (${detail})`}`)
  return !!ok
}
/** 계획한 항목이 하나씩 모두 실행되고 통과해야 0으로 끝난다. */
export function finish() {
  finished = true
  const failed = results.filter((item) => !item.ok).length
  const times = (name) => results.filter((item) => item.name === name).length
  const problems = planned ? [...planned.filter((name) => times(name) !== 1).map((name) => `${times(name) ? '여러 번 실행됨' : '실행되지 않음'}: ${name}`),
    ...results.filter((item) => item.ok && !planned.includes(item.name)).map((item) => `계획에 없는 항목: ${item.name}`)] : ['확인할 항목을 plan으로 선언하지 않았습니다.']
  problems.forEach((text) => console.log(`FAIL  ${text}`))
  console.log(`\n${results.length - failed}/${results.length} passed, 계획 ${planned?.length ?? '없음'}개`)
  process.exit(failed || problems.length ? 1 : 0)
}
const stopped = (reason) => { console.error(`FAIL  검사가 중단됐습니다. ${reason?.stack ?? reason}`); finished = true; process.exit(1) }
process.on('uncaughtException', stopped)
process.on('unhandledRejection', stopped)
// 기다리던 약속이 영영 풀리지 않으면 Node는 조용히 끝난다. finish에 닿지 못한 종료는 모두 실패다.
process.on('exit', (code) => { if (!finished) { console.error(`FAIL  검사가 끝까지 실행되지 않았습니다. 기록된 항목 ${results.length}개, 계획 ${planned?.length ?? '없음'}개`); process.exitCode = code || 1 } })
